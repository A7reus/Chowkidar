"""Outbound webhooks: push selected events to people outside the app.

Off unless ``WEBHOOK_URLS`` is set. Events are queued on the database session
and only scheduled after that session commits, so a rolled-back transaction
never notifies anyone and every deep link points at a persisted row. Delivery
runs as an ``asyncio`` background task, off the request path.

Delivery guarantees and boundaries:

* Each target URL passes an SSRF guard before every delivery: ``https`` only
  outside local development, no private, link-local, multicast or reserved
  addresses (loopback is allowed only in local development, for a local
  receiver). Redirects are never followed.
* Short timeout (``WEBHOOK_TIMEOUT_SECONDS``) and bounded retries
  (``WEBHOOK_MAX_ATTEMPTS``) with exponential backoff on network errors,
  ``429`` and ``5xx``. Other ``4xx`` responses are not retried.
* With ``WEBHOOK_SECRET`` set, each request carries
  ``X-Chowkidar-Signature: sha256=<hex>``, an HMAC-SHA256 over
  ``"<X-Chowkidar-Timestamp>.<raw body>"``. See ``verify_signature``.
* One audit event per delivery outcome (``webhook.delivered``,
  ``webhook.failed`` or ``webhook.refused``). The secret is never logged or
  audited, and target URLs are reduced to scheme, host and a fingerprint,
  because Slack and Teams embed their credential in the URL path.
* Best effort: queued deliveries live in process memory, so a process that
  exits before a task finishes drops it. There is no durable outbox.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.auth import Role, UserContext
from app.core.config import Settings, get_settings
from app.mcp.clients.fetch_client import _is_public_ip, _resolve

logger = logging.getLogger("chowkidar.webhooks")

SIGNATURE_HEADER = "X-Chowkidar-Signature"
TIMESTAMP_HEADER = "X-Chowkidar-Timestamp"
EVENT_HEADER = "X-Chowkidar-Event"
DELIVERY_HEADER = "X-Chowkidar-Delivery"
USER_AGENT = "Chowkidar-Webhooks/1"

EVENT_RISK_CREATED = "risk.created"
EVENT_APPROVAL_DECIDED = "approval.decided"
EVENT_PIPELINE_COMPLETED = "pipeline.completed"
EVENT_TEST = "webhook.test"

# risk.created is only sent for these priorities; lower ones stay in the app.
NOTIFY_PRIORITIES = frozenset({"critical", "high"})

_PENDING_KEY = "chowkidar_pending_webhooks"
_BACKOFF_BASE_SECONDS = 0.5

WEBHOOK_ACTOR = UserContext(
    id="system:webhooks",
    email="webhooks@chowkidar.local",
    name="Webhook dispatcher",
    role=Role.ADMIN,
    is_demo=False,
)


class WebhookRefusedError(ValueError):
    """The target URL failed the scheme/host guard."""


@dataclass(frozen=True)
class DeliveryResult:
    target: str  # redacted
    ok: bool
    attempts: int
    status_code: int | None = None
    error: str | None = None
    refused: bool = False

    @property
    def outcome(self) -> Literal["delivered", "failed", "refused"]:
        if self.refused:
            return "refused"
        return "delivered" if self.ok else "failed"


# --------------------------------------------------------------------------- #
# Signing and redaction
# --------------------------------------------------------------------------- #


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """Return ``sha256=<hex>`` over ``"<timestamp>.<body>"``."""
    message = timestamp.encode("ascii") + b"." + body
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(
    secret: str,
    timestamp: str,
    body: bytes,
    signature: str,
    *,
    tolerance_seconds: int = 300,
    now: float | None = None,
) -> bool:
    """Reference receiver check: valid HMAC and a timestamp inside the window.

    Receivers must verify against the raw request body bytes, not re-serialised
    JSON, and should reject replays outside ``tolerance_seconds``.
    """
    try:
        sent_at = int(timestamp)
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    if abs(current - sent_at) > tolerance_seconds:
        return False
    return hmac.compare_digest(sign(secret, timestamp, body), signature or "")


def redact_url(url: str) -> str:
    """Scheme, host and port plus a short fingerprint; never path or query.

    Slack (``/services/T…/B…/<token>``) and Teams put the credential in the
    path, so only the host is safe to show. The fingerprint tells several
    targets on the same host apart.
    """
    fingerprint = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname or "?"
        port = f":{parts.port}" if parts.port else ""
        scheme = parts.scheme or "?"
    except ValueError:
        return f"<invalid url>#{fingerprint}"
    return f"{scheme}://{host}{port}/…#{fingerprint}"


class _RedactWebhookURLs(logging.Filter):
    """Drop httpx's INFO request lines when they would print a webhook URL."""

    def filter(self, record: logging.LogRecord) -> bool:
        urls = get_settings().webhook_url_list
        if not urls:
            return True
        try:
            message = record.getMessage()
        except Exception:
            return True
        return not any(url in message for url in urls)


