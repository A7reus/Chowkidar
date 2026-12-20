"""Live extraction outcomes, and the one-run-at-a-time guard on every entry point."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from app.agents.pipeline import PipelineRunner, pipeline_events
from app.core.auth import Role, UserContext
from app.services import pipeline as pipeline_service

SIGNAL: dict[str, Any] = {
    "id": "00000000-0000-0000-0000-000000000101",
    "source_id": "00000000-0000-0000-0000-000000000201",
    "source_name": "DHS — UFLPA Entity List",
    "external_id": "uflpa-1",
    "title": "DHS expands UFLPA Entity List to 187 entities, including cotton and apparel",
    "summary": "DHS added 43 entities to the UFLPA Entity List.",
    "raw_text": (
        "DHS expands UFLPA Entity List to 187 entities, including cotton and apparel. "
        "DHS added 43 entities to the UFLPA Entity List."
    ),
    "signal_type": "sanctions",
    "jurisdiction": "US",
    "published_at": "2026-12-01T00:00:00+00:00",
    "url": "https://example.gov/uflpa",
    "metadata": {},
    "status": "new",
    "has_obligation": False,
    "triage": {"relevant": True},
}

ACTOR = UserContext(id="u1", email="analyst@example.test", name="Analyst", role=Role.ANALYST)


class _Session:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, SimpleNamespace] = {}
        self.flushes = 0

    async def get(self, _model: Any, key: uuid.UUID) -> SimpleNamespace:
        return self.rows.setdefault(key, SimpleNamespace(status="new", extra={}))

    async def flush(self) -> None:
        self.flushes += 1


class _LLM:
    live_enabled = True

    def __init__(self, response: Any) -> None:
        self.response = response

    async def complete_json(self, **_: Any) -> tuple[Any, None]:
        if isinstance(self.response, Exception):
            raise self.response
        return self.response, None


def _runner(response: Any) -> tuple[PipelineRunner, _Session]:
    runner = PipelineRunner.__new__(PipelineRunner)
    session = _Session()
    runner.session = session  # type: ignore[assignment]
    runner.actor = ACTOR
    runner.on_event = None
    runner.mode = "live"
    runner.llm = _LLM(response)  # type: ignore[assignment]
    return runner, session


@pytest.mark.asyncio
async def test_model_finding_no_obligation_is_not_overridden_by_the_mock() -> None:
    runner, session = _runner({"obligations": []})
    out = await runner._extract({"signals": [dict(SIGNAL)], "trace_id": "run-x"})  # type: ignore[typeddict-item]

    assert out["extracted"] == []
    row = session.rows[uuid.UUID(SIGNAL["id"])]
    assert row.status == "processed"
    assert row.extra["extraction"]["obligation_found"] is False
    assert "found no obligation in 1 signal" in out["message"]


@pytest.mark.asyncio
async def test_handled_signals_are_not_sent_to_the_model_again() -> None:
    runner, _session = _runner(AssertionError("must not be called"))
    signal = {**SIGNAL, "status": "processed"}
    out = await runner._extract({"signals": [signal]})  # type: ignore[typeddict-item]
    assert out["extracted"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        {"obligations": {"title": "not a list"}},
        {"obligations": ["just a string"]},
    ],
)
async def test_malformed_model_output_falls_back_instead_of_crashing(response: Any) -> None:
    runner, _session = _runner(response)
    out = await runner._extract({"signals": [dict(SIGNAL)]})  # type: ignore[typeddict-item]
    assert any("Live extraction fallback" in error for error in out["errors"])
    # The labelled mock fallback still produces a grounded obligation.
    assert len(out["extracted"]) == 1


@pytest.mark.asyncio
async def test_model_echoing_reserved_ids_does_not_crash() -> None:
    item = {
        "signal_id": "spoofed",
        "source_id": "spoofed",
        "signal_title": "spoofed",
        "title": "Screen suppliers against the expanded UFLPA Entity List",
        "description": "Check supplier ownership chains against new listings.",
        "jurisdiction": "US",
        "obligation_type": "sanctions",
        "applies_to": "US-bound supply chain",
        "confidence": 0.8,
        "citation_url": "https://example.gov/uflpa",
        "citation_quote": "DHS added 43 entities to the UFLPA Entity List.",
        "section_path": "Entity List",
    }
    runner, _session = _runner({"obligations": [item]})
    out = await runner._extract({"signals": [dict(SIGNAL)]})  # type: ignore[typeddict-item]
    assert out["errors"] == []
    assert out["extracted"][0]["signal_id"] == SIGNAL["id"]
    assert out["extracted"][0]["source_id"] == SIGNAL["source_id"]


@pytest.mark.asyncio
async def test_synchronous_run_is_refused_while_another_run_is_active() -> None:
    run_id = f"busy-{uuid.uuid4().hex}"
    pipeline_events.open(run_id)
    try:
        with pytest.raises(pipeline_service.PipelineAlreadyRunning):
            await pipeline_service.run_pipeline(
                object(),  # type: ignore[arg-type] - refused before touching the session
                ACTOR,
                source_ids=None,
                mode="mock",
            )
    finally:
        pipeline_events.publish(run_id, "done", {})
