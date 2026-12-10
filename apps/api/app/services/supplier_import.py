"""Supplier-registry bulk import from CSV or XLSX.

Parsing and validation are pure functions so they can be tested without a
database. ``apply_supplier_import`` upserts by (company, case-folded name,
country) and returns a per-row report. Files are parsed in memory and are
never written to disk.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, cast

import pycountry
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.auth import UserContext
from app.db.models import Company, Supplier
from app.schemas import SupplierImportReport, SupplierImportRow

TEMPLATE_COLUMNS = (
    "name",
    "country",
    "tier",
    "category",
    "status",
    "risk_level",
    "contact_email",
    "workers",
    "factories",
    "last_audit",
)
REQUIRED_COLUMNS = ("name", "country", "tier")
TEMPLATE_EXAMPLE_ROWS = (
    ("Example Knit Ltd.", "BD", "1", "Knitting", "active", "medium", "", "500", "1", "2026-01-15"),
    ("Example Yarn Co.", "IN", "2", "Yarn spinning", "active", "low", "", "", "", ""),
)
ALLOWED_TIERS = range(1, 5)
ALLOWED_STATUS = ("active", "inactive", "onboarding", "suspended")
ALLOWED_RISK = ("low", "medium", "high", "critical")
COUNTRY_ALIASES = {"uk": "GB", "turkey": "TR", "south korea": "KR", "russia": "RU"}
HEADER_ALIASES = {
    "supplier": "name",
    "supplier_name": "name",
    "country_code": "country",
    "email": "contact_email",
    "risk": "risk_level",
}
FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
XLSX_MAGIC = b"PK\x03\x04"
# A decompressed XLSX far larger than the upload cap is a zip bomb, not data.
XLSX_MAX_UNCOMPRESSED_RATIO = 50


class SupplierImportError(ValueError):
    """The file as a whole cannot be imported (bad type, too large, no header)."""


@dataclass
class ParsedRow:
    row_number: int
    values: dict[str, str]


@dataclass
class ValidRow:
    row_number: int
    name: str
    country: str
    tier: int
    category: str | None
    status: str | None
    risk_level: str | None
    contact_email: str | None
    profile: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        return supplier_key(self.name, self.country)


def supplier_key(name: str, country: str) -> tuple[str, str]:
    return (" ".join(name.split()).casefold(), country.casefold())


def template_csv() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(TEMPLATE_COLUMNS)
    writer.writerows(TEMPLATE_EXAMPLE_ROWS)
    return buffer.getvalue()


def _normalise_header(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    return HEADER_ALIASES.get(text, text)


def detect_format(filename: str, data: bytes) -> str:
    """Decide CSV vs XLSX from the bytes, not the extension."""
    if data.startswith(XLSX_MAGIC):
        return "xlsx"
    if data.startswith((b"\xd0\xcf\x11\xe0", b"%PDF")) or b"\x00" in data[:4096]:
        raise SupplierImportError(
            "Unsupported file: upload a CSV or an .xlsx workbook (legacy .xls and binary "
            "files are not accepted)."
        )
    lower = filename.lower()
    if lower.endswith((".xlsx", ".xlsm")):
        raise SupplierImportError("The file has an .xlsx name but is not an XLSX workbook.")
    return "csv"


def _decode_csv(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise SupplierImportError("CSV must be UTF-8 encoded text.")


def _rows_from_table(table: list[list[Any]], max_rows: int) -> list[ParsedRow]:
    if not table:
        raise SupplierImportError("The file is empty.")
    headers = [_normalise_header(cell) for cell in table[0]]
    missing = [column for column in REQUIRED_COLUMNS if column not in headers]
    if missing:
        raise SupplierImportError(
            "Missing required column(s): " + ", ".join(missing)
            + ". Download the template for the expected header."
        )
    rows: list[ParsedRow] = []
    for offset, raw in enumerate(table[1:], start=2):
        cells = ["" if cell is None else str(cell).strip() for cell in raw]
        if not any(cells):
            continue
        if len(rows) >= max_rows:
            raise SupplierImportError(f"Too many rows: the limit is {max_rows} per import.")
        values = {
            header: cells[index] if index < len(cells) else ""
            for index, header in enumerate(headers)
            if header
        }
        rows.append(ParsedRow(row_number=offset, values=values))
    return rows


def _xlsx_table(data: bytes, max_bytes: int) -> list[list[Any]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise SupplierImportError("The workbook is not a valid XLSX file.") from exc
    with archive:
        names = set(archive.namelist())
        if "[Content_Types].xml" not in names or not any(n.startswith("xl/") for n in names):
            raise SupplierImportError("The archive is not an Excel workbook.")
        uncompressed = sum(info.file_size for info in archive.infolist())
        if uncompressed > max_bytes * XLSX_MAX_UNCOMPRESSED_RATIO:
            raise SupplierImportError("The workbook expands to an unsafe size.")
    from openpyxl import load_workbook

    # openpyxl parses the sheet XML through defusedxml when it is installed.
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises a range of types on bad input
        raise SupplierImportError(f"The workbook could not be read: {type(exc).__name__}") from exc
    try:
        sheet = workbook.worksheets[0]
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()


def parse_supplier_file(
    filename: str, data: bytes, *, max_bytes: int, max_rows: int
) -> tuple[str, list[ParsedRow]]:
    if not data:
        raise SupplierImportError("The file is empty.")
    if len(data) > max_bytes:
        raise SupplierImportError(f"The file is larger than the {max_bytes} byte limit.")
    kind = detect_format(filename, data)
    if kind == "xlsx":
        table = _xlsx_table(data, max_bytes)
        # Excel returns trailing empty rows; _rows_from_table skips them.
        return kind, _rows_from_table(table, max_rows)
    text = _decode_csv(data)
    try:
        table = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        raise SupplierImportError(f"The CSV could not be parsed: {exc}") from exc
    return kind, _rows_from_table(table, max_rows)


def normalise_country(value: str) -> str | None:
    text = value.strip()
    if not text:
        return None
    alias = COUNTRY_ALIASES.get(text.casefold())
    try:
        country = pycountry.countries.lookup(alias or text)
    except LookupError:
        return None
    return getattr(country, "common_name", None) or country.name


def _int_field(value: str, label: str, *, minimum: int = 0) -> int:
    text = value.strip()
    if text.endswith(".0"):
        text = text[:-2]  # XLSX numbers arrive as floats
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError(f"{label} must be a whole number")
    number = int(text)
    if number < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    return number


def validate_row(row: ParsedRow) -> ValidRow:
    """Validate one row; raise ValueError with a human-readable reason."""
    values = row.values
    for column, value in values.items():
        if value.startswith(FORMULA_PREFIXES):
            raise ValueError(f"{column} looks like a spreadsheet formula; values must be plain text")
    name = " ".join(values.get("name", "").split())
    if not name:
        raise ValueError("name is required")
    if len(name) > 255:
        raise ValueError("name is longer than 255 characters")
    raw_country = values.get("country", "")
    if not raw_country:
        raise ValueError("country is required")
    country = normalise_country(raw_country)
    if country is None:
        raise ValueError(f"unknown country '{raw_country[:40]}' (use an ISO 3166 code or name)")
    if not values.get("tier", "").strip():
        raise ValueError("tier is required")
    tier = _int_field(values["tier"], "tier", minimum=1)
    if tier not in ALLOWED_TIERS:
        raise ValueError("tier must be between 1 and 4")

    category = values.get("category", "").strip() or None
    if category and len(category) > 120:
        raise ValueError("category is longer than 120 characters")
    status = values.get("status", "").strip().lower() or None
    if status and status not in ALLOWED_STATUS:
        raise ValueError("status must be one of " + ", ".join(ALLOWED_STATUS))
    risk_level = values.get("risk_level", "").strip().lower() or None
    if risk_level and risk_level not in ALLOWED_RISK:
        raise ValueError("risk_level must be one of " + ", ".join(ALLOWED_RISK))
    email = values.get("contact_email", "").strip() or None
    if email and (len(email) > 255 or not EMAIL_RE.match(email)):
        raise ValueError("contact_email is not a valid email address")

    profile: dict[str, Any] = {}
    for column in ("workers", "factories"):
        if values.get(column, "").strip():
            profile[column] = _int_field(values[column], column)
    audit_text = values.get("last_audit", "").strip()
    if audit_text:
        try:
            profile["last_audit"] = date.fromisoformat(audit_text[:10]).isoformat()
        except ValueError as exc:
            raise ValueError("last_audit must be a date in YYYY-MM-DD format") from exc

    return ValidRow(
        row_number=row.row_number,
        name=name,
        country=country,
        tier=tier,
        category=category,
        status=status,
        risk_level=risk_level,
        contact_email=email,
        profile=profile,
    )


def _changes(supplier: Supplier, row: ValidRow) -> dict[str, Any]:
    """Fields the row would change. Blank optional cells keep current values."""
    changes: dict[str, Any] = {}
    if supplier.name != row.name:
        changes["name"] = row.name
    if supplier.tier != row.tier:
        changes["tier"] = row.tier
    for attr in ("category", "status", "risk_level", "contact_email"):
        value = getattr(row, attr)
        if value is not None and getattr(supplier, attr) != value:
            changes[attr] = value
    if row.profile:
        merged = {**(supplier.profile or {}), **row.profile}
        if merged != (supplier.profile or {}):
            changes["profile"] = merged
    return changes


async def apply_supplier_import(
    session: AsyncSession,
    actor: UserContext,
    *,
    filename: str,
    data: bytes,
    dry_run: bool,
    max_bytes: int,
    max_rows: int,
) -> SupplierImportReport:
    kind, parsed = parse_supplier_file(filename, data, max_bytes=max_bytes, max_rows=max_rows)
    company = (
        await session.execute(select(Company).order_by(Company.created_at).limit(1))
    ).scalar_one_or_none()
    if company is None:
        raise SupplierImportError("No company workspace exists to import suppliers into.")
    existing = {
        supplier_key(supplier.name, supplier.country): supplier
        for supplier in (
            await session.execute(select(Supplier).where(Supplier.company_id == company.id))
        )
        .scalars()
        .all()
    }

    report_rows: list[SupplierImportRow] = []
    seen: dict[tuple[str, str], int] = {}
    for row in parsed:
        name_hint = row.values.get("name", "")[:255]
        try:
            valid = validate_row(row)
        except ValueError as exc:
            report_rows.append(
                SupplierImportRow(row=row.row_number, status="rejected", name=name_hint, reason=str(exc))
            )
            continue
        if valid.key in seen:
            report_rows.append(
                SupplierImportRow(
                    row=row.row_number,
                    status="rejected",
                    name=valid.name,
                    country=valid.country,
                    reason=f"duplicate of row {seen[valid.key]} in this file",
                )
            )
            continue
        seen[valid.key] = row.row_number

        current = existing.get(valid.key)
        if current is None:
            supplier_id = None
            if not dry_run:
                supplier = Supplier(
                    company_id=company.id,
                    name=valid.name,
                    country=valid.country,
                    tier=valid.tier,
                    category=valid.category or "apparel",
                    status=valid.status or "active",
                    risk_level=valid.risk_level or "medium",
                    contact_email=valid.contact_email,
                    profile={**valid.profile, "imported_from": filename[:200]},
                )
                session.add(supplier)
                await session.flush()
                supplier_id = supplier.id
            report_rows.append(
                SupplierImportRow(
                    row=row.row_number,
                    status="created",
                    name=valid.name,
                    country=valid.country,
                    supplier_id=supplier_id,
                )
            )
            continue

        changes = _changes(current, valid)
        if not changes:
            report_rows.append(
                SupplierImportRow(
                    row=row.row_number,
                    status="unchanged",
                    name=valid.name,
                    country=valid.country,
                    supplier_id=current.id,
                )
            )
            continue
        if not dry_run:
            for attr, value in changes.items():
                setattr(current, attr, value)
        report_rows.append(
            SupplierImportRow(
                row=row.row_number,
                status="updated",
                name=valid.name,
                country=valid.country,
                supplier_id=current.id,
                changed_fields=sorted(changes),
            )
        )

    counts = {
        status: sum(1 for item in report_rows if item.status == status)
        for status in ("created", "updated", "unchanged", "rejected")
    }
    sha256 = hashlib.sha256(data).hexdigest()
    await record_audit(
        session,
        actor=actor,
        action="supplier.import_dry_run" if dry_run else "supplier.import",
        entity_type="supplier",
        entity_id="",
        payload={
            "filename": filename[:200],
            "format": kind,
            "sha256": sha256,
            "size_bytes": len(data),
            "rows": len(parsed),
            "dry_run": dry_run,
            **counts,
        },
    )
    await session.flush()
    return SupplierImportReport(
        dry_run=dry_run,
        format=cast(Literal["csv", "xlsx"], kind),
        filename=filename[:200],
        sha256=sha256,
        total_rows=len(parsed),
        created=counts["created"],
        updated=counts["updated"],
        unchanged=counts["unchanged"],
        rejected=counts["rejected"],
        rows=report_rows,
    )
