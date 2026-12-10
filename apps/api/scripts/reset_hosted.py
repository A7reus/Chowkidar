"""Reset the hosted pilot database to the clean demo baseline before a live demo.

What it does, in order:
1. Prints the current row counts (so the operator sees what will be replaced).
2. Runs the normal seed (TRUNCATE + reload of the Padma Apparel scenario).
3. Re-links the existing Supabase Auth accounts to the fresh local user rows by
   role, through the Supabase admin API. Passwords are NOT changed and no
   credentials file is written.
4. Optionally backfills LLM chunk contexts / re-embeds evidence
   (``--refresh-evidence``), using the configured EMBEDDING_MODE and
   RAG_CONTEXTUAL_MODE.

Safety: without ``--yes`` it is a dry run that only prints the target host and
current counts. To reset, the operator must also type that host back with
``--confirm-host``, so a wrong DATABASE_URL cannot be wiped by accident.

Usage (from apps/api, with the hosted Postgres URL and Supabase service key):
    DATABASE_URL='postgresql+psycopg://...' SUPABASE_URL=... SUPABASE_SERVICE_ROLE_KEY=... \\
      uv run python -m scripts.reset_hosted --yes --confirm-host <host> [--refresh-evidence]
"""

from __future__ import annotations

import argparse
import asyncio
import os
from urllib.parse import urlparse

import httpx
from app.core.auth import Role
from app.core.config import get_settings
from app.db.models import User
from app.db.session import AsyncSessionLocal, engine
from sqlalchemy import func, select, text

PILOT_EMAILS = {
    Role.ADMIN: "admin@chowkidar.app",
    Role.ANALYST: "analyst@chowkidar.app",
    Role.APPROVER: "approver@chowkidar.app",
    Role.VIEWER: "viewer@chowkidar.app",
}
COUNT_TABLES = ("signals", "risks", "approvals", "audit_events", "evidence_chunks", "report_runs")


async def _counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    async with AsyncSessionLocal() as session:
        for table in COUNT_TABLES:
            try:
                counts[table] = int(
                    (await session.execute(text(f'SELECT count(*) FROM "{table}"'))).scalar_one()  # noqa: S608 - fixed table names
                )
            except Exception:
                await session.rollback()
                counts[table] = -1
    return counts


async def _supabase_user_id(client: httpx.AsyncClient, base_url: str, key: str, email: str) -> str:
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    page = 1
    while True:
        response = await client.get(
            f"{base_url}/auth/v1/admin/users",
            headers=headers,
            params={"page": page, "per_page": 1000},
        )
        response.raise_for_status()
        body = response.json()
        users = body.get("users", []) if isinstance(body, dict) else []
        for user in users:
            if str(user.get("email", "")).lower() == email:
                return str(user["id"])
        if len(users) < 1000:
            raise SystemExit(f"Supabase user {email} not found; run provision_supabase_users first")
        page += 1


async def _relink_users() -> None:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise SystemExit("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required to relink users")
    base_url = settings.supabase_url.rstrip("/")
    async with httpx.AsyncClient(timeout=30) as client:
        for role, default_email in PILOT_EMAILS.items():
            email = os.getenv(f"CHOWKIDAR_{role.value.upper()}_EMAIL", default_email).lower()
            supabase_id = await _supabase_user_id(
                client, base_url, settings.supabase_service_role_key, email
            )
            async with AsyncSessionLocal() as session:
                row = (
                    (
                        await session.execute(
                            select(User).where(User.role == role.value).order_by(User.created_at)
                        )
                    )
                    .scalars()
                    .first()
                )
                if row is None:
                    raise SystemExit(f"Seed produced no {role.value} user row")
                row.email = email
                row.supabase_user_id = supabase_id
                row.is_active = True
                await session.commit()
            print(f"  linked {role.value:8s} {email:28s} -> supabase {supabase_id[:8]}…")
    async with AsyncSessionLocal() as session:
        linked = (
            await session.execute(
                select(func.count()).select_from(User).where(User.supabase_user_id.is_not(None))
            )
        ).scalar_one()
    if linked < len(PILOT_EMAILS):
        raise SystemExit(f"Only {linked} users linked; hosted login would fail")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="actually reset the database")
    parser.add_argument("--confirm-host", default="", help="the database host, typed back")
    parser.add_argument("--refresh-evidence", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    host = urlparse(settings.database_url.replace("+psycopg", "").replace("+asyncpg", "")).hostname
    print(f"Target database host: {host}")
    print(f"Before: {await _counts()}")
    if not args.yes or args.confirm_host != host:
        raise SystemExit("Dry run only. Re-run with --yes --confirm-host <host above> to reset.")

    from app.db.seed import seed

    print("Seeding the demo baseline…")
    print(f"  seeded: {await seed()}")
    print("Re-linking Supabase accounts…")
    await _relink_users()
    if args.refresh_evidence:
        try:
            from app.rag.backfill import refresh_evidence  # type: ignore[import-not-found]
        except ImportError:
            print("refresh_evidence is not available in this build; skipped")
        else:
            async with AsyncSessionLocal() as session:
                print(f"  evidence: {await refresh_evidence(session, reembed=False)}")
    print(f"After: {await _counts()}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
