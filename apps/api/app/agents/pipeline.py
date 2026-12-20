from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Protocol, TypedDict, cast

from langgraph.graph import END, StateGraph
from sqlalchemy import case, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.llm import LLMUnavailable, get_llm_client
from app.agents.mock import extract_mock, map_mock, remediation_mock
from app.agents.prompts import (
    EXTRACTION_SYSTEM,
    PROMPT_VERSION,
    RATIONALE_SYSTEM,
    TRIAGE_SYSTEM,
)
from app.agents.schemas import ExtractedObligation
from app.agents.triage import TriageResult, build_profile, triage_rules
from app.agents.verifier import verify_risk, verify_risk_live
from app.core.audit import record_audit
from app.core.auth import UserContext
from app.core.config import get_settings
from app.db.models import (
    Company,
    EvidenceChunk,
    Obligation,
    RemediationAction,
    Risk,
    RiskEvidence,
    Signal,
)
from app.services import webhooks
from app.services.scoring import score_risk

logger = logging.getLogger("chowkidar.pipeline")


class PipelineState(TypedDict, total=False):
    source_ids: list[str] | None
    signal_ids: list[str] | None
    mode: str
    signals: list[dict[str, Any]]
    triage: list[dict[str, Any]]
    extracted: list[dict[str, Any]]
    mapped: list[dict[str, Any]]
    scored: list[dict[str, Any]]
    remediated: list[dict[str, Any]]
    verified: list[dict[str, Any]]
    persisted: list[str]
    errors: list[str]
    counts: dict[str, int]
    trace_id: str
    message: str
    repair_attempts: int
    routing: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Run events: an in-process pub/sub for live pipeline progress (SSE).
#
# The hosted API is a single Render instance, so a process-local bus is
# enough: the process that runs a pipeline is the one that streams it. With
# more than one instance, or after a restart, a subscriber can reach a process
# that never saw the run; the stream endpoint then reports the run as
# unavailable and the client falls back to polling ``agent_runs``. A
# multi-instance deployment would put Redis pub/sub or Postgres LISTEN/NOTIFY
# behind the same interface.
# ---------------------------------------------------------------------------

PIPELINE_NODES: tuple[str, ...] = (
    "ingest",
    "triage",
    "extract",
    "map",
    "score",
    "remediate",
    "verify",
    "repair",
    "persist",
)

TERMINAL_EVENT = "done"
# Signal statuses the pipeline has finished with: an obligation was extracted (or
# the model found none), or triage set the signal aside.
HANDLED_SIGNAL_STATUSES: tuple[str, ...] = ("processed", "not_applicable")


@dataclass(frozen=True)
class PipelineEvent:
    """One event in a run's ordered stream. ``seq`` starts at 1 for each run."""

    run_id: str
    seq: int
    type: str
    data: dict[str, Any]
    ts: str

    def as_payload(self) -> dict[str, Any]:
        return {
            **self.data,
            "run_id": self.run_id,
            "seq": self.seq,
            "type": self.type,
            "ts": self.ts,
        }


@dataclass
class _RunChannel:
    history: list[PipelineEvent] = field(default_factory=list)
    subscribers: set[asyncio.Queue[PipelineEvent | None]] = field(default_factory=set)
    closed: bool = False
    closed_at: float | None = None


