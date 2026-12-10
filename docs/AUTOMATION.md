# Chowkidar: automation and outbound webhooks

This page covers two features that move insights out of the app without anyone
having it open:

1. **Outbound webhooks.** The API pushes signed JSON events to Slack, Teams or
   any HTTPS receiver.
2. **n8n automation.** A self-hosted n8n workflow syncs every live source,
   runs the risk pipeline and can post a summary. It calls key-protected
   machine-to-machine endpoints on the API.

Both are **off by default**. The in-process APScheduler (`ENABLE_SCHEDULER`) is
still the simplest ingestion path, and it is the one the hosted pilot uses. The
hosted pilot does not run n8n.

---

## Outbound webhooks

### Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WEBHOOK_URLS` | empty (off) | Comma-separated target URLs |
| `WEBHOOK_SECRET` | empty | HMAC-SHA256 signing key; without it requests are unsigned |
| `WEBHOOK_TIMEOUT_SECONDS` | `5` | Per-attempt timeout |
| `WEBHOOK_MAX_ATTEMPTS` | `3` | Attempts per target, counting the first |

### Events

| Event | When | Deep link |
|---|---|---|
| `risk.created` | The pipeline persists a risk with priority `critical` or `high`. Lower priorities are not sent | `/risks/{id}` |
| `approval.decided` | An approver or admin approves or rejects an action | `/risks/{risk_id}` |
| `pipeline.completed` | A pipeline run finishes, with its counts | `/risks` |
| `webhook.test` | An admin presses **Send test webhook** on the Settings page | `/settings` |

Events are queued on the database session and only scheduled **after the
commit**. A rolled-back transaction sends nothing, and every link points at a
row that exists. The SQLAlchemy `after_commit` and `after_rollback` hooks are in
`apps/api/app/services/webhooks.py`.

### Payload

Shape, abbreviated from the verification run:

```json
{
  "id": "f2d69bfc-4f6e-4078-9dc9-d5ede78f8fc4",
  "event": "approval.decided",
  "timestamp": "<ISO-8601, UTC>",
  "link": "https://<WEB_URL>/risks/d27b7745-…",
  "text": "[Chowkidar] Approval rejected by Ayesha Rahman (admin): <risk title>. https://<WEB_URL>/risks/d27b7745-…",
  "data": { "approval_id": "…", "status": "rejected", "risk_id": "…", "risk_title": "…",
            "decided_by_name": "Ayesha Rahman", "decided_by_role": "admin" }
}
```

`text` is a complete one-line message, so a Slack incoming webhook or a Teams
webhook that accepts `{"text": …}` can use the URL directly. Approver email
addresses and approval rationales are not included.

### Headers and signature

| Header | Value |
|---|---|
| `X-Chowkidar-Event` | Event name |
| `X-Chowkidar-Delivery` | Same value as the payload `id`; use it to deduplicate retries |
| `X-Chowkidar-Timestamp` | Unix seconds when this attempt was sent |
| `X-Chowkidar-Signature` | `sha256=<hex>`, an HMAC-SHA256 with `WEBHOOK_SECRET` over `"<timestamp>.<raw body>"` (sent only when the secret is set) |

How a receiver verifies a request:

1. Read the **raw** request body bytes. Do not re-serialize the JSON.
2. Compute `HMAC_SHA256(secret, timestamp + "." + body)` as lowercase hex and
   prefix it with `sha256=`.
3. Compare it with `X-Chowkidar-Signature` in constant time.
4. Reject the request if the timestamp is more than 5 minutes from your clock,
   to block replays.

```python
import hashlib, hmac, time

def verify(secret: bytes, headers, body: bytes) -> bool:
    ts = headers["X-Chowkidar-Timestamp"]
    expected = "sha256=" + hmac.new(secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    fresh = abs(time.time() - int(ts)) <= 300
    return fresh and hmac.compare_digest(expected, headers.get("X-Chowkidar-Signature", ""))
```

The reference implementation is `verify_signature()` in
`apps/api/app/services/webhooks.py`, and it is covered by tests.

### Delivery policy and guard

- Delivery runs in an `asyncio` background task, off the request path. In the
  verification below, the approval request returned in 20 ms while delivery
  retried in the background.
- Timeout: `WEBHOOK_TIMEOUT_SECONDS` per attempt. Redirects are never followed.
- Retries: up to `WEBHOOK_MAX_ATTEMPTS` attempts on network errors, timeouts,
  `429` and `5xx`, with backoff of 0.5 s, 1 s, 2 s and so on. Other `4xx`
  responses are not retried.
