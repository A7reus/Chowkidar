"""Document upload: PDF / TXT / Markdown / HTML become a signal with evidence.

The file type is decided from the bytes (PDF magic, binary detection, HTML
markers) and must agree with the extension. Text is extracted in memory
(pypdf for PDFs, no OCR; BeautifulSoup for HTML) and stored on a signal under
the "Uploaded documents" source; the original file is not written to disk.
The signal's external id is the file's SHA-256, so the same file uploaded
twice never creates a second signal.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Any

from bs4 import BeautifulSoup
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.base import severity_for
from app.core.audit import record_audit
from app.core.auth import UserContext
from app.db.models import EvidenceChunk, Signal, Source, Supplier
from app.services.sources import _match_supplier_id, _store_signal

UPLOAD_STREAM_KEY = "uploads"
UPLOAD_CONNECTOR_KEY = "upload"
ALLOWED_EXTENSIONS = {
    ".pdf": "pdf",
    ".txt": "text",
    ".text": "text",
    ".md": "markdown",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
}
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "text": "text/plain",
    "markdown": "text/markdown",
    "html": "text/html",
}
# Magic numbers for formats that are often renamed to slip past an
# extension check. Anything binary that is not a PDF is refused.
BINARY_SIGNATURES = (
    (b"PK\x03\x04", "a ZIP/Office archive"),
    (b"\xd0\xcf\x11\xe0", "a legacy Office file"),
    (b"\x89PNG", "a PNG image"),
    (b"\xff\xd8\xff", "a JPEG image"),
    (b"GIF8", "a GIF image"),
    (b"MZ", "a Windows executable"),
    (b"\x7fELF", "an ELF executable"),
    (b"\x1f\x8b", "a gzip archive"),
)
JURISDICTION_RE = re.compile(r"^[A-Z]{2,10}$")


class DocumentUploadError(ValueError):
    """The upload is refused; ``status_code`` is the HTTP status to return."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ExtractedDocument:
    kind: str  # pdf | text | markdown | html
    text: str
    title: str
    parser: str
    pages: int | None
    truncated: bool


def safe_filename(name: str) -> str:
    base = PurePath(name.replace("\\", "/")).name
    base = re.sub(r"[^\w.\- ()]+", "_", base).strip(" .")
    return base[:200] or "upload"


def sniff_kind(filename: str, data: bytes) -> str:
    """Return pdf|text|markdown|html from the content, checked against the extension."""
    suffix = PurePath(filename.lower()).suffix
    declared = ALLOWED_EXTENSIONS.get(suffix)
    if declared is None:
        raise DocumentUploadError(
            "Unsupported file type: upload a PDF, TXT, Markdown or HTML file.", 415
        )
    head = data[:2048]
    is_pdf = b"%PDF-" in data[:1024]
    if declared == "pdf":
        if not is_pdf:
            raise DocumentUploadError("The file has a .pdf name but is not a PDF.", 415)
        return "pdf"
    if is_pdf:
        raise DocumentUploadError(
            "The file content is a PDF; upload it with a .pdf extension.", 415
        )
    for signature, label in BINARY_SIGNATURES:
        if head.startswith(signature):
            raise DocumentUploadError(f"The file content is {label}, not text.", 415)
    if b"\x00" in data[:8192]:
        raise DocumentUploadError("The file contains binary data, not text.", 415)
    lowered = head.lower()
    looks_html = b"<!doctype html" in lowered or b"<html" in lowered
    if declared == "html" or looks_html:
        return "html"
    return declared


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentUploadError("Text files must be UTF-8 encoded.", 415) from exc


def _normalise(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def _extract_pdf(data: bytes, max_pages: int) -> tuple[str, str, int]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentUploadError("Password-protected PDFs are not supported.")
        pages = len(reader.pages)
        if pages > max_pages:
            raise DocumentUploadError(f"The PDF has {pages} pages; the limit is {max_pages}.", 413)
        text = "\n\n".join((page.extract_text() or "") for page in reader.pages)
        title = ""
        try:
            title = str((reader.metadata or {}).get("/Title") or "")
        except Exception:  # metadata is optional and often malformed
            title = ""
    except DocumentUploadError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise DocumentUploadError(f"The PDF could not be read: {type(exc).__name__}.") from exc
    return text, title, pages


def _extract_html(text: str) -> tuple[str, str]:
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style", "noscript", "template", "iframe", "svg"]):
        tag.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if not title:
        heading = soup.find(["h1", "h2"])
        title = heading.get_text(" ", strip=True) if heading else ""
    return soup.get_text("\n"), title


def _markdown_title(text: str) -> str:
    for line in text.splitlines()[:40]:
        match = re.match(r"^\s{0,3}#{1,2}\s+(.+?)\s*#*\s*$", line)
        if match:
            return match.group(1)
    return ""


def extract_document(
    filename: str, data: bytes, *, max_pages: int, max_chars: int
) -> ExtractedDocument:
    kind = sniff_kind(filename, data)
    pages: int | None = None
    if kind == "pdf":
        raw, title, pages = _extract_pdf(data, max_pages)
        parser = "pypdf"
    else:
        decoded = _decode_text(data)
        if kind == "html":
            raw, title = _extract_html(decoded)
            parser = "html"
        else:
            raw = decoded
            title = _markdown_title(decoded) if kind == "markdown" else ""
            parser = "plain-text"
    text = _normalise(raw)
    if not text:
        hint = " (scanned PDFs need OCR, which is not supported)" if kind == "pdf" else ""
        raise DocumentUploadError(f"No extractable text was found in the file{hint}.")
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars]
    stem = PurePath(filename).stem.replace("_", " ").strip()
    clean_title = " ".join(title.split())[:300] or stem[:300] or "Uploaded document"
    return ExtractedDocument(
        kind=kind,
        text=text,
        title=clean_title,
        parser=parser,
        pages=pages,
        truncated=truncated,
    )


