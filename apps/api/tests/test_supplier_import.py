from __future__ import annotations

import io
import uuid
import zipfile
from types import SimpleNamespace
from typing import Any

import pytest
from app.core.auth import DEMO_USERS, Role
from app.services import supplier_import
from app.services.supplier_import import (
    ParsedRow,
    SupplierImportError,
    apply_supplier_import,
    normalise_country,
    parse_supplier_file,
    template_csv,
    validate_row,
)

LIMITS = {"max_bytes": 1024 * 1024, "max_rows": 100}


def _row(**values: str) -> ParsedRow:
    base = {"name": "Acme Knit", "country": "BD", "tier": "1"}
    base.update(values)
    return ParsedRow(row_number=2, values=base)


def _xlsx(rows: list[list[Any]]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_template_round_trips_through_the_parser() -> None:
    kind, rows = parse_supplier_file("t.csv", template_csv().encode(), **LIMITS)
    assert kind == "csv"
    assert len(rows) == 2
    assert all(validate_row(row).tier in (1, 2) for row in rows)


def test_csv_headers_are_normalised_and_aliased() -> None:
    data = "﻿Supplier Name,Country Code,Tier\nAcme,bd,2\n,,\n".encode()
    _kind, rows = parse_supplier_file("s.csv", data, **LIMITS)
    assert len(rows) == 1  # blank row skipped
    valid = validate_row(rows[0])
    assert (valid.name, valid.country, valid.tier) == ("Acme", "Bangladesh", 2)


def test_missing_required_columns_rejects_the_file() -> None:
    with pytest.raises(SupplierImportError, match="tier"):
        parse_supplier_file("s.csv", b"name,country\nAcme,BD\n", **LIMITS)


def test_row_and_size_caps() -> None:
    body = "name,country,tier\n" + "".join(f"S{i},BD,1\n" for i in range(5))
    with pytest.raises(SupplierImportError, match="Too many rows"):
        parse_supplier_file("s.csv", body.encode(), max_bytes=10_000, max_rows=3)
    with pytest.raises(SupplierImportError, match="byte limit"):
        parse_supplier_file("s.csv", body.encode(), max_bytes=10, max_rows=100)
    with pytest.raises(SupplierImportError, match="empty"):
        parse_supplier_file("s.csv", b"", **LIMITS)


def test_binary_and_fake_xlsx_are_rejected() -> None:
    with pytest.raises(SupplierImportError, match="Unsupported"):
        parse_supplier_file("s.csv", b"%PDF-1.7 binary", **LIMITS)
    with pytest.raises(SupplierImportError, match="not an XLSX"):
        parse_supplier_file("s.xlsx", b"name,country,tier\n", **LIMITS)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("evil.txt", "x")
    with pytest.raises(SupplierImportError, match="not an Excel workbook"):
        parse_supplier_file("s.xlsx", archive.getvalue(), **LIMITS)


def test_xlsx_bomb_is_rejected() -> None:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("[Content_Types].xml", "<Types/>")
        handle.writestr("xl/worksheets/sheet1.xml", "0" * 3_000_000)
    with pytest.raises(SupplierImportError, match="unsafe size"):
        parse_supplier_file("s.xlsx", archive.getvalue(), max_bytes=50_000, max_rows=10)


def test_xlsx_is_parsed_including_numeric_and_date_cells() -> None:
    from datetime import datetime

    data = _xlsx(
        [
            ["name", "country", "tier", "workers", "last_audit"],
            ["Hanoi Trim Co.", "VN", 2, 180.0, datetime(2026, 3, 1)],
            [None, None, None, None, None],
        ]
    )
    kind, rows = parse_supplier_file("registry.xlsx", data, **LIMITS)
    assert kind == "xlsx"
    valid = validate_row(rows[0])
    assert valid.country == "Vietnam"
    assert valid.profile == {"workers": 180, "last_audit": "2026-03-01"}


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"name": ""}, "name is required"),
        ({"country": "Atlantis"}, "unknown country"),
        ({"country": ""}, "country is required"),
        ({"tier": "two"}, "tier must be a whole number"),
        ({"tier": "7"}, "between 1 and 4"),
        ({"status": "closed"}, "status must be one of"),
        ({"risk_level": "extreme"}, "risk_level must be one of"),
        ({"contact_email": "not-an-email"}, "contact_email"),
        ({"workers": "-3"}, "workers must be at least 0"),
        ({"last_audit": "March"}, "last_audit"),
        ({"name": '=HYPERLINK("http://evil")'}, "formula"),
        ({"category": "@SUM(A1)"}, "formula"),
    ],
)
def test_row_validation_reasons(values: dict[str, str], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        validate_row(_row(**values))


def test_country_normalisation() -> None:
    assert normalise_country("bgd") == "Bangladesh"
    assert normalise_country("UK") == "United Kingdom"
    assert normalise_country("Turkey") == "Türkiye"
    assert normalise_country("zz") is None


# --- apply (upsert) with a fake session --------------------------------------


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def scalar_one_or_none(self) -> Any:
        return self.value

    def scalars(self) -> _Result:
        return self

    def all(self) -> Any:
        return self.value


class FakeSession:
    def __init__(self, company: Any, suppliers: list[Any]) -> None:
        self.results = [_Result(company), _Result(suppliers)]
        self.added: list[Any] = []

    async def execute(self, _stmt: Any) -> _Result:
        return self.results.pop(0)

    def add(self, obj: Any) -> None:
        obj.id = uuid.uuid4()
        self.added.append(obj)

    async def flush(self) -> None:
        return None


@pytest.fixture
def audits(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    recorded: list[dict[str, Any]] = []

    async def fake_audit(_session: Any, **kwargs: Any) -> None:
        recorded.append(kwargs)

    monkeypatch.setattr(supplier_import, "record_audit", fake_audit)
    return recorded


CSV = (
    "name,country,tier,risk_level,workers\n"
    "Dhaka Knit Composite Ltd.,BD,1,high,850\n"  # unchanged
    "chattogram spinning mills,Bangladesh,3,,\n"  # update tier (case-insensitive match)
    "New Wash Plant,BD,2,,\n"  # create
    "New Wash Plant,BD,2,,\n"  # duplicate in file
    "Bad Row,Narnia,1,,\n"  # rejected
)


def _existing() -> list[Any]:
    return [
        SimpleNamespace(
            id=uuid.uuid4(), name="Dhaka Knit Composite Ltd.", country="Bangladesh", tier=1,
            category="Knitting", status="active", risk_level="high", contact_email=None,
            profile={"workers": 850},
        ),
        SimpleNamespace(
            id=uuid.uuid4(), name="Chattogram Spinning Mills", country="Bangladesh", tier=2,
            category="Yarn", status="active", risk_level="medium", contact_email=None,
            profile={},
        ),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_apply_reports_each_row(dry_run: bool, audits: list[dict[str, Any]]) -> None:
    existing = _existing()
    session = FakeSession(SimpleNamespace(id=uuid.uuid4()), existing)
    report = await apply_supplier_import(
        session,  # type: ignore[arg-type]
        DEMO_USERS[Role.ANALYST],
        filename="registry.csv",
        data=CSV.encode(),
        dry_run=dry_run,
        **LIMITS,
    )
    assert [row.status for row in report.rows] == [
        "unchanged", "updated", "created", "rejected", "rejected"
    ]
    assert (report.created, report.updated, report.unchanged, report.rejected) == (1, 1, 1, 2)
    assert report.rows[1].changed_fields == ["name", "tier"]
    assert "duplicate of row 4" in (report.rows[3].reason or "")
    assert "unknown country" in (report.rows[4].reason or "")
    assert audits[0]["action"] == ("supplier.import_dry_run" if dry_run else "supplier.import")
    assert audits[0]["payload"]["created"] == 1
    if dry_run:
        assert session.added == []
        assert existing[1].tier == 2
        assert report.rows[2].supplier_id is None
    else:
        assert len(session.added) == 1
        assert session.added[0].name == "New Wash Plant"
        assert existing[1].tier == 3
        assert report.rows[2].supplier_id == session.added[0].id


@pytest.mark.asyncio
async def test_apply_requires_a_company(audits: list[dict[str, Any]]) -> None:
    with pytest.raises(SupplierImportError, match="No company"):
        await apply_supplier_import(
            FakeSession(None, []),  # type: ignore[arg-type]
            DEMO_USERS[Role.ADMIN],
            filename="r.csv",
            data=b"name,country,tier\nA,BD,1\n",
            dry_run=False,
            **LIMITS,
        )
