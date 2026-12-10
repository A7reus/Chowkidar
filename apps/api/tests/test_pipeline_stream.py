"""Live pipeline progress: event bus, SSE framing and the streaming endpoints.

No database and no model calls: the session is a small in-memory fake and the
LangGraph runner is replaced by a scripted one that emits node events the way
``PipelineRunner._instrument`` does. ``litellm`` is never imported.
"""

from __future__ import annotations

import asyncio
import json
import sys
import types
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from app.agents import pipeline as agents_pipeline
from app.agents.pipeline import (
    PIPELINE_NODES,
    PipelineEventBus,
    PipelineRunner,
    pipeline_events,
    summarize_node,
)
from app.core.config import get_settings
from app.core.ratelimit import limiter
from app.db.models import AgentRun
from app.db.session import get_session
from app.main import app
from app.services import pipeline as pipeline_service
from app.services.pipeline_stream import HEARTBEAT, format_sse, stream_events


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    # Guard against a real litellm import loading the repo .env.
    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace())
    pipeline_events.reset()
    limiter.reset()
    yield
    pipeline_events.reset()
    app.dependency_overrides.pop(get_session, None)


# ---------------------------------------------------------------------------
# Event bus
# ---------------------------------------------------------------------------


async def test_bus_replays_history_and_isolates_runs() -> None:
    bus = PipelineEventBus()
    bus.open("a")
    bus.open("b")
    bus.publish("a", "node_started", {"node": "ingest"})
    bus.publish("b", "node_started", {"node": "ingest", "secret": "b-only"})
    bus.publish("a", "node_finished", {"node": "ingest", "signals": 3})

    replay, queue = bus.subscribe("a")
    assert [event.seq for event in replay] == [1, 2]
    assert all(event.run_id == "a" for event in replay)
    assert queue is not None

    bus.publish("b", "node_started", {"node": "triage"})
    bus.publish("a", "done", {"status": "completed"})
    live = await asyncio.wait_for(queue.get(), 1)
    assert live is not None and live.run_id == "a" and live.type == "done"
    assert await asyncio.wait_for(queue.get(), 1) is None  # closed after done
    assert queue.empty()


async def test_bus_resumes_after_seq_and_rejects_unknown_runs() -> None:
    bus = PipelineEventBus()
    for index in range(5):
        bus.publish("r", "tick", {"i": index})
    replay, _ = bus.subscribe("r", after_seq=3)
    assert [event.seq for event in replay] == [4, 5]
    with pytest.raises(KeyError):
        bus.subscribe("missing")


async def test_bus_late_subscriber_after_done_gets_full_replay_and_no_queue() -> None:
    bus = PipelineEventBus()
    bus.publish("r", "node_started", {"node": "ingest"})
    bus.publish("r", "done", {"status": "completed"})
    replay, queue = bus.subscribe("r")
    assert [event.type for event in replay] == ["node_started", "done"]
    assert queue is None
    with pytest.raises(RuntimeError):
        bus.publish("r", "late", {})


async def test_bus_prunes_closed_runs_after_retention() -> None:
    bus = PipelineEventBus(retention_seconds=0.0)
    bus.publish("old", "done", {})
    bus.open("live")
    await asyncio.sleep(0.01)
    assert not bus.has("old")
    assert bus.has("live")
    assert bus.active_run_ids() == ["live"]


def test_summaries_are_aggregates_only() -> None:
    triage = summarize_node(
        "triage",
        {"errors": []},
        {
            "triage": [
                {"title": "Cut flowers", "relevant": False},
                {"title": "UFLPA", "relevant": True},
            ],
            "errors": ["fallback"],
        },
    )
    assert triage == {"screened": 2, "set_aside": 1, "errors_added": 1}
    assert "Cut flowers" not in json.dumps(triage)
    score = summarize_node(
        "score", {}, {"scored": [{"priority": "high", "title": "x"}, {"priority": "high"}]}
    )
    assert score == {"risks": 2, "priorities": {"high": 2}}


