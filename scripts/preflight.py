#!/usr/bin/env python3
"""Pre-demo preflight for the hosted Chowkidar pilot. Read-only; stdlib only.

Wakes the Render free instance, then checks every surface a live demo touches:
health and revision, both web origins, CORS, Supabase login for all four roles,
dashboard baseline, signals and triage, hybrid and Graph RAG search, evals,
audit-chain integrity, the approval queue, reports, and role enforcement.

Usage:
    python3 scripts/preflight.py                 # hosted pilot
    python3 scripts/preflight.py --expect-risks 8
    API_URL=http://localhost:8000 python3 scripts/preflight.py --dev   # local demo auth

Passwords come from CHOWKIDAR_<ROLE>_PASSWORD or, if unset, from the gitignored
docs/private/supabase-credentials.local.md. They are never printed.
Exit code is 1 if any check fails; warnings do not fail the run.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CREDENTIALS = Path(
    os.getenv("CHOWKIDAR_CREDENTIALS_FILE")
    or ROOT / "docs" / "private" / "supabase-credentials.local.md"
)
DEFAULT_API = "https://chowkidar-api.onrender.com"
DEFAULT_WEB = ["https://ch0wkidar.netlify.app", "https://chowkidar-wheat.vercel.app"]
ROLES = ("admin", "analyst", "approver", "viewer")
# Render's edge (Cloudflare) answers bursts from one IP with 429 and a
# "Just a moment..." challenge page. Pace requests to stay under it.
REQUEST_SPACING_SECONDS = float(os.getenv("PREFLIGHT_SPACING", "1.5"))
_last_request = 0.0

GREEN, YELLOW, RED, DIM, RESET = "\033[32m", "\033[33m", "\033[31m", "\033[2m", "\033[0m"
if not sys.stdout.isatty():
    GREEN = YELLOW = RED = DIM = RESET = ""

results: list[tuple[str, str, str]] = []


def throttled(status: int, payload: Any) -> bool:
    return status == 429 or (isinstance(payload, str) and "Just a moment" in payload)


def describe(status: int, payload: Any, ok_detail: str) -> str:
    if throttled(status, payload):
        return "HTTP 429 from Render's edge (rate-limited IP); wait a few minutes and re-run"
    return ok_detail if status == 200 else f"HTTP {status}"


def record(status: str, name: str, detail: str = "") -> None:
    results.append((status, name, detail))
    colour = {"PASS": GREEN, "WARN": YELLOW, "FAIL": RED}[status]
    print(f"  {colour}{status}{RESET}  {name}" + (f"  {DIM}{detail}{RESET}" if detail else ""))


def request(
    method: str,
    url: str,
    *,
    token: str | None = None,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30,
) -> tuple[int, Any, dict[str, str]]:
    global _last_request
    wait = REQUEST_SPACING_SECONDS - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            status, response_headers = response.status, dict(response.headers)
    except urllib.error.HTTPError as exc:
        raw, status, response_headers = exc.read(), exc.code, dict(exc.headers)
    try:
        payload: Any = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")[:200]
    return status, payload, {k.lower(): v for k, v in response_headers.items()}


def passwords() -> dict[str, str]:
    found = {role: os.getenv(f"CHOWKIDAR_{role.upper()}_PASSWORD", "") for role in ROLES}
    if not all(found.values()) and CREDENTIALS.exists():
        for line in CREDENTIALS.read_text().splitlines():
            match = re.match(r"\|\s*(\w+)\s*\|\s*([^|\s]+)\s*\|\s*`([^`]+)`", line)
            if match and match.group(1) in found and not found[match.group(1)]:
                found[match.group(1)] = match.group(3)
    return found


def emails() -> dict[str, str]:
    return {role: os.getenv(f"CHOWKIDAR_{role.upper()}_EMAIL", f"{role}@chowkidar.app") for role in ROLES}


def wake(api: str, budget: float) -> dict[str, Any] | None:
    started = time.monotonic()
    while time.monotonic() - started < budget:
        try:
            status, payload, _ = request("GET", f"{api}/healthz", timeout=60)
            if status == 200 and isinstance(payload, dict):
                return payload | {"_wake_seconds": round(time.monotonic() - started, 1)}
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(5)
    return None


def items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("items", "results", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default=os.getenv("API_URL", DEFAULT_API))
    parser.add_argument("--web", nargs="*", default=DEFAULT_WEB)
    parser.add_argument("--dev", action="store_true", help="use X-Demo-Role headers (local demo)")
    parser.add_argument("--expect-risks", type=int, default=None, help="expected open risks after reset")
    parser.add_argument("--wake-budget", type=float, default=150.0)
    args = parser.parse_args()
    api = args.api.rstrip("/")
    v1 = f"{api}/api/v1"

    print(f"Chowkidar preflight → {api}")
    print("Health")
    health = wake(api, args.wake_budget)
    if health is None:
        record("FAIL", "API reachable", f"no 200 from /healthz within {args.wake_budget:.0f}s")
        return summary()
    record("PASS", "API reachable", f"woke in {health['_wake_seconds']}s, revision {health.get('revision')}")
    for key, expected in (("status", "ok"), ("database", "ok")):
        record("PASS" if health.get(key) == expected else "FAIL", f"health.{key}", str(health.get(key)))
    for flag in ("llm_live_ready", "scheduler_running"):
        if flag in health:
            record("PASS" if health[flag] else "WARN", f"health.{flag}", str(health[flag]))
    try:
        head = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short=12", "origin/main"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        deployed = str(health.get("revision") or "")
        same = bool(deployed) and (head.startswith(deployed) or deployed.startswith(head))
        record("PASS" if same else "WARN", "deployed revision = origin/main", f"deployed {deployed}, origin/main {head}")
    except (subprocess.CalledProcessError, FileNotFoundError):
        record("WARN", "deployed revision = origin/main", "git unavailable")

    if not args.dev:
        print("Web")
        for origin in args.web:
            try:
                status, _, _ = request("GET", origin, timeout=30)
                record("PASS" if status == 200 else "FAIL", f"web {origin}", f"HTTP {status}")
            except (urllib.error.URLError, TimeoutError) as exc:
                record("FAIL" if origin == args.web[0] else "WARN", f"web {origin}", str(exc)[:80])
            status, _, headers = request(
                "OPTIONS",
                f"{v1}/auth/login",
                headers={"Origin": origin, "Access-Control-Request-Method": "POST",
                         "Access-Control-Request-Headers": "content-type"},
            )
            allowed = headers.get("access-control-allow-origin", "")
            record("PASS" if allowed in (origin, "*") else "FAIL", f"CORS {origin}", allowed or f"HTTP {status}")

    print("Auth")
    tokens: dict[str, str] = {}
    auth_headers: dict[str, dict[str, str]] = {}
    if args.dev:
        for role in ROLES:
            auth_headers[role] = {"X-Demo-Role": role}
            tokens[role] = ""
        record("PASS", "dev auth", "using X-Demo-Role headers")
    else:
        creds, addresses = passwords(), emails()
        for role in ROLES:
            if not creds.get(role):
                record("FAIL", f"login {role}", "no password (env or private credentials note)")
                continue
            status, payload, _ = request(
                "POST", f"{v1}/auth/login", body={"email": addresses[role], "password": creds[role]}
            )
            token = payload.get("access_token") if isinstance(payload, dict) else None
            if status != 200 or not token:
                record("FAIL", f"login {role}", f"HTTP {status}")
                continue
            status, me, _ = request("GET", f"{v1}/auth/me", token=token)
            actual = (me or {}).get("role") if isinstance(me, dict) else None
            record("PASS" if actual == role else "FAIL", f"login {role}", f"/auth/me role={actual}")
            tokens[role], auth_headers[role] = token, {}

    def get(role: str, path: str) -> tuple[int, Any]:
        status, payload, _ = request("GET", f"{v1}{path}", token=tokens.get(role) or None, headers=auth_headers.get(role))
        return status, payload

    if "analyst" not in tokens:
        record("FAIL", "workspace checks", "no analyst session")
        return summary()

    print("Workspace")
    status, dash = get("analyst", "/dashboard/summary")
    if status == 200 and isinstance(dash, dict):
        detail = (f"{dash.get('open_risks')} open · {dash.get('critical_risks')} critical · "
                  f"{dash.get('high_risks')} high · {dash.get('pending_approvals')} approvals pending")
        ok = args.expect_risks is None or dash.get("open_risks") == args.expect_risks
        record("PASS" if ok else "WARN", "dashboard", detail + ("" if ok else f" (expected {args.expect_risks})"))
    else:
        record("FAIL", "dashboard", f"HTTP {status}")

    status, risks = get("analyst", "/risks?limit=100")
    titles = [r.get("title", "") for r in items(risks)]
    duplicates = sorted({t for t in titles if titles.count(t) > 1})
    record("PASS" if status == 200 and titles else "FAIL", "risk register", f"{len(titles)} risks" if status == 200 else f"HTTP {status}")
    record("PASS" if not duplicates else "WARN", "no duplicate risk titles", "; ".join(duplicates)[:120])

    status, signals = get("analyst", "/signals?limit=100")
    rows = items(signals)
    dismissed = sum(1 for s in rows if s.get("status") == "not_applicable")
    record("PASS" if status == 200 and rows else "FAIL", "signals", f"{len(rows)} signals, {dismissed} triaged out" if status == 200 else f"HTTP {status}")

    status, search = get("analyst", "/search?q=" + urllib.parse.quote("forced labour cotton"))
    hits = items(search)
    mode = search.get("mode") if isinstance(search, dict) else None
    record("PASS" if status == 200 and hits else "FAIL", "hybrid search", f"{len(hits)} hits, mode={mode}")
    if hits:
        record("PASS" if mode in {"api", "live"} else "WARN", "semantic embeddings", f"mode={mode}")

    status, graph = get("analyst", "/search/graph?q=" + urllib.parse.quote("SinoFab ownership") + "&hops=2")
    paths = graph.get("paths", []) if isinstance(graph, dict) else []
    record(
        "PASS" if status == 200 and paths else "FAIL",
        "Graph RAG search",
        describe(status, graph, f"{len(paths)} traversal paths"),
    )

    status, evals = get("analyst", "/evals/summary")
    if status == 200 and isinstance(evals, dict):
        passed, total = evals.get("passed_cases"), evals.get("total_cases")
        record("PASS" if total and passed == total else "FAIL", "evals", f"{passed}/{total} golden cases")
    else:
        record("FAIL", "evals", describe(status, evals, ""))

    status, approvals = get("approver", "/approvals?status=pending") if "approver" in tokens else (0, None)
    pending = len(items(approvals))
    record(
        "PASS" if status == 200 and pending else ("WARN" if status == 200 else "FAIL"),
        "approval queue",
        describe(status, approvals, f"{pending} pending for the approver demo"),
    )

    status, audit = get("admin", "/audit/verify") if "admin" in tokens else (0, None)
    valid = isinstance(audit, dict) and (audit.get("valid") is True or audit.get("ok") is True)
    record(
        "PASS" if status == 200 and valid else "FAIL",
        "audit hash chain",
        describe(status, audit, f"valid, {audit.get('events')} events" if valid else json.dumps(audit)[:100]),
    )

    status, reports = get("analyst", "/reports")
    record("PASS" if status == 200 else "FAIL", "reports list", describe(status, reports, "HTTP 200"))

    if "viewer" in tokens:
        status, denied, _ = request(
            "POST", f"{v1}/pipeline/run", token=tokens.get("viewer") or None,
            headers=auth_headers.get("viewer"), body={"mode": "mock"},
        )
        detail = (
            describe(status, denied, "")
            if throttled(status, denied)
            else f"HTTP {status}"
        )
        record("PASS" if status == 403 else "FAIL", "viewer cannot run pipeline", detail)
    return summary()


def summary() -> int:
    fails = [r for r in results if r[0] == "FAIL"]
    warns = [r for r in results if r[0] == "WARN"]
    print()
    print(f"{len(results) - len(fails) - len(warns)} passed · {len(warns)} warnings · {len(fails)} failed")
    if fails:
        print(f"{RED}NOT READY{RESET}: " + ", ".join(name for _, name, _ in fails))
        return 1
    print(f"{GREEN}READY{RESET}" + (" (review warnings)" if warns else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
