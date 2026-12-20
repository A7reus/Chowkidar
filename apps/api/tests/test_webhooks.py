from __future__ import annotations

import json
import logging
import sys
import time
import types
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from app.core.auth import Role, UserContext
from app.core.config import Settings, get_settings
from app.services import webhooks
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

SECRET = "whsec-test-secret-value-0123456789"
SLACK_URL = "https://hooks.slack.com/services/T000/B000/SuperSecretToken?x=1"
PUBLIC_URL = "https://hooks.example.com/chowkidar?token=abc"


@pytest.fixture(autouse=True)
def _no_litellm(monkeypatch: pytest.MonkeyPatch) -> None:
    # Importing the real litellm loads the repo .env into os.environ.
    monkeypatch.setitem(sys.modules, "litellm", types.SimpleNamespace())


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_resolve(host: str, port: int) -> list[str]:
        return {"hooks.slack.com": ["34.0.0.10"], "hooks.example.com": ["93.184.216.34"]}.get(
            host, ["93.184.216.34"]
        )

    monkeypatch.setattr(webhooks, "_resolve", fake_resolve)


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "production",
        "auth_mode": "dev",
        "webhook_urls": PUBLIC_URL,
        "webhook_secret": SECRET,
        "webhook_timeout_seconds": 2.0,
        "webhook_max_attempts": 3,
        "web_url": "https://app.chowkidar.test",
    }
    values.update(overrides)
    base = Settings(_env_file=None).model_dump()  # pyright: ignore[reportCallIssue]
    return Settings.model_construct(**{**base, **values})


class Recorder:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return httpx.Response(item)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


class Sleeps:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def _payload(settings: Settings) -> dict[str, Any]:
    return webhooks.build_event(
        webhooks.EVENT_PIPELINE_COMPLETED,
        data={"counts": {"risks": 2}},
        link_path="/risks",
        summary="Pipeline run run-1 completed.",
        settings=settings,
    )


# --------------------------------------------------------------------------- #
# Payload and signature
# --------------------------------------------------------------------------- #


def test_payload_has_event_id_timestamp_link_and_slack_text() -> None:
    payload = _payload(_settings())
    assert payload["event"] == "pipeline.completed"
    uuid.UUID(payload["id"])
    datetime.fromisoformat(payload["timestamp"])
    assert payload["link"] == "https://app.chowkidar.test/risks"
    assert payload["text"].startswith("[Chowkidar] Pipeline run run-1 completed.")
    assert payload["text"].endswith(payload["link"])


def test_signature_round_trip_and_tamper_detection() -> None:
    body = b'{"event":"risk.created"}'
    ts = str(int(time.time()))
    signature = webhooks.sign(SECRET, ts, body)
    assert signature.startswith("sha256=") and len(signature) == 7 + 64
    assert webhooks.verify_signature(SECRET, ts, body, signature)
    assert not webhooks.verify_signature(SECRET, ts, body + b" ", signature)
    assert not webhooks.verify_signature("other-secret", ts, body, signature)
    old = str(int(time.time()) - 3600)
    assert not webhooks.verify_signature(SECRET, old, body, webhooks.sign(SECRET, old, body))
    assert not webhooks.verify_signature(SECRET, "not-a-number", body, signature)


async def test_delivery_is_signed_over_timestamp_and_raw_body() -> None:
    settings = _settings()
    recorder = Recorder([200])
    payload = _payload(settings)
    async with recorder.client() as client:
        result = await webhooks.deliver(PUBLIC_URL, payload, settings=settings, client=client)
    assert result.ok and result.attempts == 1 and result.status_code == 200
    request = recorder.requests[0]
    assert request.method == "POST"
    assert request.headers["X-Chowkidar-Event"] == "pipeline.completed"
    assert request.headers["X-Chowkidar-Delivery"] == payload["id"]
    assert request.headers["Content-Type"] == "application/json"
    assert webhooks.verify_signature(
        SECRET,
        request.headers["X-Chowkidar-Timestamp"],
        request.content,
        request.headers["X-Chowkidar-Signature"],
    )
    assert json.loads(request.content) == payload