async def test_instrumented_node_reports_start_finish_and_failure() -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    runner = PipelineRunner.__new__(PipelineRunner)
    runner.on_event = lambda type_, data: events.append((type_, data))
    runner.settings = get_settings()

    async def triage(state: Any) -> dict[str, Any]:
        return {"triage": [{"relevant": False}]}

    async def broken(state: Any) -> dict[str, Any]:
        raise ValueError("boom")

    await runner._instrument("triage", triage)({})
    with pytest.raises(ValueError):
        await runner._instrument("extract", broken)({})

    assert [(kind, data["node"]) for kind, data in events] == [
        ("node_started", "triage"),
        ("node_finished", "triage"),
        ("node_started", "extract"),
        ("node_failed", "extract"),
    ]
    assert events[1][1]["set_aside"] == 1
    assert events[3][1]["error"] == "ValueError"


# ---------------------------------------------------------------------------
# SSE framing, heartbeat and disconnects
# ---------------------------------------------------------------------------


async def test_stream_sends_heartbeats_while_idle_then_ends_on_done() -> None:
    bus_run = "hb"
    pipeline_events.open(bus_run)
    replay, queue = pipeline_events.subscribe(bus_run)

    async def never() -> bool:
        return False

    chunks: list[str] = []

    async def consume() -> None:
        async for chunk in stream_events(
            bus_run, replay, queue, is_disconnected=never, heartbeat_seconds=0.01
        ):
            chunks.append(chunk)

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.06)
    pipeline_events.publish(bus_run, "done", {"status": "completed"})
    await asyncio.wait_for(task, 1)

    assert chunks[0].startswith("retry: ")
    assert HEARTBEAT in chunks
    assert chunks[-1].startswith("id: 1\nevent: done\n")
    assert pipeline_events.subscriber_count(bus_run) == 0


async def test_stream_stops_and_unsubscribes_when_client_disconnects() -> None:
    run_id = "gone"
    pipeline_events.open(run_id)
    replay, queue = pipeline_events.subscribe(run_id)
    assert pipeline_events.subscriber_count(run_id) == 1

    async def disconnected() -> bool:
        return True

    chunks = [
        chunk
        async for chunk in stream_events(
            run_id, replay, queue, is_disconnected=disconnected, heartbeat_seconds=5
        )
    ]
    assert chunks == ["retry: 3000\n\n"]
    assert pipeline_events.subscriber_count(run_id) == 0


async def test_stream_unsubscribes_when_server_cancels_generator() -> None:
    run_id = "cancelled"
    pipeline_events.open(run_id)
    replay, queue = pipeline_events.subscribe(run_id)

    async def never() -> bool:
        return False

    generator = stream_events(run_id, replay, queue, is_disconnected=never, heartbeat_seconds=5)
    assert (await anext(generator)).startswith("retry")
    await generator.aclose()
    assert pipeline_events.subscriber_count(run_id) == 0


def test_format_sse_is_one_json_line_per_event() -> None:
    event = agents_pipeline.PipelineEvent(
        run_id="r", seq=7, type="node_finished", data={"node": "map", "risks": 2}, ts="t"
    )
    frame = format_sse(event)
    assert frame.endswith("\n\n")
    lines = frame.strip().split("\n")
    assert lines[:2] == ["id: 7", "event: node_finished"]
    payload = json.loads(lines[2].removeprefix("data: "))
    assert payload == {
        "node": "map",
        "risks": 2,
        "run_id": "r",
        "seq": 7,
        "type": "node_finished",
        "ts": "t",
    }


# ---------------------------------------------------------------------------
# Endpoints, streamed through httpx.AsyncClient
# ---------------------------------------------------------------------------


class FakeSession:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, AgentRun] = {}

    def add(self, row: Any) -> None:
        if isinstance(row, AgentRun):
            if row.id is None:
                row.id = uuid.uuid4()
            self.rows[row.id] = row

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def get(self, _model: Any, key: uuid.UUID) -> AgentRun | None:
        return self.rows.get(key)


