"""The audit hash chain verifies regardless of the session time zone."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

from app.core.audit import GENESIS_HASH, _hash_payload, verify_audit_events

DHAKA = timezone(timedelta(hours=6))


def _event(prev_hash: str, created_at: datetime, action: str) -> SimpleNamespace:
    fields = {
        "prev_hash": prev_hash,
        "actor_id": "u1",
        "actor_email": "approver@example.test",
        "action": action,
        "entity_type": "approval",
        "entity_id": "a1",
        "payload": {"decision": "approve"},
    }
    return SimpleNamespace(
        **fields, created_at=created_at, hash=_hash_payload(**fields, created_at=created_at)
    )


def test_chain_written_in_utc_verifies_when_read_back_in_another_time_zone() -> None:
    first = _event(GENESIS_HASH, datetime(2026, 12, 20, 4, 0, 0, 123456, tzinfo=UTC), "a")
    second = _event(first.hash, datetime(2026, 12, 20, 4, 5, tzinfo=UTC), "b")
    # Postgres returns the same instants in the connection's TimeZone.
    for event in (first, second):
        event.created_at = event.created_at.astimezone(DHAKA)
    result = verify_audit_events([first, second])  # type: ignore[list-item]
    assert result["valid"] is True


def test_tampered_payload_is_still_detected() -> None:
    first = _event(GENESIS_HASH, datetime(2026, 12, 20, 4, 0, tzinfo=UTC), "a")
    first.payload = {"decision": "reject"}
    result = verify_audit_events([first])  # type: ignore[list-item]
    assert result["valid"] is False
    assert result["reason"] == "hash mismatch"