async def test_no_signature_header_without_secret() -> None:
    settings = _settings(webhook_secret="")
    recorder = Recorder([204])
    async with recorder.client() as client:
        result = await webhooks.deliver(
            PUBLIC_URL, _payload(settings), settings=settings, client=client
        )
    assert result.ok
    assert "X-Chowkidar-Signature" not in recorder.requests[0].headers


# --------------------------------------------------------------------------- #
# Retries
# --------------------------------------------------------------------------- #


async def test_retries_with_exponential_backoff_then_succeeds() -> None:
    settings = _settings()
    recorder = Recorder([503, 429, 200])
    sleeps = Sleeps()
    async with recorder.client() as client:
        result = await webhooks.deliver(
            PUBLIC_URL, _payload(settings), settings=settings, client=client, sleep=sleeps
        )
    assert result.ok and result.attempts == 3
    assert sleeps.calls == [0.5, 1.0]
    assert len(recorder.requests) == 3


async def test_retries_are_bounded() -> None:
    settings = _settings(webhook_max_attempts=3)
    recorder = Recorder([500])
    sleeps = Sleeps()
    async with recorder.client() as client:
        result = await webhooks.deliver(
            PUBLIC_URL, _payload(settings), settings=settings, client=client, sleep=sleeps
        )
    assert not result.ok and result.attempts == 3 and result.status_code == 500
    assert result.error == "HTTP 500"
    assert len(recorder.requests) == 3
    assert sleeps.calls == [0.5, 1.0]


async def test_client_errors_are_not_retried() -> None:
    settings = _settings()
    recorder = Recorder([404])
    sleeps = Sleeps()
    async with recorder.client() as client:
        result = await webhooks.deliver(
            PUBLIC_URL, _payload(settings), settings=settings, client=client, sleep=sleeps
        )
    assert not result.ok and result.attempts == 1 and result.status_code == 404
    assert sleeps.calls == []


async def test_network_errors_and_timeouts_are_retried_without_leaking_url() -> None:
    settings = _settings()
    recorder = Recorder(
        [httpx.ConnectError(f"cannot reach {PUBLIC_URL}"), httpx.ReadTimeout("slow"), 200]
    )
    async with recorder.client() as client:
        result = await webhooks.deliver(
            PUBLIC_URL, _payload(settings), settings=settings, client=client, sleep=Sleeps()
        )
    assert result.ok and result.attempts == 3

    recorder = Recorder([httpx.ConnectError(f"cannot reach {PUBLIC_URL}")])
    async with recorder.client() as client:
        result = await webhooks.deliver(
            PUBLIC_URL, _payload(settings), settings=settings, client=client, sleep=Sleeps()
        )
    assert not result.ok and result.error == "ConnectError"
    assert "token" not in (result.error or "")


# --------------------------------------------------------------------------- #
# SSRF guard
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.com/x",  # plain http outside local dev
        "https://10.0.0.5/hook",
        "https://192.168.1.10/hook",
        "https://169.254.169.254/latest/meta-data",  # cloud metadata (link-local)
        "https://127.0.0.1:8080/hook",
        "https://localhost/hook",
        "https://[::1]/hook",
        "https://user:pass@hooks.example.com/hook",
        "ftp://hooks.example.com/hook",
        "not a url",
    ],
)
async def test_ssrf_guard_refuses_without_sending(url: str) -> None:
    settings = _settings(webhook_urls=url)
    recorder = Recorder([200])
    async with recorder.client() as client:
        result = await webhooks.deliver(url, _payload(settings), settings=settings, client=client)
    assert result.refused and not result.ok and result.attempts == 0
    assert recorder.requests == []


