from __future__ import annotations

from app.db.seed import load_fixture
from scripts.ensure_sources import build_source, missing_sources


def test_missing_sources_returns_only_absent_stream_keys() -> None:
    fixture = load_fixture()
    keys = [item["stream_key"] for item in fixture["sources"]]
    present = set(keys) - {"trade_feeds"}
    assert [item["stream_key"] for item in missing_sources(fixture, present)] == ["trade_feeds"]
    assert missing_sources(fixture, set(keys)) == []


def test_build_source_never_claims_a_sync() -> None:
    item = next(i for i in load_fixture()["sources"] if i["stream_key"] == "trade_feeds")
    source = build_source(item)
    assert source.connector_key == "rss"
    assert source.last_sync_mode is None
    assert source.last_synced_at is None
    assert source.last_signal_count == 0
    assert source.connector_config == item.get("connector_config", {})
