"""Add fixture sources that a database is missing, without touching anything else.

A hosted database seeded before a new source was added to
``data/fixtures/demo.json`` (for example the RSS/Atom feeds stream) never gets
that source, and re-seeding is not an option: the seed truncates every table,
including ``users``. This script inserts only the sources whose ``stream_key``
is absent, as never-synced rows, and audits each insert. Existing sources,
signals, risks and users are not read for writing or changed.

Safety: without ``--yes`` it is a dry run that prints the target host and the
sources it would add. To write, type the host back with ``--confirm-host``.

Usage (from apps/api):
    DATABASE_URL='postgresql+psycopg://...' \\
      uv run python -m scripts.ensure_sources [--yes --confirm-host <host>]
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Any
from urllib.parse import urlparse

from app.core.audit import record_audit
from app.core.auth import Role, UserContext
from app.core.config import get_settings
from app.db.models import Source
from app.db.seed import load_fixture
from app.db.session import AsyncSessionLocal, engine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

MAINTENANCE_ACTOR = UserContext(
    id="maintenance",
    email="maintenance@chowkidar.local",
    name="maintenance script",
    role=Role.ADMIN,
    is_demo=False,
)


def missing_sources(fixture: dict[str, Any], existing_keys: set[str]) -> list[dict[str, Any]]:
    """Fixture sources whose stream_key is not in the database yet."""
    return [item for item in fixture["sources"] if item["stream_key"] not in existing_keys]


def build_source(item: dict[str, Any]) -> Source:
    """A never-synced Source row: no sync is claimed that did not run."""
    return Source(
        name=item["name"],
        stream_key=item["stream_key"],
        source_type=item["source_type"],
        jurisdiction=item["jurisdiction"],
        url=item["url"],
        cadence=item["cadence"],
        status="healthy",
        connector_key=item.get("connector_key", "fixture"),
        connector_config=item.get("connector_config", {}),
        last_sync_mode=None,
        last_signal_count=0,
        last_synced_at=None,
        last_error=None,
    )


async def ensure_sources(session: AsyncSession, *, write: bool) -> list[str]:
    existing = set((await session.execute(select(Source.stream_key))).scalars())
    to_add = missing_sources(load_fixture(), existing)
    if not write:
        return [item["stream_key"] for item in to_add]
    for item in to_add:
        source = build_source(item)
        session.add(source)
        await session.flush()
        await record_audit(
            session,
            actor=MAINTENANCE_ACTOR,
            action="source.created",
            entity_type="source",
            entity_id=str(source.id),
            payload={
                "stream_key": source.stream_key,
                "connector_key": source.connector_key,
                "reason": "added by scripts.ensure_sources",
            },
        )
    await session.commit()
    return [item["stream_key"] for item in to_add]


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="actually insert the missing sources")
    parser.add_argument("--confirm-host", default="", help="the database host, typed back")
    args = parser.parse_args()

    settings = get_settings()
    host = urlparse(settings.database_url.replace("+psycopg", "").replace("+asyncpg", "")).hostname
    write = args.yes and args.confirm_host == host
    print(f"Target database host: {host}")
    async with AsyncSessionLocal() as session:
        keys = await ensure_sources(session, write=write)
    await engine.dispose()
    if not keys:
        print("Nothing to add: every fixture source is present.")
    elif write:
        print(f"Added {len(keys)} source(s): {', '.join(keys)}")
    else:
        print(f"Would add {len(keys)} source(s): {', '.join(keys)}")
        print("Dry run only. Re-run with --yes --confirm-host <host above> to write.")


if __name__ == "__main__":
    asyncio.run(main())