class ScriptedRunner:
    """Stands in for PipelineRunner: emits node events with small pauses."""

    step_seconds = 0.03

    def __init__(self, session: Any, actor: Any, mode: str = "mock", on_event: Any = None):
        self.mode = mode
        self.on_event = on_event

    async def run(
        self, source_ids: Any = None, trace_id: str | None = None, **_: Any
    ) -> dict[str, Any]:
        for node in PIPELINE_NODES:
            if node == "repair":
                continue
            self.on_event("node_started", {"node": node})
            await asyncio.sleep(self.step_seconds)
            extra = {"screened": 4, "set_aside": 2} if node == "triage" else {}
            self.on_event("node_finished", {"node": node, "duration_ms": 30, **extra})
        return {
            "persisted": [],
            "counts": {"signals": 4, "screened": 4, "not_applicable": 2, "risks": 0},
            "errors": [],
            "message": "No new risks were created.",
            "repair_attempts": 0,
            "verified": [],
        }


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    session = FakeSession()

    async def override():
        yield session

    @asynccontextmanager
    async def factory():
        yield session

    app.dependency_overrides[get_session] = override
    monkeypatch.setattr(pipeline_service, "background_session_factory", lambda: factory)
    monkeypatch.setattr(pipeline_service, "PipelineRunner", ScriptedRunner)
    # Outbound webhooks are covered elsewhere; this fake session has no execute().
    monkeypatch.setattr(pipeline_service.webhooks, "pipeline_completed", lambda *a, **k: None)
    return session


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _parse(body: str) -> tuple[list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    heartbeats = 0
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        if block.startswith(":"):
            heartbeats += 1
            continue
        fields: dict[str, str] = {}
        for line in block.split("\n"):
            name, _, value = line.partition(": ")
            fields[name] = value
        if "data" in fields:
            events.append({"id": fields.get("id"), "event": fields.get("event"), **json.loads(fields["data"])})
    return events, heartbeats


async def _stream(client: httpx.AsyncClient, run_id: str, **headers: str) -> tuple[list[dict[str, Any]], int, httpx.Response]:
    async with client.stream(
        "GET",
        f"/api/v1/pipeline/runs/{run_id}/events",
        headers={"X-Demo-Role": "analyst", **headers},
    ) as response:
        body = "".join([chunk async for chunk in response.aiter_text()])
    events, heartbeats = _parse(body)
    return events, heartbeats, response


async def test_start_run_streams_node_transitions_until_done(fake_db: FakeSession) -> None:
    async with _client() as client:
        started = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "analyst"}
        )
        assert started.status_code == 202
        body = started.json()
        run_id = body["run"]["id"]
        assert body["events_url"] == f"/api/v1/pipeline/runs/{run_id}/events"

        events, _, response = await _stream(client, run_id)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"].startswith("no-cache")
    types_ = [event["type"] for event in events]
    assert types_[0] == "queued"
    assert types_[1] == "run_started"
    assert types_[-1] == "done"
    assert {event["run_id"] for event in events} == {run_id}
    seqs = [event["seq"] for event in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    assert [event["id"] for event in events] == [str(seq) for seq in seqs]
    triage = next(e for e in events if e["type"] == "node_finished" and e["node"] == "triage")
    assert triage["set_aside"] == 2
    done = events[-1]
    assert done["status"] == "completed"
    assert done["counts"]["not_applicable"] == 2
    assert fake_db.rows[uuid.UUID(run_id)].status == "completed"


async def test_late_subscriber_replays_and_last_event_id_resumes(fake_db: FakeSession) -> None:
    async with _client() as client:
        started = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "admin"}
        )
        run_id = started.json()["run"]["id"]
        first, _, _ = await _stream(client, run_id)  # runs to completion
        late, _, _ = await _stream(client, run_id)
        resumed, _, _ = await _stream(client, run_id, **{"Last-Event-ID": "3"})

    assert [e["seq"] for e in late] == [e["seq"] for e in first]
    assert [e["seq"] for e in resumed] == [e["seq"] for e in first if e["seq"] > 3]


