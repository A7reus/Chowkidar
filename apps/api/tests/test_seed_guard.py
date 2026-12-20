"""The seed CLI refuses non-local databases unless told the project is new."""

from __future__ import annotations

from types import SimpleNamespace

import pytest


def test_seed_cli_refuses_a_remote_database(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import seed as seed_module

    async def must_not_seed() -> dict[str, int]:
        raise AssertionError("the seed must not run against a remote host")

    monkeypatch.setattr(
        seed_module,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgresql+psycopg://u:p@db.example.supabase.co:5432/postgres"
        ),
    )
    monkeypatch.setattr(seed_module, "seed", must_not_seed)
    with pytest.raises(SystemExit, match="Refusing to seed non-local database host"):
        seed_module.main([])


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "postgres"])
def test_seed_cli_treats_local_hosts_as_local(host: str) -> None:
    from app.db.seed import LOCAL_DATABASE_HOSTS, database_host

    assert database_host(f"postgresql+psycopg://u:p@{host}:5432/chowkidar") in LOCAL_DATABASE_HOSTS
