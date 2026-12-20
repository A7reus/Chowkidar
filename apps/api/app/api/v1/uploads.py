"""Multipart helpers shared by the bulk-import and document-upload routes.

Routes read the form themselves (instead of ``UploadFile`` parameters) so
the request size is checked from ``Content-Length`` before the multipart
body is parsed, and the parser is limited to one file and a few fields.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, Request, status
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

# Headroom for multipart boundaries and the small text fields.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


def multipart_openapi(fields: dict[str, dict[str, Any]], required: list[str]) -> dict[str, Any]:
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {"type": "object", "properties": fields, "required": required}
                }
            },
        }
    }


async def read_upload(
    request: Request, *, max_bytes: int
) -> tuple[str, bytes, str | None, dict[str, str]]:
    """Return (filename, bytes, declared content type, text fields)."""
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("multipart/form-data"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Send the file as multipart/form-data with a 'file' field.",
        )
    # Require a declared length: the server enforces it as the body size, and
    # Starlette's multipart parser has no file-size cap of its own, so a chunked
    # request without one could stream an unbounded file to a temporary file.
    declared = request.headers.get("content-length")
    if not declared or not declared.isdigit():
        raise HTTPException(
            status_code=status.HTTP_411_LENGTH_REQUIRED,
            detail="Send the upload with a Content-Length header.",
        )
    if int(declared) > max_bytes + MULTIPART_OVERHEAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The file is larger than the {max_bytes} byte limit.",
        )
    try:
        form = await request.form(max_files=1, max_fields=10, max_part_size=64 * 1024)
    except MultiPartException as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A 'file' field is required.",
        )
    try:
        data = await upload.read(max_bytes + 1)
    finally:
        await upload.close()
    if len(data) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The file is larger than the {max_bytes} byte limit.",
        )
    fields = {key: value for key, value in form.items() if isinstance(value, str)}
    return upload.filename or "upload", data, upload.content_type, fields


def form_bool(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}