async def get_or_create_upload_source(session: AsyncSession) -> Source:
    source = (
        await session.execute(select(Source).where(Source.stream_key == UPLOAD_STREAM_KEY))
    ).scalar_one_or_none()
    if source is not None:
        return source
    source = Source(
        name="Uploaded documents",
        stream_key=UPLOAD_STREAM_KEY,
        source_type="upload",
        jurisdiction="GLOBAL",
        url="https://chowkidar.local/uploads",
        cadence="on upload",
        status="healthy",
        connector_key=UPLOAD_CONNECTOR_KEY,
        connector_config={},
    )
    session.add(source)
    await session.flush()
    return source


@dataclass(frozen=True)
class UploadResult:
    duplicate: bool
    signal: Signal
    source: Source
    document: ExtractedDocument | None
    chunks: int
    filename: str
    sha256: str
    size_bytes: int


async def _chunk_count(session: AsyncSession, signal_id: Any) -> int:
    return int(
        (
            await session.execute(
                select(func.count(EvidenceChunk.id)).where(EvidenceChunk.signal_id == signal_id)
            )
        ).scalar_one()
    )


async def ingest_document(
    session: AsyncSession,
    actor: UserContext,
    *,
    filename: str,
    data: bytes,
    declared_content_type: str | None,
    title: str | None,
    jurisdiction: str | None,
    max_bytes: int,
    max_pages: int,
    max_chars: int,
) -> UploadResult:
    if not data:
        raise DocumentUploadError("The file is empty.")
    if len(data) > max_bytes:
        raise DocumentUploadError(f"The file is larger than the {max_bytes} byte limit.", 413)
    name = safe_filename(filename)
    sniff_kind(name, data)  # refuse wrong types before touching the database
    sha256 = hashlib.sha256(data).hexdigest()
    external_id = f"upload:{sha256}"
    source = await get_or_create_upload_source(session)

    existing = (
        await session.execute(
            select(Signal).where(Signal.source_id == source.id, Signal.external_id == external_id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        await record_audit(
            session,
            actor=actor,
            action="document.upload_duplicate",
            entity_type="signal",
            entity_id=str(existing.id),
            payload={"filename": name, "sha256": sha256, "size_bytes": len(data)},
        )
        await session.flush()
        return UploadResult(
            duplicate=True,
            signal=existing,
            source=source,
            document=None,
            chunks=await _chunk_count(session, existing.id),
            filename=name,
            sha256=sha256,
            size_bytes=len(data),
        )

    # pypdf is CPU-bound; keep the event loop responsive while it runs.
    document = await asyncio.to_thread(
        extract_document, name, data, max_pages=max_pages, max_chars=max_chars
    )
    juris = (jurisdiction or "GLOBAL").strip().upper()
    if not JURISDICTION_RE.match(juris):
        raise DocumentUploadError("Jurisdiction must be 2-10 capital letters, e.g. EU, US, BD.")
    signal_title = " ".join((title or "").split())[:300] or document.title
    now = datetime.now(UTC)
    provenance = {
        "filename": name,
        "sha256": sha256,
        "size_bytes": len(data),
        "content_type": CONTENT_TYPES[document.kind],
        "declared_content_type": (declared_content_type or "")[:120],
        "parser": document.parser,
        "pages": document.pages,
        "chars": len(document.text),
        "truncated": document.truncated,
        "uploaded_at": now.isoformat(),
        "uploader": {"id": actor.id, "email": actor.email, "role": actor.role.value},
    }
    suppliers = list((await session.execute(select(Supplier))).scalars().all())
    summary = " ".join(document.text[:600].split())
    try:
        async with session.begin_nested():
            signal = await _store_signal(
                session,
                source=source,
                external_id=external_id,
                title=signal_title,
                summary=summary[:500],
                raw_text=document.text,
                url="",
                jurisdiction=juris,
                signal_type="document",
                severity=severity_for(f"{signal_title} {document.text[:20000]}"),
                published_at=now,
                metadata={"connector": UPLOAD_CONNECTOR_KEY, "upload": provenance},
                supplier_id=_match_supplier_id(f"{signal_title} {document.text}", suppliers),
                ingested_at=now,
                chunk_extra={"connector": UPLOAD_CONNECTOR_KEY, "sha256": sha256, "filename": name},
            )
            await session.flush()
    except IntegrityError:
        # A concurrent upload of the same bytes won the unique constraint.
        existing = (
            await session.execute(
                select(Signal).where(
                    Signal.source_id == source.id, Signal.external_id == external_id
                )
            )
        ).scalar_one()
        return UploadResult(
            duplicate=True,
            signal=existing,
            source=source,
            document=None,
            chunks=await _chunk_count(session, existing.id),
            filename=name,
            sha256=sha256,
            size_bytes=len(data),
        )

    source.last_synced_at = now
    source.last_sync_mode = "upload"
    source.last_signal_count = 1
    source.status = "healthy"
    source.last_error = None
    await record_audit(
        session,
        actor=actor,
        action="document.upload",
        entity_type="signal",
        entity_id=str(signal.id),
        payload={**provenance, "title": signal_title, "jurisdiction": juris},
    )
    await session.flush()
    return UploadResult(
        duplicate=False,
        signal=signal,
        source=source,
        document=document,
        chunks=await _chunk_count(session, signal.id),
        filename=name,
        sha256=sha256,
        size_bytes=len(data),
    )
