from __future__ import annotations

import io
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.auth import DEMO_USERS, Role
from app.services import document_upload
from app.services.document_upload import (
    DocumentUploadError,
    extract_document,
    ingest_document,
    safe_filename,
    sniff_kind,
)

LIMITS = {"max_pages": 50, "max_chars": 100_000}


def _pdf(lines: list[str], pages: int = 1, title: str = "") -> bytes:
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    if title:
        pdf.setTitle(title)
    for _ in range(pages):
        y = 800
        for line in lines:
            pdf.drawString(72, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_sniff_detects_types_from_content() -> None:
    assert sniff_kind("a.pdf", b"%PDF-1.7\n...") == "pdf"
    assert sniff_kind("a.txt", b"plain words") == "text"
    assert sniff_kind("a.md", b"# Heading") == "markdown"
    assert sniff_kind("a.htm", b"just text") == "html"
    # HTML content wins over a .txt name so markup is stripped, not stored.
    assert sniff_kind("a.txt", b"<!DOCTYPE html><html><body>x</body></html>") == "html"


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("report.pdf", b"\x89PNG\r\n\x1a\n....", "not a PDF"),
        ("notes.txt", b"\x89PNG\r\n\x1a\n....", "PNG image"),
        ("notes.txt", b"MZ\x90\x00\x03", "Windows executable"),
        ("notes.md", b"PK\x03\x04zip", "ZIP/Office"),
        ("notes.txt", b"text\x00with nul", "binary data"),
        ("notes.txt", b"%PDF-1.4 renamed", "upload it with a .pdf extension"),
        ("payload.exe", b"hello", "Unsupported file type"),
        ("sheet.docx", b"hello", "Unsupported file type"),
    ],
)
def test_sniff_rejects_mismatched_and_binary_content(name: str, data: bytes, message: str) -> None:
    with pytest.raises(DocumentUploadError, match=message) as excinfo:
        sniff_kind(name, data)
    assert excinfo.value.status_code == 415


def test_safe_filename_strips_paths_and_odd_characters() -> None:
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("C:\\Users\\x\\Audit <2026>.pdf") == "Audit _2026_.pdf"
    assert safe_filename("...") == "upload"


def test_pdf_text_and_title_are_extracted_with_pypdf() -> None:
    data = _pdf(["Supplier audit: forced labour indicators found", "Wages withheld"], title="Audit")
    doc = extract_document("audit.pdf", data, **LIMITS)
    assert doc.kind == "pdf"
    assert doc.parser == "pypdf"
    assert doc.pages == 1
    assert doc.title == "Audit"
    assert "forced labour indicators" in doc.text


def test_pdf_page_cap_and_scanned_pdf() -> None:
    with pytest.raises(DocumentUploadError, match="limit is 2") as excinfo:
        extract_document("big.pdf", _pdf(["x"], pages=3), max_pages=2, max_chars=1000)
    assert excinfo.value.status_code == 413
    with pytest.raises(DocumentUploadError, match="OCR"):
        extract_document("scan.pdf", _pdf([]), **LIMITS)


def test_corrupt_pdf_is_a_clean_error() -> None:
    with pytest.raises(DocumentUploadError, match="could not be read"):
        extract_document("bad.pdf", b"%PDF-1.7\nthis is not really a pdf", **LIMITS)


def test_html_is_stripped_to_text() -> None:
    html = (
        b"<html><head><title>CBP notice</title><style>p{}</style>"
        b"<script>alert('x')</script></head><body><h1>WRO</h1><p>Detained&nbsp;goods</p></body></html>"
    )
    doc = extract_document("notice.html", html, **LIMITS)
    assert doc.title == "CBP notice"
    assert "alert" not in doc.text
    assert "p{}" not in doc.text
    assert "Detained\xa0goods" in doc.text or "Detained goods" in doc.text


def test_markdown_title_text_and_truncation() -> None:
    body = "# EU Forced Labour Regulation\n\n" + "Article 3 prohibits products. " * 100
    doc = extract_document("eu_flr.md", body.encode(), max_pages=1, max_chars=500)
    assert doc.title == "EU Forced Labour Regulation"
    assert doc.truncated is True
    assert len(doc.text) == 500
    plain = extract_document("plain_note.txt", b"hello\r\n\r\n\r\n\r\nworld", **LIMITS)
    assert plain.title == "plain note"
    assert plain.text == "hello\n\nworld"


def test_non_utf8_text_and_empty_text_are_refused() -> None:
    with pytest.raises(DocumentUploadError, match="UTF-8"):
        extract_document("a.txt", "caf\u00e9".encode("latin-1"), **LIMITS)
    with pytest.raises(DocumentUploadError, match="No extractable text"):
        extract_document("a.txt", b"   \n\t ", **LIMITS)


# --- ingest: dedupe by sha256 -------------------------------------------------


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def scalar_one_or_none(self) -> Any:
        return self.value


class FakeSession:
    def __init__(self, results: list[Any]) -> None:
        self.results = results

    async def execute(self, _stmt: Any) -> _Result:
        return _Result(self.results.pop(0))

    async def flush(self) -> None:
        return None


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"audits": [], "source": SimpleNamespace(id=uuid.uuid4())}

    async def fake_source(_session: Any) -> Any:
        return state["source"]

    async def fake_audit(_session: Any, **kwargs: Any) -> None:
        state["audits"].append(kwargs)

    async def fake_count(_session: Any, _signal_id: Any) -> int:
        return 3

    monkeypatch.setattr(document_upload, "get_or_create_upload_source", fake_source)
    monkeypatch.setattr(document_upload, "record_audit", fake_audit)
    monkeypatch.setattr(document_upload, "_chunk_count", fake_count)
    return state


def _ingest_kwargs(data: bytes, filename: str = "note.txt") -> dict[str, Any]:
    return {
        "filename": filename,
        "data": data,
        "declared_content_type": "text/plain",
        "title": None,
        "jurisdiction": None,
        "max_bytes": 1024 * 1024,
        **LIMITS,
    }


@pytest.mark.asyncio
async def test_duplicate_upload_reuses_the_existing_signal(patched: dict[str, Any]) -> None:
    existing = SimpleNamespace(id=uuid.uuid4(), title="Earlier upload")
    session = FakeSession([existing])
    result = await ingest_document(
        session,  # type: ignore[arg-type]
        DEMO_USERS[Role.ANALYST],
        **_ingest_kwargs(b"same bytes"),
    )
    assert result.duplicate is True
    assert result.signal is existing
    assert result.chunks == 3
    assert patched["audits"][0]["action"] == "document.upload_duplicate"
    assert len(result.sha256) == 64


@pytest.mark.asyncio
async def test_wrong_type_and_oversize_fail_before_the_database(patched: dict[str, Any]) -> None:
    session = FakeSession([])  # any DB call would pop from an empty list
    with pytest.raises(DocumentUploadError) as excinfo:
        await ingest_document(
            session,  # type: ignore[arg-type]
            DEMO_USERS[Role.ANALYST],
            **_ingest_kwargs(b"\x89PNG\r\n\x1a\n", filename="x.pdf"),
        )
    assert excinfo.value.status_code == 415
    kwargs = _ingest_kwargs(b"x" * 2000)
    kwargs["max_bytes"] = 1000
    with pytest.raises(DocumentUploadError) as excinfo:
        await ingest_document(session, DEMO_USERS[Role.ANALYST], **kwargs)  # type: ignore[arg-type]
    assert excinfo.value.status_code == 413