logging.getLogger("httpx").addFilter(_RedactWebhookURLs())


# --------------------------------------------------------------------------- #
# SSRF guard
# --------------------------------------------------------------------------- #


def _allowed_address(address: str, *, allow_loopback: bool) -> bool:
    if _is_public_ip(address):
        return True
    if not allow_loopback:
        return False
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


async def validate_webhook_url(url: str, settings: Settings) -> str:
    """Return the URL if it may receive webhooks; raise ``WebhookRefusedError``."""
    candidate = (url or "").strip()
    try:
        parts = urlsplit(candidate)
        port = parts.port
    except ValueError as exc:
        raise WebhookRefusedError("Malformed webhook URL") from exc
    local_dev = settings.is_local_dev
    allowed_schemes = {"https", "http"} if local_dev else {"https"}
    if parts.scheme not in allowed_schemes:
        raise WebhookRefusedError(
            "Webhook URLs must use https" + ("" if local_dev else " outside local development")
        )
    host = parts.hostname
    if not host:
        raise WebhookRefusedError("Webhook URL has no host")
    if parts.username or parts.password:
        raise WebhookRefusedError("Webhook URLs with embedded credentials are refused")
    is_localhost_name = host == "localhost" or host.endswith(".localhost")
    if is_localhost_name and not local_dev:
        raise WebhookRefusedError("Loopback webhook targets are refused")
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            addresses = await _resolve(host, port or (443 if parts.scheme == "https" else 80))
        except OSError as exc:
            raise WebhookRefusedError("Webhook host could not be resolved") from exc
    if not addresses:
        raise WebhookRefusedError("Webhook host could not be resolved")
    blocked = [a for a in addresses if not _allowed_address(a, allow_loopback=local_dev)]
    if blocked:
        raise WebhookRefusedError(
            "Webhook host resolves to a private, link-local or reserved address"
        )
    return candidate


# --------------------------------------------------------------------------- #
# Payloads
# --------------------------------------------------------------------------- #


