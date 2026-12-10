from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from app.api.deps import AnalystUser, CurrentUser, SessionDep
from app.api.v1.uploads import form_bool, multipart_openapi, read_upload
from app.core.config import get_settings
from app.core.ratelimit import rate_limit
from app.db.models import Supplier
from app.schemas import SupplierImportReport, SupplierOut
from app.services.serializers import supplier_out
from app.services.supplier_import import (
    SupplierImportError,
    apply_supplier_import,
    template_csv,
)

router = APIRouter(prefix="/suppliers", tags=["suppliers"])


@router.get("", response_model=list[SupplierOut])
async def suppliers(session: SessionDep, _user: CurrentUser) -> list[SupplierOut]:
    rows = list(
        (await session.execute(select(Supplier).order_by(Supplier.tier, Supplier.name)))
        .scalars()
        .all()
    )
    return [supplier_out(row) for row in rows]


@router.get("/import/template", response_class=PlainTextResponse)
async def import_template(_user: CurrentUser) -> PlainTextResponse:
    return PlainTextResponse(
        template_csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="chowkidar-suppliers-template.csv"'},
    )


@router.post(
    "/import",
    response_model=SupplierImportReport,
    dependencies=[Depends(rate_limit("supplier-import", "mutation"))],
    openapi_extra=multipart_openapi(
        {
            "file": {"type": "string", "format": "binary", "description": "CSV or XLSX"},
            "dry_run": {"type": "boolean", "default": False},
        },
        ["file"],
    ),
)
async def import_suppliers(
    request: Request,
    session: SessionDep,
    user: AnalystUser,
) -> SupplierImportReport:
    """Create or update suppliers from a CSV/XLSX registry; returns a per-row report.

    Rows are matched to existing suppliers by case-insensitive name plus
    country. ``dry_run=true`` validates and reports without writing.
    """
    settings = get_settings()
    filename, data, _declared, fields = await read_upload(
        request, max_bytes=settings.supplier_import_max_bytes
    )
    dry_run = form_bool(fields.get("dry_run"))
    try:
        report = await apply_supplier_import(
            session,
            user,
            filename=filename,
            data=data,
            dry_run=dry_run,
            max_bytes=settings.supplier_import_max_bytes,
            max_rows=settings.supplier_import_max_rows,
        )
    except SupplierImportError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await session.commit()
    return report
