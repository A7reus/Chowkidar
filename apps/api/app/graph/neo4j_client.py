"""Neo4j connection, a thin store wrapper, and backend status reporting.

The store is a small seam over the official async driver: ``read`` and
``write`` run one Cypher statement through ``driver.execute_query`` and return
plain dictionaries. Tests pass a fake driver with the same ``execute_query``
method, so query building, fallback and result shapes are testable without a
database.

``BackendStatus`` follows the embeddings ``last_mode`` pattern: it records the
backend that actually served the most recent graph read, why Neo4j was skipped
when it was configured, and the outcome of the last projection sync.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger("chowkidar.graph")


class Neo4jStore:
    """Run Cypher through the async driver and return records as dicts.

    ``driver`` is a ``neo4j.AsyncDriver`` or any object with the same async
    ``execute_query(query, parameters_=..., routing_=..., database_=...)`` and
    ``close()`` methods.
    """

    def __init__(self, driver: Any, *, database: str | None = None) -> None:
        self.driver = driver
        self.database = database

    async def _run(self, query: str, params: Mapping[str, Any] | None, *, read: bool) -> list[dict]:
        kwargs: dict[str, Any] = {"parameters_": dict(params or {})}
        if self.database:
            kwargs["database_"] = self.database
        from neo4j import RoutingControl

        kwargs["routing_"] = RoutingControl.READ if read else RoutingControl.WRITE
        result = await self.driver.execute_query(query, **kwargs)
        return [_record_dict(record) for record in getattr(result, "records", result)]

    async def read(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        return await self._run(query, params, read=True)

    async def write(self, query: str, params: Mapping[str, Any] | None = None) -> list[dict]:
        return await self._run(query, params, read=False)

    async def close(self) -> None:
        await self.driver.close()


def _record_dict(record: Any) -> dict:
    if isinstance(record, dict):
        return record
    if hasattr(record, "data"):
        return dict(record.data())  # neo4j.Record
    return dict(record)


_store: Neo4jStore | None = None


def get_store() -> Neo4jStore | None:
    """The process-wide store, or ``None`` when ``NEO4J_URI`` is not set."""
    global _store
    settings = get_settings()
    if not settings.neo4j_configured:
        return None
    if _store is None:
        from neo4j import AsyncGraphDatabase

        driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            connection_timeout=settings.neo4j_connect_timeout_seconds,
            connection_acquisition_timeout=settings.neo4j_connect_timeout_seconds * 2,
            max_transaction_retry_time=settings.neo4j_connect_timeout_seconds,
            # The traversal names every relationship type; a workspace with no
            # tier chain has no SUPPLIES edges, which is not worth a warning.
            notifications_min_severity="OFF",
        )
        _store = Neo4jStore(driver, database=settings.neo4j_database or None)
    return _store


def set_store(store: Neo4jStore | None) -> None:
    """Replace the process-wide store (tests and the CLI)."""
    global _store
    _store = store


async def close_store() -> None:
    global _store
    if _store is not None:
        try:
            await _store.close()
        finally:
            _store = None


# --------------------------------------------------------------------------- #
# Errors and status
# --------------------------------------------------------------------------- #

_URI_CREDENTIALS = re.compile(r"(\w+://)[^/@\s]+@")


def is_unreachable(exc: BaseException) -> bool:
    """Connection-level failures, which put Neo4j on a short cooldown."""
    try:
        from neo4j.exceptions import AuthError, ServiceUnavailable, SessionExpired
    except ImportError:  # pragma: no cover - the driver is a core dependency
        return isinstance(exc, OSError | TimeoutError)
    return isinstance(
        exc, ServiceUnavailable | SessionExpired | AuthError | OSError | TimeoutError
    )


def sanitize_error(exc: BaseException) -> str:
    """Exception type and a short message, with any URI credentials removed."""
    message = _URI_CREDENTIALS.sub(r"\1***@", str(exc)).strip().splitlines()
    first = message[0][:160] if message else ""
    return f"{type(exc).__name__}: {first}" if first else type(exc).__name__


@dataclass
class BackendStatus:
    last_used: str | None = None
    note: str | None = None
    last_error: str | None = None
    last_used_at: str | None = None
    unavailable_until: float = 0.0
    last_sync: dict[str, Any] = field(default_factory=dict)

    def in_cooldown(self) -> bool:
        return time.monotonic() < self.unavailable_until

    def record(self, backend: str, note: str | None = None) -> None:
        self.last_used = backend
        self.note = note
        self.last_used_at = datetime.now(UTC).isoformat()

    def record_failure(self, exc: BaseException) -> str:
        self.last_error = sanitize_error(exc)
        if is_unreachable(exc):
            cooldown = get_settings().neo4j_retry_cooldown_seconds
            self.unavailable_until = time.monotonic() + cooldown
            return "neo4j_unreachable"
        return "neo4j_error"

    def reset(self) -> None:
        self.last_used = None
        self.note = None
        self.last_error = None
        self.last_used_at = None
        self.unavailable_until = 0.0
        self.last_sync = {}


status = BackendStatus()


def backend_status() -> dict[str, Any]:
    """Graph backend fields for ``/api/v1/meta``."""
    settings = get_settings()
    return {
        "graph_backend": settings.graph_backend,
        "graph_backend_last_used": status.last_used,
        "graph_backend_note": status.note,
        "graph_backend_last_error": status.last_error,
        "graph_backend_last_used_at": status.last_used_at,
        "neo4j_configured": settings.neo4j_configured,
        "graph_last_sync": status.last_sync or None,
    }