- The SSRF guard runs before every delivery. Outside `APP_ENV=development`,
  only `https` is accepted. Hosts that are, or resolve to, private, loopback,
  link-local (including `169.254.169.254`), multicast or reserved addresses
  are refused, and so are URLs with embedded credentials. In development,
  `http` and loopback are allowed so you can run a local receiver. Private and
  link-local addresses are refused in every environment.
- Audit: each target and event gets one audit event: `webhook.delivered`,
  `webhook.failed` or `webhook.refused`, with actor `webhooks@chowkidar.local`.
  It records the event, delivery id, attempts, status code, error type and
  whether the request was signed. The secret is never logged or audited. URLs
  are reduced to scheme, host and an 8-character fingerprint
  (`https://hooks.slack.com/…#1a2b3c4d`), because Slack and Teams put their
  credential in the URL path. httpx request log lines that contain a webhook
  URL are dropped.

### Limits

- Delivery is best-effort. Queued deliveries live in process memory, and the
  API waits up to 5 s for them on shutdown. There is no durable outbox, so a
  crash or a Render Free spin-down can drop a delivery.
- The SSRF check resolves DNS before the request, and httpx resolves again when
  it connects. A DNS-rebinding attacker with control of a configured hostname
  could race the two lookups. Targets are operator-configured, not user-supplied,
  which limits this risk.
- Delivery has not been tested against a real Slack or Teams workspace. The
  `text` field follows their documented incoming-webhook shape.

---

## n8n automation

### How it works

```
Every 6 hours ─┐
               ├─▶ GET  /api/v1/internal/sources?live_only=true  (one item per source)
Run now ───────┘        │
                        ▼
                   POST /api/v1/internal/sources/{slug}/sync      (per source; errors continue)
                        │
                        ▼
                   POST /api/v1/internal/pipeline/run             (once)
                        │
                        ▼
                   IF $N8N_NOTIFY_WEBHOOK_URL ─▶ POST {"text": "<run summary>"}
```

- Workflow file: `infra/n8n/workflows/stream-sync.json` (id `ChowkidarSync001`).
- Sources are addressed by **slug** (`stream_key`, for example `bd_bank`,
  `us_federal_register`), so the workflow keeps working after a reseed changes
  the UUIDs.
- Authentication is the `X-Internal-Key` header, read from the container
  variable `CHOWKIDAR_INTERNAL_KEY`. The key never appears in the workflow JSON.
  This requires `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`, which is set in Compose.
- The internal routes return `404` until `INTERNAL_API_KEY` is set. They compare
  the key in constant time, are rate-limited, and use the same `sync_source` and
  `run_pipeline` services as the UI. Audit events carry actor `automation`.
- Image pinned to `n8nio/n8n:3.5.6`, the `stable` tag on 2026-12-10.

### Run it locally

```bash
# 1. API with a key (any free port; the key must match the one given to n8n)
export INTERNAL_API_KEY=$(openssl rand -hex 32)   # or put it in the repo-root .env
make api                                          # http://localhost:8000

# 2. Import the workflow with the n8n CLI inside the container
make n8n-import

# 3. Execute it once (host networking, so it reaches the API on the host)
make n8n-execute                                  # N8N_HOST_API_URL=http://127.0.0.1:8000

# 4. Optional: run n8n continuously so the 6-hour schedule fires
make n8n-publish && make n8n-up                   # editor on http://127.0.0.1:5678
make n8n-down
```

`make n8n-up` uses Compose with `host.docker.internal` (mapped to
`host-gateway`). For that, the API must listen on an address the Docker bridge
can reach (`--host 0.0.0.0` or the bridge IP), and the host firewall must allow
bridge-to-host traffic. On the verification machine a firewall blocked the
Compose bridge, so the one-off execute uses `--network host`. Set
`N8N_CHOWKIDAR_API_URL` to point the long-running service at another URL.

### Verification log (2026-12-10, local)

Environment: API from this branch on `172.17.0.1:8010` (Docker bridge IP),
dedicated database `chowkidar_automation` (migrated and seeded),
`APP_ENV=development`, `DATA_MODE=hybrid`, `LLM_MODE=mock`, a fresh random
`INTERNAL_API_KEY`, and `WEBHOOK_URLS=http://127.0.0.1:8099/hook` pointing at a
local receiver that checks signatures with the algorithm above. No hosted
service was touched.