class PipelineEventBus:
    """Per-run event history plus live fan-out to subscribers.

    Each run has its own channel keyed by run id, so a subscriber only receives
    events published for the run it asked for. History is kept for
    ``retention_seconds`` after the run closes, so late subscribers and
    reconnects with ``Last-Event-ID`` get a replay.
    """

    def __init__(
        self,
        *,
        history_limit: int = 500,
        retention_seconds: float = 900.0,
        max_runs: int = 64,
        subscriber_queue_size: int = 1000,
    ) -> None:
        self._channels: dict[str, _RunChannel] = {}
        self.history_limit = history_limit
        self.retention_seconds = retention_seconds
        self.max_runs = max_runs
        self.subscriber_queue_size = subscriber_queue_size

    def open(self, run_id: str) -> None:
        self._prune()
        self._channels.setdefault(run_id, _RunChannel())

    def has(self, run_id: str) -> bool:
        self._prune()
        return run_id in self._channels

    def active_run_ids(self) -> list[str]:
        return [run_id for run_id, channel in self._channels.items() if not channel.closed]

    def publish(
        self, run_id: str, type_: str, data: dict[str, Any] | None = None
    ) -> PipelineEvent:
        channel = self._channels.get(run_id)
        if channel is None:
            self.open(run_id)
            channel = self._channels[run_id]
        if channel.closed:
            raise RuntimeError(f"run {run_id} is closed")
        seq = (channel.history[-1].seq if channel.history else 0) + 1
        event = PipelineEvent(
            run_id=run_id,
            seq=seq,
            type=type_,
            data=dict(data or {}),
            ts=datetime.now(UTC).isoformat(),
        )
        channel.history.append(event)
        if len(channel.history) > self.history_limit:
            del channel.history[: len(channel.history) - self.history_limit]
        for queue in list(channel.subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # A subscriber that cannot keep up is dropped; it can
                # reconnect with Last-Event-ID and replay from history.
                channel.subscribers.discard(queue)
                self._end(queue)
        if type_ == TERMINAL_EVENT:
            self.close(run_id)
        return event

    def close(self, run_id: str) -> None:
        channel = self._channels.get(run_id)
        if channel is None or channel.closed:
            return
        channel.closed = True
        channel.closed_at = time.monotonic()
        for queue in list(channel.subscribers):
            self._end(queue)
        channel.subscribers.clear()

    def subscribe(
        self, run_id: str, after_seq: int = 0
    ) -> tuple[list[PipelineEvent], asyncio.Queue[PipelineEvent | None] | None]:
        """Return the replay and, while the run is open, a live queue.

        Taking the history snapshot and registering the queue happen in one
        synchronous step, so no event can fall between the replay and live.
        Raises ``KeyError`` for a run this process does not know.
        """
        channel = self._channels.get(run_id)
        if channel is None:
            raise KeyError(run_id)
        replay = [event for event in channel.history if event.seq > after_seq]
        if channel.closed:
            return replay, None
        queue: asyncio.Queue[PipelineEvent | None] = asyncio.Queue(
            maxsize=self.subscriber_queue_size
        )
        channel.subscribers.add(queue)
        return replay, queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[PipelineEvent | None]) -> None:
        channel = self._channels.get(run_id)
        if channel is not None:
            channel.subscribers.discard(queue)

    def subscriber_count(self, run_id: str) -> int:
        channel = self._channels.get(run_id)
        return len(channel.subscribers) if channel else 0

    def reset(self) -> None:
        for run_id in list(self._channels):
            self.close(run_id)
        self._channels.clear()

    @staticmethod
    def _end(queue: asyncio.Queue[PipelineEvent | None]) -> None:
        with contextlib.suppress(asyncio.QueueFull):
            queue.put_nowait(None)

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [
            run_id
            for run_id, channel in self._channels.items()
            if channel.closed
            and channel.closed_at is not None
            and now - channel.closed_at > self.retention_seconds
        ]
        for run_id in expired:
            self._channels.pop(run_id, None)
        overflow = len(self._channels) - self.max_runs
        if overflow > 0:
            closed = [run_id for run_id, channel in self._channels.items() if channel.closed]
            for run_id in closed[:overflow]:
                self._channels.pop(run_id, None)


pipeline_events = PipelineEventBus()

EventSink = Callable[[str, dict[str, Any]], None]


class NodeFn(Protocol):
    def __call__(self, state: PipelineState) -> Awaitable[dict[str, Any]]: ...