async def test_ssrf_guard_refuses_hostname_resolving_to_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def private_resolve(host: str, port: int) -> list[str]:
        return ["93.184.216.34", "10.1.2.3"]

    monkeypatch.setattr(webhooks, "_resolve", private_resolve)
    with pytest.raises(webhooks.WebhookRefusedError):
        await webhooks.validate_webhook_url("https://rebind.example.com/hook", _settings())


async def test_local_dev_allows_http_loopback_but_not_private_or_link_local() -> None:
    dev = _settings(app_env="development")
    assert await webhooks.validate_webhook_url("http://127.0.0.1:8099/hook", dev)
    assert await webhooks.validate_webhook_url("http://localhost:8099/hook", dev)
    for url in ("http://10.0.0.5/hook", "http://169.254.169.254/", "http://172.16.0.1/"):
        with pytest.raises(webhooks.WebhookRefusedError):
            await webhooks.validate_webhook_url(url, dev)


# --------------------------------------------------------------------------- #
# Redaction and audit
# --------------------------------------------------------------------------- #


def test_redact_url_hides_path_and_query() -> None:
    redacted = webhooks.redact_url(SLACK_URL)
    assert redacted.startswith("https://hooks.slack.com/…#")
    assert "SuperSecretToken" not in redacted
    assert "services" not in redacted
    assert "x=1" not in redacted


async def test_deliver_all_audits_each_outcome_without_secret_or_url_path() -> None:
    settings = _settings(webhook_urls=f"{SLACK_URL},https://10.0.0.9/hook")
    recorder = Recorder([200])
    audited: list[dict[str, Any]] = []

    async def capture(payload: dict[str, Any], result: Any, signed: bool) -> None:
        audited.append(
            {
                "action": f"webhook.{result.outcome}",
                **webhooks.audit_payload(payload, result, signed=signed),
            }
        )

    async with recorder.client() as client:
        results = await webhooks.deliver_all(
            _payload(settings), settings=settings, client=client, audit=capture
        )
    assert [r.outcome for r in results] == ["delivered", "refused"]
    assert [a["action"] for a in audited] == ["webhook.delivered", "webhook.refused"]
    assert audited[0]["signed"] is True and audited[0]["status_code"] == 200
    dumped = json.dumps(audited)
    assert SECRET not in dumped
    assert "SuperSecretToken" not in dumped
    assert "x=1" not in dumped


def test_httpx_request_log_lines_for_webhook_urls_are_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "webhook_urls", SLACK_URL)
    log_filter = webhooks._RedactWebhookURLs()
    leaking = logging.LogRecord(
        "httpx", logging.INFO, __file__, 1, "HTTP Request: POST %s", (SLACK_URL,), None
    )
    other = logging.LogRecord(
        "httpx", logging.INFO, __file__, 1, "HTTP Request: GET %s", ("https://x.test",), None
    )
    assert log_filter.filter(leaking) is False
    assert log_filter.filter(other) is True


# --------------------------------------------------------------------------- #
# Disabled mode and queueing
# --------------------------------------------------------------------------- #


def test_disabled_mode_queues_nothing() -> None:
    settings = _settings(webhook_urls="")
    assert settings.webhooks_enabled is False
    session = SimpleNamespace(info={})
    assert (
        webhooks.enqueue(
            session,  # type: ignore[arg-type]
            "pipeline.completed",
            data={},
            link_path="/",
            summary="x",
            settings=settings,
        )
        is None
    )
    assert session.info == {}


async def test_disabled_mode_delivers_nothing() -> None:
    settings = _settings(webhook_urls="")
    recorder = Recorder([200])
    async with recorder.client() as client:
        results = await webhooks.deliver_all(_payload(settings), settings=settings, client=client)
    assert results == [] and recorder.requests == []


def _sqlite_session() -> Session:
    return Session(create_engine("sqlite://"))