async def test_stream_does_not_leak_events_from_other_runs(fake_db: FakeSession) -> None:
    other = str(uuid.uuid4())
    async with _client() as client:
        started = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "analyst"}
        )
        run_id = started.json()["run"]["id"]
        pipeline_events.open(other)

        async def noise() -> None:
            for index in range(10):
                pipeline_events.publish(other, "node_started", {"node": f"other-{index}"})
                await asyncio.sleep(0.01)

        noise_task = asyncio.create_task(noise())
        events, _, _ = await _stream(client, run_id)
        await noise_task

    assert {event["run_id"] for event in events} == {run_id}
    assert not any(str(event.get("node", "")).startswith("other-") for event in events)


async def test_stream_sends_heartbeats(fake_db: FakeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "pipeline_stream_heartbeat_seconds", 0.01)
    monkeypatch.setattr(ScriptedRunner, "step_seconds", 0.05)
    async with _client() as client:
        started = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "analyst"}
        )
        _, heartbeats, _ = await _stream(client, started.json()["run"]["id"])
    assert heartbeats >= 1


async def test_second_background_run_is_rejected_while_one_is_active(fake_db: FakeSession) -> None:
    async with _client() as client:
        first = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "analyst"}
        )
        second = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "analyst"}
        )
        await _stream(client, first.json()["run"]["id"])
    assert second.status_code == 409
    assert second.json()["detail"]["run_id"] == first.json()["run"]["id"]


async def test_stream_requires_the_pipeline_role(fake_db: FakeSession) -> None:
    run_id = str(uuid.uuid4())
    pipeline_events.publish(run_id, "node_started", {"node": "ingest"})
    async with _client() as client:
        start = await client.post(
            "/api/v1/pipeline/runs", json={"mode": "mock"}, headers={"X-Demo-Role": "viewer"}
        )
        viewer = await client.get(
            f"/api/v1/pipeline/runs/{run_id}/events", headers={"X-Demo-Role": "approver"}
        )
        anonymous = await client.get(f"/api/v1/pipeline/runs/{run_id}/events")
    assert start.status_code == 403
    assert viewer.status_code == 403
    assert anonymous.status_code == 401


async def test_unknown_run_is_404_and_finished_run_falls_back_to_database(
    fake_db: FakeSession,
) -> None:
    finished = AgentRun(
        id=uuid.uuid4(),
        workflow="w",
        status="completed",
        input={},
        output={"message": "Created 1 cited risk(s).", "counts": {"risks": 1}, "errors": []},
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        trace_id="run-abc",
    )
    fake_db.rows[finished.id] = finished
    async with _client() as client:
        missing = await client.get(
            f"/api/v1/pipeline/runs/{uuid.uuid4()}/events", headers={"X-Demo-Role": "analyst"}
        )
        events, _, _ = await _stream(client, str(finished.id))
        polled = await client.get(
            f"/api/v1/pipeline/runs/{finished.id}", headers={"X-Demo-Role": "analyst"}
        )
    assert missing.status_code == 404
    assert len(events) == 1
    assert events[0]["type"] == "done"
    assert events[0]["source"] == "database"
    assert events[0]["counts"] == {"risks": 1}
    assert polled.status_code == 200 and polled.json()["status"] == "completed"


async def test_running_run_without_local_history_reports_unavailable(fake_db: FakeSession) -> None:
    orphan = AgentRun(
        id=uuid.uuid4(),
        workflow="w",
        status="running",
        input={},
        output={},
        started_at=datetime.now(UTC),
        trace_id="run-orphan",
    )
    fake_db.rows[orphan.id] = orphan
    async with _client() as client:
        events, _, _ = await _stream(client, str(orphan.id))
    assert [event["type"] for event in events] == ["unavailable"]
