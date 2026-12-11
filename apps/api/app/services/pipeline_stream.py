"""Server-Sent Events framing for live pipeline progress.

Wire format (one event per block, blank-line terminated):

    id: 3
    event: node_finished
    data: {"run_id": "...", "seq": 3, "type": "node_finished", "node": "triage", ...}

Comment lines (``: keep-alive``) are heartbeats. The stream ends after the
``done`` event. Clients resume with ``Last-Event-ID`` (or ``?after=``) and get
every event with a higher ``seq`` replayed from the run's history.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from app.agents.pipeline import TERMINAL_EVENT, PipelineEvent, pipeline_events

HEARTBEAT = ": keep-alive\n\n"
RETRY_MS = 3000


def format_sse(event: PipelineEvent) -> str:
    data = json.dumps(event.as_payload(), separators=(",", ":"), default=str)
    return f"id: {event.seq}\nevent: {event.type}\ndata: {data}\n\n"


def synthetic_event(run_id: str, type_: str, data: dict[str, Any]) -> PipelineEvent:
    """A one-off event for runs this process has no live history for."""
    return PipelineEvent(
        run_id=run_id, seq=1, type=type_, data=data, ts=datetime.now(UTC).isoformat()
    )


async def stream_events(
    run_id: str,
    replay: list[PipelineEvent],
    queue: asyncio.Queue[PipelineEvent | None] | None,
    *,
    is_disconnected: Callable[[], Awaitable[bool]],
    heartbeat_seconds: float,
) -> AsyncGenerator[str, None]:
    """Yield the replay, then live events, with heartbeats while idle.

    Stops after the terminal event, when the bus closes the queue, or when the
    client disconnects. The queue is always unsubscribed on exit, including
    when the server cancels the generator because the client went away.
    """
    try:
        yield f"retry: {RETRY_MS}\n\n"
        for event in replay:
            yield format_sse(event)
            if event.type == TERMINAL_EVENT:
                return
        if queue is None:
            return
        while True:
            if await is_disconnected():
                return
            try:
                event = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
            except TimeoutError:
                yield HEARTBEAT
                continue
            if event is None:
                return
            yield format_sse(event)
            if event.type == TERMINAL_EVENT:
                return
    finally:
        if queue is not None:
            pipeline_events.unsubscribe(run_id, queue)


async def stream_single(event: PipelineEvent) -> AsyncIterator[str]:
    yield f"retry: {RETRY_MS}\n\n"
    yield format_sse(event)