def test_events_are_scheduled_only_after_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[dict[str, Any]] = []
    monkeypatch.setattr(webhooks, "schedule", scheduled.append)
    monkeypatch.setattr(get_settings(), "webhook_urls", PUBLIC_URL)
    with _sqlite_session() as session:
        session.connection()
        webhooks.enqueue(
            session, "pipeline.completed", data={}, link_path="/risks", summary="done"
        )
        assert scheduled == [] and len(webhooks.pending(session)) == 1
        session.commit()
    assert [p["event"] for p in scheduled] == ["pipeline.completed"]


def test_rollback_discards_queued_events(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[dict[str, Any]] = []
    monkeypatch.setattr(webhooks, "schedule", scheduled.append)
    monkeypatch.setattr(get_settings(), "webhook_urls", PUBLIC_URL)
    with _sqlite_session() as session:
        session.connection()
        webhooks.enqueue(session, "risk.created", data={}, link_path="/", summary="x")
        session.rollback()
        assert webhooks.pending(session) == []
        session.connection()
        session.commit()
    assert scheduled == []


async def test_schedule_runs_delivery_as_background_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delivered: list[str] = []

    async def fake_deliver_all(payload: dict[str, Any], **_: Any) -> list[Any]:
        delivered.append(payload["event"])
        return []

    monkeypatch.setattr(webhooks, "deliver_all", fake_deliver_all)
    task = webhooks.schedule({"event": "risk.created", "id": "1"})
    assert task is not None and delivered == []  # not awaited inline
    await webhooks.drain(1.0)
    assert delivered == ["risk.created"]


# --------------------------------------------------------------------------- #
# Event triggers
# --------------------------------------------------------------------------- #


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "webhook_urls", PUBLIC_URL)


@pytest.mark.parametrize(
    ("priority", "sent"), [("critical", True), ("high", True), ("medium", False), ("low", False)]
)
def test_risk_created_only_for_critical_and_high(
    enabled: None, priority: str, sent: bool
) -> None:
    session = SimpleNamespace(info={})
    webhooks.risk_created(
        session,  # type: ignore[arg-type]
        risk_id="r-1",
        title="Forced-labour exposure",
        priority=priority,
        score=82.0,
        verification_status="verified",
        trace_id="run-1",
    )
    queued = webhooks.pending(session)  # type: ignore[arg-type]
    assert bool(queued) is sent
    if sent:
        assert queued[0]["event"] == "risk.created"
        assert queued[0]["link"].endswith("/risks/r-1")
        assert priority.upper() in queued[0]["text"]


class _FakeResult:
    def __init__(self, value: Any) -> None:
        self.value = value

    def scalar_one_or_none(self) -> Any:
        return self.value


class _FakeSession:
    def __init__(self, value: Any = None) -> None:
        self.info: dict[str, Any] = {}
        self.value = value
        self.added: list[Any] = []

    async def execute(self, *_: Any, **__: Any) -> _FakeResult:
        return _FakeResult(self.value)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    def add(self, obj: Any) -> None:
        self.added.append(obj)