def build_event(
    event_type: str,
    *,
    data: dict[str, Any],
    link_path: str,
    summary: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build a JSON payload with a Slack/Teams-compatible ``text`` field."""
    settings = settings or get_settings()
    link = settings.web_url.rstrip("/") + link_path
    return {
        "id": str(uuid.uuid4()),
        "event": event_type,
        "timestamp": datetime.now(UTC).isoformat(),
        "link": link,
        "text": f"[Chowkidar] {summary} {link}",
        "data": data,
    }


def _encode(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode(
        "utf-8"
    )


# --------------------------------------------------------------------------- #
# Delivery
# --------------------------------------------------------------------------- #

SleepFn = Callable[[float], Awaitable[None]]
AuditFn = Callable[[dict[str, Any], DeliveryResult, bool], Awaitable[None]]


def _retryable(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


async def deliver(
    url: str,
    payload: dict[str, Any],
    *,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
    sleep: SleepFn = asyncio.sleep,
    max_attempts: int | None = None,
) -> DeliveryResult:
    """POST one payload to one URL with the guard, signature and retry policy."""
    settings = settings or get_settings()
    target = redact_url(url)
    try:
        safe_url = await validate_webhook_url(url, settings)
    except WebhookRefusedError as exc:
        return DeliveryResult(target=target, ok=False, attempts=0, error=str(exc), refused=True)

    attempts_allowed = max_attempts or settings.webhook_max_attempts
    body = _encode(payload)
    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=settings.webhook_timeout_seconds, follow_redirects=False
    )
    attempts = 0
    status_code: int | None = None
    error: str | None = None
    try:
        for attempt in range(1, attempts_allowed + 1):
            attempts = attempt
            timestamp = str(int(time.time()))
            headers = {
                "Content-Type": "application/json",
                "User-Agent": USER_AGENT,
                EVENT_HEADER: str(payload.get("event", "")),
                DELIVERY_HEADER: str(payload.get("id", "")),
                TIMESTAMP_HEADER: timestamp,
            }
            if settings.webhook_secret:
                headers[SIGNATURE_HEADER] = sign(settings.webhook_secret, timestamp, body)
            retry = False
            try:
                response = await http.post(
                    safe_url,
                    content=body,
                    headers=headers,
                    timeout=settings.webhook_timeout_seconds,
                    follow_redirects=False,
                )
                status_code = response.status_code
                if 200 <= status_code < 300:
                    return DeliveryResult(
                        target=target, ok=True, attempts=attempt, status_code=status_code
                    )
                error = f"HTTP {status_code}"
                retry = _retryable(status_code)
            except httpx.TimeoutException:
                status_code, error, retry = None, "timeout", True
            except httpx.TransportError as exc:
                # The exception text can echo the URL; keep only the type.
                status_code, error, retry = None, type(exc).__name__, True
            if not retry or attempt == attempts_allowed:
                break
            await sleep(_BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))
    finally:
        if owns_client:
            await http.aclose()
    return DeliveryResult(
        target=target, ok=False, attempts=attempts, status_code=status_code, error=error
    )


async def _audit_with_new_session(
    payload: dict[str, Any], result: DeliveryResult, signed: bool
) -> None:
    from app.core.audit import record_audit
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        await record_audit(
            session,
            actor=WEBHOOK_ACTOR,
            action=f"webhook.{result.outcome}",
            entity_type="webhook",
            entity_id=str(payload.get("id", "")),
            payload=audit_payload(payload, result, signed=signed),
        )
        await session.commit()


def audit_payload(
    payload: dict[str, Any], result: DeliveryResult, *, signed: bool
) -> dict[str, Any]:
    return {
        "event": payload.get("event"),
        "delivery_id": payload.get("id"),
        "target": result.target,
        "outcome": result.outcome,
        "attempts": result.attempts,
        "status_code": result.status_code,
        "error": result.error,
        "signed": signed,
    }


async def deliver_all(
    payload: dict[str, Any],
    *,
    settings: Settings | None = None,
    client: httpx.AsyncClient | None = None,
    sleep: SleepFn = asyncio.sleep,
    audit: AuditFn | None = None,
    max_attempts: int | None = None,
) -> list[DeliveryResult]:
    """Deliver one payload to every configured URL and audit each outcome."""
    settings = settings or get_settings()
    audit_fn = audit or _audit_with_new_session
    signed = bool(settings.webhook_secret)
    results: list[DeliveryResult] = []
    for url in settings.webhook_url_list:
        try:
            result = await deliver(
                url,
                payload,
                settings=settings,
                client=client,
                sleep=sleep,
                max_attempts=max_attempts,
            )
        except Exception as exc:  # defensive: one bad target must not stop the rest
            result = DeliveryResult(
                target=redact_url(url), ok=False, attempts=0, error=type(exc).__name__
            )
        results.append(result)
        log = logger.info if result.ok else logger.warning
        log(
            "webhook %s %s -> %s attempts=%s status=%s error=%s",
            payload.get("event"),
            result.outcome,
            result.target,
            result.attempts,
            result.status_code,
            result.error,
        )
        try:
            await audit_fn(payload, result, signed)
        except Exception:
            logger.exception("webhook audit write failed for %s", result.target)
    return results


# --------------------------------------------------------------------------- #
# Queueing: emit after commit, never on rollback
# --------------------------------------------------------------------------- #

_tasks: set[asyncio.Task[Any]] = set()


def enqueue(
    session: AsyncSession | Session,
    event_type: str,
    *,
    data: dict[str, Any],
    link_path: str,
    summary: str,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Queue an event on the session; it is sent only after the session commits."""
    settings = settings or get_settings()
    if not settings.webhooks_enabled:
        return None
    payload = build_event(
        event_type, data=data, link_path=link_path, summary=summary, settings=settings
    )
    session.info.setdefault(_PENDING_KEY, []).append(payload)
    return payload


def pending(session: AsyncSession | Session) -> list[dict[str, Any]]:
    return list(session.info.get(_PENDING_KEY, []))


def schedule(payload: dict[str, Any]) -> asyncio.Task[Any] | None:
    """Start delivery as a background task on the running loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("webhook %s dropped: no running event loop", payload.get("event"))
        return None
    task = loop.create_task(deliver_all(payload))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


async def drain(wait_seconds: float = 10.0) -> None:
    """Wait for in-flight deliveries (used on shutdown and in tests)."""
    if not _tasks:
        return
    await asyncio.wait(set(_tasks), timeout=wait_seconds)


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    for payload in session.info.pop(_PENDING_KEY, []):
        schedule(payload)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KEY, None)


# --------------------------------------------------------------------------- #
# Event helpers used by the services
# --------------------------------------------------------------------------- #


def risk_created(
    session: AsyncSession | Session,
    *,
    risk_id: str,
    title: str,
    priority: str,
    score: float,
    verification_status: str,
    trace_id: str | None,
) -> dict[str, Any] | None:
    if priority.lower() not in NOTIFY_PRIORITIES:
        return None
    return enqueue(
        session,
        EVENT_RISK_CREATED,
        data={
            "risk_id": risk_id,
            "title": title,
            "priority": priority,
            "score": score,
            "verification_status": verification_status,
            "trace_id": trace_id,
        },
        link_path=f"/risks/{risk_id}",
        summary=f"{priority.upper()} risk (score {score:.0f}): {title}. Review:",
    )


def approval_decided(
    session: AsyncSession | Session,
    *,
    approval_id: str,
    status: str,
    risk_id: str,
    risk_title: str,
    decided_by_name: str,
    decided_by_role: str,
) -> dict[str, Any] | None:
    return enqueue(
        session,
        EVENT_APPROVAL_DECIDED,
        data={
            "approval_id": approval_id,
            "status": status,
            "risk_id": risk_id,
            "risk_title": risk_title,
            "decided_by_name": decided_by_name,
            "decided_by_role": decided_by_role,
        },
        link_path=f"/risks/{risk_id}" if risk_id else "/approvals",
        summary=f"Approval {status} by {decided_by_name} ({decided_by_role}): {risk_title}.",
    )


def pipeline_completed(
    session: AsyncSession | Session,
    *,
    run_id: str,
    trace_id: str,
    counts: dict[str, Any],
    errors: int,
    actor_email: str,
) -> dict[str, Any] | None:
    risks = int(counts.get("risks", 0) or 0)
    actions = int(counts.get("actions", 0) or 0)
    signals = int(counts.get("signals", 0) or 0)
    return enqueue(
        session,
        EVENT_PIPELINE_COMPLETED,
        data={
            "run_id": run_id,
            "trace_id": trace_id,
            "counts": counts,
            "errors": errors,
            "triggered_by": actor_email,
        },
        link_path="/risks",
        summary=(
            f"Pipeline run {trace_id} completed: {risks} new risk(s) and {actions} draft "
            f"action(s) from {signals} signal(s)."
        ),
    )


def build_test_event(actor: UserContext, settings: Settings | None = None) -> dict[str, Any]:
    return build_event(
        EVENT_TEST,
        data={"requested_by": actor.name, "role": actor.role.value},
        link_path="/settings",
        summary=f"Test webhook sent by {actor.name}. If you can read this, delivery works.",
        settings=settings,
    )