def _tally(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def summarize_node(node: str, state: PipelineState, update: dict[str, Any]) -> dict[str, Any]:
    """Aggregate counts for a finished node: no titles, quotes or names."""
    summary: dict[str, Any] = {}
    if node == "ingest":
        signals = update.get("signals", [])
        summary["signals"] = len(signals)
        summary["new_signals"] = sum(1 for signal in signals if not signal.get("has_obligation"))
    elif node == "triage":
        decisions = update.get("triage", [])
        summary["screened"] = len(decisions)
        summary["set_aside"] = sum(1 for item in decisions if not item.get("relevant", True))
    elif node == "extract":
        summary["obligations"] = len(update.get("extracted", []))
    elif node == "map":
        summary["risks"] = len(update.get("mapped", []))
    elif node == "score":
        scored = update.get("scored", [])
        summary["risks"] = len(scored)
        summary["priorities"] = _tally(scored, "priority")
    elif node == "remediate":
        remediated = update.get("remediated", [])
        summary["risks"] = len(remediated)
        summary["actions"] = sum(len(risk.get("actions", [])) for risk in remediated)
    elif node == "verify":
        summary["statuses"] = _tally(update.get("verified", []), "verification_status")
        summary["attempt"] = int(state.get("repair_attempts", 0))
    elif node == "repair":
        summary["attempt"] = int(update.get("repair_attempts", 0))
        summary["repaired"] = sum(
            1
            for risk in state.get("verified", [])
            if risk.get("verification_status") != "verified"
        )
    elif node == "persist":
        summary["counts"] = dict(update.get("counts", {}))
    if "errors" in update:
        summary["errors_added"] = max(
            0, len(update.get("errors", [])) - len(state.get("errors", []))
        )
    return summary


def _normalize(text: str) -> str:
    return " ".join(text.split()).strip().lower()


def route_after_verify(state: PipelineState, max_attempts: int) -> str:
    """Route to one bounded evidence-repair cycle or straight to persistence."""
    if int(state.get("repair_attempts", 0)) >= max_attempts:
        return "persist"
    unresolved = any(
        item.get("verification_status") != "verified" for item in state.get("verified", [])
    )
    return "repair" if unresolved else "persist"


_STOPWORDS = frozenset(
    ["that", "this", "with", "from", "have", "will", "been", "were", "their", "there", "which", "about", "into", "than", "then", "they", "them", "also", "such", "these", "those", "shall", "should", "would", "could", "must", "may", "more", "most", "other", "some", "only", "over", "under", "after", "before", "when", "where", "while", "what", "your"]
)


def _content_terms(text: str) -> set[str]:
    """Lower-case words of four or more letters, minus common function words."""
    return {
        word
        for word in re.findall(r"[a-z]{4,}", text.lower())
        if word not in _STOPWORDS
    }


def repair_evidence(
    risk: dict[str, Any],
    signal: dict[str, Any],
    chunk_contents: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Re-retrieve a verbatim quote and a valid citation for one risk.

    This is deliberately deterministic: repair only changes evidence, never the
    risk severity or the source text. Among verbatim sentences it picks the one
    sharing the most content words with the risk; a sentence that shares none is
    not attached, so the risk stays unresolved and is persisted as
    ``needs_review`` rather than citing an unrelated sentence.
    """
    source_text = str(signal.get("raw_text") or "")
    normalized_source = _normalize(source_text)
    notes: list[str] = []
    evidence = [dict(item) for item in risk.get("evidence") or []]

    def is_verbatim(quote: str) -> bool:
        normalized = _normalize(quote)
        return bool(normalized) and normalized in normalized_source

    valid_quote = next(
        (
            str(item.get("quote") or "")
            for item in evidence
            if is_verbatim(str(item.get("quote") or ""))
        ),
        "",
    )
    if not valid_quote:
        candidates: list[str] = []
        for item in evidence:
            candidates.append(str(item.get("quote") or ""))
        for content in chunk_contents:
            piece = content.split("\n\n", 1)[-1] if content.startswith("Document:") else content
            candidates.extend(
                sentence.strip()
                for sentence in re.split(r"(?<=[.!?])\s+", piece)
                if sentence.strip()
            )
        candidates.extend(
            sentence.strip()
            for sentence in re.split(r"(?<=[.!?])\s+", source_text)
            if sentence.strip()
        )
        candidates.append(str(signal.get("title") or ""))
        risk_terms = _content_terms(
            " ".join(
                [
                    str(risk.get("title") or ""),
                    str(risk.get("description") or ""),
                    str(risk.get("obligation_title") or ""),
                    *(str(item.get("quote") or "") for item in evidence),
                ]
            )
        )
        best_overlap = 0
        for candidate in candidates:
            if len(candidate) < 20 or not is_verbatim(candidate):
                continue
            overlap = len(risk_terms & _content_terms(candidate))
            if overlap > best_overlap:
                valid_quote, best_overlap = candidate, overlap
        if valid_quote:
            notes.append("Re-retrieved evidence and replaced a non-verbatim quote.")
        else:
            notes.append("No verbatim evidence quote could be re-retrieved.")

    citation_url = next(
        (
            str(item.get("citation_url") or "")
            for item in evidence
            if str(item.get("citation_url") or "").startswith("http")
        ),
        "",
    )
    if not citation_url:
        citation_url = str(signal.get("url") or "")
        if citation_url.startswith("http"):
            notes.append("Restored the source citation URL.")

    if not valid_quote:
        return evidence, notes

    repaired = {
        "quote": valid_quote,
        "citation_url": citation_url,
        "citation_label": str(
            risk.get("citation_label")
            or f"{signal.get('source_name') or 'Monitored source'} — {signal.get('title') or ''}"
        ),
        "confidence": max(
            0.7,
            max(
                (float(item.get("confidence") or 0) for item in evidence),
                default=0,
            ),
        ),
        "supports": "supports",
    }
    if not evidence:
        notes.append("Attached the most relevant verbatim source quote as evidence.")
    return [repaired], notes



def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


class PipelineRunner:
    def __init__(
        self,
        session: AsyncSession,
        actor: UserContext,
        mode: str = "mock",
        on_event: EventSink | None = None,
    ) -> None:
        self.session = session
        self.on_event = on_event
        self.actor = actor
        self.settings = get_settings()
        self.llm = get_llm_client()
        self.mode = (
            "live"
            if mode == "live"
            and self.settings.llm_mode in {"live", "hybrid"}
            and self.settings.llm_live_ready
            else "mock"
        )

    def _build_graph(self):
        graph = StateGraph(PipelineState)
        nodes = {
            "ingest": self._ingest,
            "triage": self._triage,
            "extract": self._extract,
            "map": self._map,
            "score": self._score,
            "remediate": self._remediate,
            "verify": self._verify,
            "repair": self._repair,
            "persist": self._persist,
        }
        for name, fn in nodes.items():
            graph.add_node(name, self._instrument(name, fn))
        graph.set_entry_point("ingest")
        graph.add_edge("ingest", "triage")
        graph.add_edge("triage", "extract")
        graph.add_edge("extract", "map")
        graph.add_edge("map", "score")
        graph.add_edge("score", "remediate")
        graph.add_edge("remediate", "verify")
        graph.add_conditional_edges(
            "verify",
            self._route_after_verify,
            {"repair": "repair", "persist": "persist"},
        )
        graph.add_edge("repair", "verify")
        graph.add_edge("persist", END)
        return graph.compile()

    def _emit(self, type_: str, data: dict[str, Any]) -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(type_, data)
        except Exception:  # noqa: BLE001 - progress events must never break a run
            logger.warning("pipeline progress event %s was not published", type_, exc_info=True)

    def _instrument(
        self,
        name: str,
        fn: NodeFn,
    ) -> NodeFn:
        """Wrap a graph node so it reports start, finish and failure as events."""

        async def node(state: PipelineState) -> dict[str, Any]:
            started = time.perf_counter()
            self._emit("node_started", {"node": name})
            try:
                update = await fn(state)
            except Exception as exc:
                self._emit(
                    "node_failed",
                    {
                        "node": name,
                        "error": type(exc).__name__,
                        "duration_ms": int((time.perf_counter() - started) * 1000),
                    },
                )
                raise
            delay_ms = self.settings.pipeline_node_delay_ms
            if delay_ms and self.on_event is not None:
                # Local demo pacing only (default 0). Mock nodes finish in
                # milliseconds; this keeps each stage visible on the strip.
                await asyncio.sleep(delay_ms / 1000)
            self._emit(
                "node_finished",
                {
                    "node": name,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                    **summarize_node(name, state, update),
                },
            )
            return update

        node.__name__ = f"{name}_node"
        return node

    def _route_after_verify(self, state: PipelineState) -> str:
        return route_after_verify(state, self.settings.pipeline_max_repair_attempts)

    async def run(
        self,
        source_ids: list[uuid.UUID] | None = None,
        trace_id: str | None = None,
        signal_ids: list[uuid.UUID] | None = None,
    ) -> PipelineState:
        trace_id = trace_id or f"run-{uuid.uuid4().hex[:12]}"
        graph = self._build_graph()
        initial: PipelineState = {
            "source_ids": [str(source_id) for source_id in source_ids] if source_ids else None,
            "signal_ids": [str(signal_id) for signal_id in signal_ids] if signal_ids else None,
            "mode": self.mode,
            "trace_id": trace_id,
            "errors": [],
            "persisted": [],
        }
        result = await graph.ainvoke(initial)
        return cast(PipelineState, result)

    async def _ingest(self, state: PipelineState) -> dict[str, Any]:
        limit = (
            self.settings.pipeline_live_max_signals
            if self.mode == "live"
            else self.settings.pipeline_max_signals
        )
        # Unprocessed signals first, so a large sync cannot leave older signals
        # behind a window filled with ones that already have an obligation or
        # were set aside. The id breaks ties among signals from one sync.
        already_handled = or_(
            Signal.status.in_(HANDLED_SIGNAL_STATUSES),
            exists().where(Obligation.signal_id == Signal.id),
        )
        stmt = (
            select(Signal)
            .options(selectinload(Signal.source), selectinload(Signal.supplier))
            .order_by(
                case((already_handled, 1), else_=0),
                Signal.ingested_at.desc(),
                Signal.id,
            )
            .limit(limit)
        )
        source_ids = state.get("source_ids")
        if source_ids:
            stmt = stmt.where(Signal.source_id.in_([uuid.UUID(value) for value in source_ids]))
        signal_ids = state.get("signal_ids")
        if signal_ids:
            stmt = stmt.where(Signal.id.in_([uuid.UUID(value) for value in signal_ids]))
        signals = list((await self.session.execute(stmt)).scalars().all())
        existing = set(
            (await self.session.execute(select(Obligation.signal_id))).scalars().all()
        )
        payload = [
            {
                "id": str(signal.id),
                "source_id": str(signal.source_id),
                "source_name": signal.source.name if signal.source else "",
                "supplier_id": str(signal.supplier_id) if signal.supplier_id else None,
                "supplier_name": signal.supplier.name if signal.supplier else None,
                "external_id": signal.external_id,
                "title": signal.title,
                "summary": signal.summary,
                "raw_text": signal.raw_text,
                "url": signal.url,
                "jurisdiction": signal.jurisdiction,
                "signal_type": signal.signal_type,
                "severity": signal.severity,
                "published_at": signal.published_at.isoformat(),
                "metadata": signal.extra or {},
                "status": signal.status,
                "has_obligation": signal.id in existing,
                "triage": (signal.extra or {}).get("triage"),
            }
            for signal in signals
        ]
        return {"signals": payload}

    async def _triage(self, state: PipelineState) -> dict[str, Any]:
        """Gate candidate signals on relevance to the company before extraction."""
        signals = state.get("signals", [])
        errors = list(state.get("errors", []))
        candidates = [
            signal
            for signal in signals
            if not signal["has_obligation"] and signal.get("triage") is None
        ]
        if not candidates:
            return {"triage": []}
        profile = await build_profile(self.session)
        if profile is None:
            return {"triage": []}
        decisions: list[dict[str, Any]] = []
        for signal in candidates:
            result = triage_rules(signal, profile)
            if result.borderline and self.mode == "live" and self.llm.live_enabled:
                try:
                    result = await self._live_triage(signal, profile.describe(), result)
                except (LLMUnavailable, ValueError) as exc:
                    result.method = "rules_fallback"
                    errors.append(f"Live triage fallback for {signal['external_id']}: {exc}")
            metadata = result.as_metadata()
            signal["triage"] = metadata
            row = await self.session.get(Signal, uuid.UUID(signal["id"]))
            if row is not None:
                row.extra = {**(row.extra or {}), "triage": metadata}
                if not result.relevant:
                    row.status = "not_applicable"
            decisions.append({"signal_id": signal["id"], "title": signal["title"], **metadata})
        await self.session.flush()
        # The pipeline.triage audit entry is written in _persist: record_audit
        # holds the audit-chain lock until commit, and writing it here would
        # block every other audited write through the LLM stages of the run.
        return {"signals": signals, "triage": decisions, "errors": errors}

    async def _live_triage(
        self, signal: dict[str, Any], profile_text: str, rules: TriageResult
    ) -> TriageResult:
        user = (
            f"{profile_text}\n\n"
            f"Signal title: {signal['title']}\n"
            f"Source: {signal['source_name']} ({signal['jurisdiction']})\n"
            f"Summary: {signal['summary'][:1500]}\n\n"
            f"Rule-based relevance score: {rules.score:.1f} ({'; '.join(rules.reasons)})"
        )
        parsed, _result = await self.llm.complete_json(
            system=TRIAGE_SYSTEM, user=user, purpose="triage"
        )
        if "relevant" not in parsed:
            raise ValueError("triage response missing 'relevant'")
        reason = str(parsed.get("reason") or "").strip() or "model decision"
        return TriageResult(
            relevant=bool(parsed["relevant"]),
            score=rules.score,
            reasons=[*rules.reasons, f"model: {reason}"],
            method="llm",
            borderline=True,
        )

    async def _extract(self, state: PipelineState) -> dict[str, Any]:
        candidates = [
            signal
            for signal in state.get("signals", [])
            if not signal["has_obligation"]
            and signal.get("status") not in HANDLED_SIGNAL_STATUSES
            and (signal.get("triage") or {}).get("relevant", True)
        ]
        extracted: list[dict[str, Any]] = []
        errors = list(state.get("errors", []))
        no_obligation = 0
        for signal in candidates:
            obligation: ExtractedObligation | None = None
            if self.mode == "live" and self.llm.live_enabled:
                try:
                    obligation = await self._live_extract(signal)
                except (LLMUnavailable, ValueError, TypeError) as exc:
                    errors.append(f"Live extraction fallback for {signal['external_id']}: {exc}")
                    obligation = extract_mock(signal)
                else:
                    if obligation is None:
                        # The model read the source and found no obligation. Do
                        # not let the keyword mock invent one; record the result
                        # so the signal is not sent to the model again.
                        no_obligation += 1
                        await self._mark_no_obligation(signal, state.get("trace_id"))
            else:
                obligation = extract_mock(signal)
            if obligation is not None:
                extracted.append(obligation.model_dump(mode="json"))
        message = (
            f"Extracted {len(extracted)} new obligation(s) from {len(candidates)} candidate signal(s)."
            if candidates
            else "No new signals require extraction; the risk register is up to date."
        )
        if no_obligation:
            message += f" The model found no obligation in {no_obligation} signal(s)."
        return {"extracted": extracted, "errors": errors, "message": message}

    async def _mark_no_obligation(self, signal: dict[str, Any], trace_id: str | None) -> None:
        row = await self.session.get(Signal, uuid.UUID(signal["id"]))
        if row is None:
            return
        row.status = "processed"
        row.extra = {
            **(row.extra or {}),
            "extraction": {"obligation_found": False, "method": "llm", "trace_id": trace_id},
        }
        signal["status"] = "processed"
        await self.session.flush()

    async def _live_extract(self, signal: dict[str, Any]) -> ExtractedObligation | None:
        user = (
            f"Signal title: {signal['title']}\n"
            f"Source: {signal['source_name']}\n"
            f"Jurisdiction: {signal['jurisdiction']}\n"
            f"Published: {signal['published_at']}\n"
            f"URL: {signal['url']}\n\n"
            f"Source text:\n{signal['raw_text'][:10000]}"
        )
        parsed, _result = await self.llm.complete_json(
            system=EXTRACTION_SYSTEM, user=user, purpose="extraction"
        )
        items = parsed.get("obligations")
        if items is None or items == []:
            return None
        if not isinstance(items, list) or not isinstance(items[0], dict):
            raise ValueError("extraction response 'obligations' is not a list of objects")
        # The pipeline, not the model, owns these identifiers.
        item = {
            key: value
            for key, value in items[0].items()
            if key not in {"signal_id", "source_id", "signal_title"}
        }
        return ExtractedObligation(
            signal_id=str(signal["id"]),
            source_id=str(signal["source_id"]),
            signal_title=str(signal["title"]),
            **item,
        )

    async def _map(self, state: PipelineState) -> dict[str, Any]:
        by_id = {signal["id"]: signal for signal in state.get("signals", [])}
        mapped: list[dict[str, Any]] = []
        errors = list(state.get("errors", []))
        for obligation in state.get("extracted", []):
            signal = by_id.get(obligation["signal_id"])
            if signal is None:
                errors.append(f"Missing signal for obligation {obligation['title']}")
                continue
            risk = map_mock(signal, obligation)
            if self.mode == "live" and self.llm.live_enabled:
                try:
                    risk.rationale = await self._live_rationale(signal, risk.model_dump())
                except LLMUnavailable as exc:
                    errors.append(f"Live rationale fallback for {signal['external_id']}: {exc}")
            risk_dict = risk.model_dump(mode="json")
            risk_dict["evidence"] = [
                {
                    "quote": risk.evidence_quote,
                    "citation_url": risk.citation_url,
                    "citation_label": risk.citation_label,
                    "confidence": risk.confidence,
                    "supports": "supports",
                }
            ]
            mapped.append(risk_dict)
        return {"mapped": mapped, "errors": errors}

    async def _live_rationale(self, signal: dict[str, Any], risk: dict[str, Any]) -> str:
        user = (
            f"Signal: {signal['title']}\n{signal['summary']}\n\n"
            f"Risk title: {risk['title']}\n"
            f"Severity: {risk['severity']}, likelihood: {risk['likelihood']}, exposure: {risk['exposure']}\n"
            f"Evidence quote: {risk['evidence_quote']}\n"
            "Write 2-3 sentences of rationale."
        )
        parsed, _result = await self.llm.complete_json(
            system=RATIONALE_SYSTEM, user=user, purpose="rationale"
        )
        rationale = str(parsed.get("rationale") or "").strip()
        return rationale or str(risk["rationale"])

    async def _score(self, state: PipelineState) -> dict[str, Any]:
        scored: list[dict[str, Any]] = []
        for risk in state.get("mapped", []):
            score_data = score_risk(risk["severity"], risk["likelihood"], risk["exposure"])
            scored.append(
                {
                    **risk,
                    "score": score_data["score"],
                    "priority": score_data["priority"],
                    "score_breakdown": score_data,
                }
            )
        return {"scored": scored}

    async def _remediate(self, state: PipelineState) -> dict[str, Any]:
        by_id = {signal["id"]: signal for signal in state.get("signals", [])}
        remediated: list[dict[str, Any]] = []
        for risk in state.get("scored", []):
            signal = by_id.get(risk["signal_id"])
            if signal is None:
                continue
            actions = remediation_mock(signal, risk)
            remediated.append(
                {
                    **risk,
                    "actions": [action.model_dump(mode="json") for action in actions],
                }
            )
        return {"remediated": remediated}

    async def _verify(self, state: PipelineState) -> dict[str, Any]:
        by_id = {signal["id"]: signal for signal in state.get("signals", [])}
        verified: list[dict[str, Any]] = []
        for risk in state.get("remediated", []):
            signal = by_id.get(risk["signal_id"])
            if signal is None:
                continue
            result = (
                await verify_risk_live(risk, signal)
                if self.mode == "live"
                else verify_risk(risk, signal)
            )
            verified.append(
                {
                    **risk,
                    "verification_status": result.status,
                    "verification_notes": result.notes,
                    "verification_confidence": result.confidence,
                }
            )
        routing = list(state.get("routing", []))
        statuses: dict[str, int] = {}
        for item in verified:
            status = str(item.get("verification_status") or "unknown")
            statuses[status] = statuses.get(status, 0) + 1
        routing.append(
            {
                "node": "verify",
                "attempt": int(state.get("repair_attempts", 0)),
                "statuses": statuses,
            }
        )
        return {"verified": verified, "routing": routing}

    async def _repair(self, state: PipelineState) -> dict[str, Any]:
        by_id = {signal["id"]: signal for signal in state.get("signals", [])}
        attempt = int(state.get("repair_attempts", 0)) + 1
        routing = list(state.get("routing", []))
        repaired: list[dict[str, Any]] = []
        for risk in state.get("verified", []):
            if risk.get("verification_status") == "verified":
                repaired.append(risk)
                continue
            signal = by_id.get(risk["signal_id"])
            if signal is None:
                repaired.append(risk)
                continue
            chunks = list(
                (
                    await self.session.execute(
                        select(EvidenceChunk.content)
                        .where(EvidenceChunk.signal_id == uuid.UUID(risk["signal_id"]))
                        .limit(3)
                    )
                )
                .scalars()
                .all()
            )
            evidence, notes = repair_evidence(risk, signal, chunks)
            routing.append(
                {
                    "node": "repair",
                    "attempt": attempt,
                    "risk": risk.get("title"),
                    "previous_status": risk.get("verification_status"),
                    "notes": notes,
                    "chunks_retrieved": len(chunks),
                }
            )
            repaired.append(
                {
                    **risk,
                    "evidence": evidence,
                    "verification_notes": [
                        *(risk.get("verification_notes") or []),
                        *notes,
                    ],
                }
            )
        return {
            "verified": repaired,
            "repair_attempts": attempt,
            "routing": routing,
        }

    async def _persist(self, state: PipelineState) -> dict[str, Any]:
        company_id = (await self.session.execute(select(Company.id).limit(1))).scalar_one_or_none()
        if company_id is None:
            return {
                "persisted": [],
                "errors": [*state.get("errors", []), "No company exists; seed the database first."],
                "counts": {"signals": len(state.get("signals", [])), "risks": 0, "actions": 0},
            }

        obligations_by_signal = {
            obligation["signal_id"]: obligation for obligation in state.get("extracted", [])
        }
        persisted: list[str] = []
        errors = list(state.get("errors", []))
        action_count = 0
        for risk_data in state.get("verified", []):
            signal_uuid = uuid.UUID(risk_data["signal_id"])
            signal = await self.session.get(Signal, signal_uuid)
            if signal is None:
                errors.append(f"Signal disappeared during persist: {risk_data['signal_id']}")
                continue
            obligation_data = obligations_by_signal.get(risk_data["signal_id"])
            if obligation_data is None:
                errors.append(f"Missing obligation data for signal {risk_data['signal_id']}")
                continue

            try:
                async with self.session.begin_nested():
                    existing_obligation = (
                        await self.session.execute(
                            select(Obligation).where(Obligation.signal_id == signal_uuid).limit(1)
                        )
                    ).scalar_one_or_none()
                    if existing_obligation is None:
                        obligation = Obligation(
                            signal_id=signal_uuid,
                            source_id=uuid.UUID(obligation_data["source_id"]),
                            title=obligation_data["title"],
                            description=obligation_data.get("description", ""),
                            jurisdiction=obligation_data.get("jurisdiction", "GLOBAL"),
                            obligation_type=obligation_data.get(
                                "obligation_type", "due_diligence"
                            ),
                            applies_to=obligation_data.get("applies_to", "company"),
                            effective_date=_parse_date(obligation_data.get("effective_date")),
                            confidence=float(obligation_data.get("confidence", 0.7)),
                            citation_url=obligation_data.get("citation_url", ""),
                            citation_quote=obligation_data.get("citation_quote", ""),
                            section_path=obligation_data.get("section_path", ""),
                            status="active",
                        )
                        self.session.add(obligation)
                        await self.session.flush()
                    else:
                        obligation = existing_obligation

                    risk = Risk(
                        company_id=company_id,
                        supplier_id=uuid.UUID(risk_data["supplier_id"])
                        if risk_data.get("supplier_id")
                        else None,
                        obligation_id=obligation.id,
                        title=risk_data["title"],
                        description=risk_data["description"],
                        category=risk_data["category"],
                        severity=risk_data["severity"],
                        likelihood=risk_data["likelihood"],
                        exposure=risk_data["exposure"],
                        score=float(risk_data["score"]),
                        priority=risk_data["priority"],
                        status="open",
                        rationale=risk_data["rationale"],
                        confidence=float(risk_data.get("confidence", 0.75)),
                        verification_status=risk_data["verification_status"],
                        score_breakdown=risk_data["score_breakdown"],
                        extra={
                            "generated_by": "langgraph-pipeline",
                            "prompt_version": PROMPT_VERSION,
                            "mode": self.mode,
                            "trace_id": state.get("trace_id"),
                            "verification_notes": risk_data.get("verification_notes", []),
                            "repair_attempts": int(state.get("repair_attempts", 0)),
                            "routing": [
                                event
                                for event in state.get("routing", [])
                                if event.get("risk") == risk_data["title"]
                            ],
                        },
                    )
                    self.session.add(risk)
                    await self.session.flush()

                    chunks = list(
                        (
                            await self.session.execute(
                                select(EvidenceChunk).where(EvidenceChunk.signal_id == signal_uuid)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for evidence in risk_data.get("evidence", []):
                        quote = str(evidence.get("quote") or "")
                        chunk = next(
                            (
                                item
                                for item in chunks
                                if quote and quote.lower() in item.content.lower()
                            ),
                            chunks[0] if chunks else None,
                        )
                        self.session.add(
                            RiskEvidence(
                                risk_id=risk.id,
                                evidence_chunk_id=chunk.id if chunk else None,
                                quote=quote,
                                citation_url=evidence.get("citation_url", ""),
                                citation_label=evidence.get("citation_label", ""),
                                confidence=float(evidence.get("confidence", 0.75)),
                                supports=evidence.get("supports", "supports"),
                            )
                        )

                    for action_data in risk_data.get("actions", []):
                        self.session.add(
                            RemediationAction(
                                risk_id=risk.id,
                                title=action_data["title"],
                                description=action_data.get("description", ""),
                                owner_role=action_data.get("owner_role", "analyst"),
                                due_date=_parse_date(action_data.get("due_date")),
                                priority=action_data.get("priority", "medium"),
                                status="draft",
                                automated=bool(action_data.get("automated", False)),
                            )
                        )

                    signal.status = "processed"
                    await record_audit(
                        self.session,
                        actor=self.actor,
                        action="risk.created",
                        entity_type="risk",
                        entity_id=str(risk.id),
                        payload={
                            "risk_title": risk.title,
                            "priority": risk.priority,
                            "score": risk.score,
                            "signal_external_id": signal.external_id,
                            "verification_status": risk.verification_status,
                            "mode": self.mode,
                            "demo": True,
                        },
                    )
                    webhooks.risk_created(
                        self.session,
                        risk_id=str(risk.id),
                        title=risk.title,
                        priority=risk.priority,
                        score=risk.score,
                        verification_status=risk.verification_status,
                        trace_id=state.get("trace_id"),
                    )
                    persisted.append(str(risk.id))
                    action_count += len(risk_data.get("actions", []))
            except Exception as exc:
                errors.append(f"Persist failed for {risk_data['title']}: {type(exc).__name__}: {exc}")

        counts = {
            "signals": len(state.get("signals", [])),
            "candidate_signals": len(state.get("extracted", [])),
            "obligations": len(state.get("extracted", [])),
            "risks": len(persisted),
            "actions": action_count,
            "screened": len(state.get("triage", [])),
            "not_applicable": sum(
                1 for item in state.get("triage", []) if not item.get("relevant", True)
            ),
        }
        if counts["not_applicable"]:
            await record_audit(
                self.session,
                actor=self.actor,
                action="pipeline.triage",
                entity_type="pipeline",
                entity_id=state.get("trace_id") or "pipeline",
                payload={
                    "screened": counts["screened"],
                    "not_applicable": counts["not_applicable"],
                    "trace_id": state.get("trace_id"),
                },
            )
        await record_audit(
            self.session,
            actor=self.actor,
            action="pipeline.run",
            entity_type="agent_run",
            entity_id=state.get("trace_id", ""),
            payload={**counts, "mode": self.mode, "demo": True},
        )
        message = (
            f"Created {len(persisted)} cited risk(s) and {action_count} draft action(s)."
            if persisted
            else state.get("message", "No new risks were created.")
        )
        if counts["not_applicable"]:
            message += (
                f" Triage set aside {counts['not_applicable']} of {counts['screened']}"
                " new signal(s) as not applicable to the company profile."
            )
        return {
            "persisted": persisted,
            "errors": errors,
            "counts": counts,
            "message": message,
        }