async def test_approval_decision_queues_approval_decided(
    enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.models import Approval, Risk
    from app.services import approvals

    async def no_audit(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(approvals, "record_audit", no_audit)
    monkeypatch.setattr(approvals, "approval_out", lambda approval: approval)
    risk_id = uuid.uuid4()
    approval = Approval(
        id=uuid.uuid4(),
        risk_id=risk_id,
        status="pending",
        assigned_to="approver@chowkidar.demo",
        extra={},
    )
    approval.risk = Risk(id=risk_id, title="Tier-2 dye house audit gap")
    approval.action = None
    session = _FakeSession(approval)
    actor = UserContext(
        id="a", email="approver@chowkidar.demo", name="Approver", role=Role.APPROVER
    )
    await approvals.decide_approval(
        session,  # type: ignore[arg-type]
        approval.id,
        decision="approve",
        rationale="Evidence checked.",
        actor=actor,
    )
    queued = webhooks.pending(session)  # type: ignore[arg-type]
    assert [p["event"] for p in queued] == ["approval.decided"]
    assert queued[0]["data"]["status"] == "approved"
    assert queued[0]["link"].endswith(f"/risks/{risk_id}")
    assert "approver@chowkidar.demo" not in json.dumps(queued[0])


async def test_pipeline_completion_queues_pipeline_completed_with_counts(
    enabled: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.schemas import AgentRunOut
    from app.services import pipeline

    class FakeRunner:
        def __init__(self, *_: Any, **__: Any) -> None:
            self.mode = "mock"

        async def run(self, **_: Any) -> dict[str, Any]:
            return {
                "persisted": [],
                "counts": {"signals": 4, "risks": 2, "actions": 3},
                "errors": [],
                "message": "ok",
            }

    def fake_run_out(run: Any) -> AgentRunOut:
        return AgentRunOut(
            id=uuid.uuid4(),
            workflow=run.workflow,
            status=run.status,
            input=run.input,
            output=run.output,
            error=None,
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
            trace_id=run.trace_id,
        )

    monkeypatch.setattr(pipeline, "PipelineRunner", FakeRunner)
    monkeypatch.setattr(pipeline, "agent_run_out", fake_run_out)
    session = _FakeSession()
    actor = UserContext(id="automation", email="automation@x", name="automation", role=Role.ANALYST)
    await pipeline.run_pipeline(session, actor, source_ids=None, mode="mock")  # type: ignore[arg-type]
    queued = webhooks.pending(session)  # type: ignore[arg-type]
    assert [p["event"] for p in queued] == ["pipeline.completed"]
    assert queued[0]["data"]["counts"] == {"signals": 4, "risks": 2, "actions": 3}
    assert "2 new risk(s) and 3 draft action(s) from 4 signal(s)" in queued[0]["text"]


# --------------------------------------------------------------------------- #
# Admin endpoints
# --------------------------------------------------------------------------- #


async def test_webhook_admin_endpoints_require_admin_and_report_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.ratelimit import limiter
    from app.main import app

    limiter.reset()
    cached = get_settings()
    monkeypatch.setattr(cached, "auth_mode", "dev")
    monkeypatch.setattr(cached, "demo_mode", True)
    monkeypatch.setattr(cached, "webhook_urls", "")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        forbidden = await client.post("/api/v1/webhooks/test", headers={"X-Demo-Role": "analyst"})
        assert forbidden.status_code == 403

        disabled = await client.post("/api/v1/webhooks/test", headers={"X-Demo-Role": "admin"})
        assert disabled.status_code == 200
        assert disabled.json() == {"enabled": False, "delivery_id": None, "results": []}

        monkeypatch.setattr(cached, "webhook_urls", SLACK_URL)
        monkeypatch.setattr(cached, "webhook_secret", SECRET)
        calls: list[dict[str, Any]] = []

        async def fake_deliver_all(payload: dict[str, Any], **kwargs: Any) -> list[Any]:
            calls.append({"payload": payload, **kwargs})
            return [
                webhooks.DeliveryResult(
                    target=webhooks.redact_url(SLACK_URL), ok=True, attempts=1, status_code=200
                )
            ]

        monkeypatch.setattr(webhooks, "deliver_all", fake_deliver_all)
        sent = await client.post("/api/v1/webhooks/test", headers={"X-Demo-Role": "admin"})
        status = await client.get("/api/v1/webhooks/status", headers={"X-Demo-Role": "admin"})

    assert sent.status_code == 200
    body = sent.json()
    assert body["enabled"] is True and body["results"][0]["outcome"] == "delivered"
    assert calls[0]["payload"]["event"] == "webhook.test"
    assert calls[0]["max_attempts"] == 1
    assert status.json()["enabled"] is True and status.json()["signed"] is True
    assert "SuperSecretToken" not in status.text and SECRET not in status.text