**Import:**

```
$ docker compose -f infra/docker-compose.yml --env-file .env run --rm --no-deps n8n \
    import:workflow --input=/workflows/stream-sync.json
Importing 1 workflows...
Successfully imported 1 workflow.
```

**Execute** (`n8n execute --id=ChowkidarSync001 --rawOutput`, `--network host`):
status `success`, mode `cli`, started `13:24:17Z`, stopped `13:24:47Z`.

| Node | Output |
|---|---|
| List live sources | 5 items: `bd_bank`, `us_uflpa`, `eu_eurlex`, `gdelt`, `us_federal_register` |
| Sync source | `bd_bank` live, 10 new · `us_uflpa` live, 3 new · `eu_eurlex` live, 5 new · `gdelt` `fixture_fallback`, 0 new (GDELT rate limit) · `us_federal_register` live, 7 new |
| Run pipeline | `run-d6fcdf25e88c`: "Created 9 cited risk(s) and 18 draft action(s). Triage set aside 11 of 20 new signal(s) as not applicable to the company profile." |
| Notify configured? | false branch (no `N8N_NOTIFY_WEBHOOK_URL`) |

**Database after the run:**

```
agent_runs: run-d6fcdf25e88c | completed | actor automation@chowkidar.local | risks 9
signals ingested at/after 13:24: bd_bank=10, eu_eurlex=5, us_federal_register=7, us_uflpa=3   (25 live)
audit_events (actor automation@chowkidar.local):
  15-19 source.sync  (4 x mode=live, 1 x fixture_fallback for gdelt)
  20    pipeline.triage
  21-29 risk.created (8 high, 1 medium)
  30    pipeline.run
GET /api/v1/audit/verify -> {"valid": true, "events": 41}
```

**Webhooks from the same run.** 8 `risk.created` (one per high risk; the
medium risk was correctly not sent) and 1 `pipeline.completed`. All were
received with `signature_valid: true` and audited as `webhook.delivered`:

```
200 True risk.created       [Chowkidar] HIGH risk (score 75): Export-proceeds reporting may not meet the prescribed timeline. Review: http://localhost:3000/risks/2a0fe5…
200 True pipeline.completed [Chowkidar] Pipeline run run-d6fcdf25e88c completed: 9 new risk(s) and 18 draft action(s) from 20 signal(s). http://localhost:3000/risks
200 True approval.decided   [Chowkidar] Approval approved by Ayesha Rahman (admin): Supplier code and risk mapping are not yet aligned with CSDDD due diligence. http://…
```

**Retry and background delivery.** With the receiver set to return one `503`,
a rejection through `POST /api/v1/approvals/{id}/decision` returned
`200` in 0.020 s. The audit chain then recorded
`43 webhook.delivered approval.decided attempts=2 status=200`.

**Admin test endpoint.** `POST /api/v1/webhooks/test` returned
`outcome: failed, status_code: 503, attempts: 1` while the simulated outage was
active, then `outcome: delivered, status_code: 200` on the next call. Both were
audited (`webhook.failed`, `webhook.delivered`).

**Log hygiene.** The API log contains 0 occurrences of the webhook URL path,
the webhook secret or the internal key. Webhook log lines show only
`http://127.0.0.1:8099/…#f952d48a`.

**Second run** (`make n8n-execute`): every live source deduplicated to 0 new
signals, and the pipeline processed the 5 signals left over from the first run's
bounded batch (`PIPELINE_MAX_SIGNALS=20`): 1 risk, 2 actions.

**Activation.** `n8n publish:workflow --id=ChowkidarSync001` succeeded.
`list:workflow --active=true` lists the workflow. `n8n start` reported
"Processed … 1 published workflows" and `/healthz` returned `ok`. The 6-hour
schedule was **not** left running long enough to fire, so a scheduled
(non-manual) n8n execution has not been observed.

### Tests

- `apps/api/tests/test_webhooks.py`: signing and verification, retries and
  backoff, no retry on `4xx`, SSRF refusals (private, link-local, loopback,
  http outside development, DNS resolving to private), redaction, audit payload
  without secret, disabled mode, emit-after-commit and drop-on-rollback, the
  background task, the three event triggers and the admin endpoints.
- `apps/api/tests/test_internal_api.py`: `404` when the key is unset or a
  placeholder, `401` for a missing or wrong key, constant-time comparison,
  sync by slug with the automation actor, unknown slug, pipeline run, rate
  limiting and OpenAPI exposure.
