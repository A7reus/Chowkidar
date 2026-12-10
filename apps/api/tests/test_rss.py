from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import respx
from app.connectors import get_connector, live_connector_keys
from app.connectors.base import ConnectorError, ReportingSourceConnector
from app.connectors.rss import (
    FIXTURE_DIR,
    FeedParseError,
    FeedSpec,
    RSSConnector,
    entries_to_signals,
    feed_specs,
    parse_feed,
    parse_feed_date,
)
from app.core.config import get_settings

RSS_DOC = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>Trade feed</title>
    <item>
      <title>CBP issues Withhold Release Order on garments made with forced labor</title>
      <link>https://example.gov/news/wro</link>
      <description>WASHINGTON&amp;nbsp;&#8212; &lt;p&gt;CBP &lt;b&gt;detained&lt;/b&gt; shipments.&lt;/p&gt;</description>
      <pubDate>Thu, 16 Jul 2026 09:17:26 -0400</pubDate>
      <dc:creator>CBP</dc:creator>
      <guid isPermaLink="true">https://example.gov/node/1</guid>
    </item>
    <item>
      <title>Same item repeated</title>
      <link>https://example.gov/news/wro</link>
      <guid>https://example.gov/node/1</guid>
    </item>
    <item>
      <title>Port of Chattogram tariff notice</title>
      <link>https://example.gov/news/tariff</link>
    </item>
    <item><description>No title, skipped</description></item>
  </channel>
</rss>"""

ATOM_DOC = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>News and communications</title>
  <entry>
    <id>tag:www.gov.uk,2005:/government/news/modern-slavery</id>
    <updated>2026-11-26T15:07:00+00:00</updated>
    <link rel="self" href="https://www.gov.uk/self"/>
    <link rel="alternate" type="text/html" href="https://www.gov.uk/government/news/modern-slavery"/>
    <title>Modern slavery decision backlog cleared</title>
    <summary type="html">The backlog of &lt;mark&gt;modern&lt;/mark&gt; slavery cases was cleared.</summary>
    <author><name>Home Office</name></author>
  </entry>
</feed>"""

RDF_DOC = b"""<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel rdf:about="https://example.org/"><title>RDF feed</title></channel>
  <item rdf:about="https://example.org/a">
    <title>Sanctions update</title><link>https://example.org/a</link>
    <dc:date>2026-10-01T10:00:00Z</dc:date>
  </item>
</rdf:RDF>"""

XXE_DOC = b"""<?xml version="1.0"?>
<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<rss version="2.0"><channel><title>&xxe;</title></channel></rss>"""

BILLION_LAUGHS = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [
 <!ENTITY lol "lol">
 <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
 <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
]>
<rss version="2.0"><channel><title>&lol3;</title></channel></rss>"""


def _source(feeds: list, **config) -> SimpleNamespace:
    return SimpleNamespace(
        jurisdiction="GLOBAL", connector_config={"feeds": feeds, **config}, url="https://x"
    )


def test_rss_is_registered_as_a_live_reporting_connector() -> None:
    assert "rss" in live_connector_keys()
    connector = get_connector("rss")
    assert isinstance(connector, RSSConnector)
    assert isinstance(connector, ReportingSourceConnector)


def test_parse_rss2_strips_html_and_double_encoded_entities() -> None:
    feed = parse_feed(RSS_DOC)
    assert feed.kind == "rss"
    assert feed.title == "Trade feed"
    first = feed.entries[0]
    assert first.summary == "WASHINGTON — CBP detained shipments."
    assert first.entry_id == "https://example.gov/node/1"
    assert first.author == "CBP"
    assert first.published_at == datetime(2026, 7, 16, 13, 17, 26, tzinfo=UTC)


def test_parse_atom_prefers_alternate_link_and_reads_author() -> None:
    feed = parse_feed(ATOM_DOC)
    assert feed.kind == "atom"
    entry = feed.entries[0]
    assert entry.link == "https://www.gov.uk/government/news/modern-slavery"
    assert entry.summary == "The backlog of modern slavery cases was cleared."
    assert entry.author == "Home Office"
    assert entry.published_at == datetime(2026, 11, 26, 15, 7, tzinfo=UTC)


def test_parse_rss1_rdf() -> None:
    feed = parse_feed(RDF_DOC)
    assert feed.kind == "rdf"
    assert feed.entries[0].title == "Sanctions update"
    assert feed.entries[0].entry_id == "https://example.org/a"


@pytest.mark.parametrize("payload", [XXE_DOC, BILLION_LAUGHS])
def test_hostile_xml_is_refused(payload: bytes) -> None:
    with pytest.raises(FeedParseError, match="safety guard"):
        parse_feed(payload)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"<html><body>not a feed</body></html>", "Not an RSS or Atom"),
        (b"<rss><channel>", "not well-formed"),
        (b"<rss version='2.0'></rss>", "no <channel>"),
    ],
)
def test_non_feeds_are_refused(payload: bytes, message: str) -> None:
    with pytest.raises(FeedParseError, match=message):
        parse_feed(payload)


def test_parse_feed_date_handles_rfc822_iso_and_garbage() -> None:
    assert parse_feed_date("Mon, 20 Apr 2026 14:05:31 GMT") == datetime(
        2026, 4, 20, 14, 5, 31, tzinfo=UTC
    )
    assert parse_feed_date("2026-10-01T10:00:00Z") == datetime(2026, 10, 1, 10, tzinfo=UTC)
    assert parse_feed_date("yesterday") is None
    assert parse_feed_date("") is None


def test_entries_to_signals_dedupes_skips_untitled_and_caps() -> None:
    spec = FeedSpec(url="https://example.gov/feed", label="CBP", jurisdiction="US")
    signals = entries_to_signals(parse_feed(RSS_DOC), spec, max_items=10, retrieved_at="t")
    assert [s.title for s in signals] == [
        "CBP issues Withhold Release Order on garments made with forced labor",
        "Port of Chattogram tariff notice",
    ]
    first = signals[0]
    assert first.external_id.startswith("rss:")
    assert first.jurisdiction == "US"
    assert first.severity == "critical"  # forced labor
    assert first.metadata["feed_url"] == spec.url
    assert first.metadata["fixture"] is False
    capped = entries_to_signals(parse_feed(RSS_DOC), spec, max_items=1, retrieved_at="t")
    assert len(capped) == 1
    # Stable identity across runs is what makes (source_id, external_id) dedupe work.
    again = entries_to_signals(parse_feed(RSS_DOC), spec, max_items=10, retrieved_at="t2")
    assert [s.external_id for s in again] == [s.external_id for s in signals]


def test_feed_specs_from_config_and_settings_override(monkeypatch: pytest.MonkeyPatch) -> None:
    source = _source(
        [{"url": "https://a.example/feed", "label": "A", "jurisdiction": "UK"}, "https://b.example/rss"]
    )
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "")
    specs = feed_specs(source)
    assert [(s.url, s.jurisdiction) for s in specs] == [
        ("https://a.example/feed", "UK"),
        ("https://b.example/rss", "GLOBAL"),
    ]
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "https://c.example/atom, ")
    assert [s.url for s in feed_specs(source)] == ["https://c.example/atom"]


@pytest.mark.asyncio
async def test_fetch_reports_partial_failures_and_sends_user_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "")
    source = _source(["https://ok.example/feed", "https://down.example/feed"])
    with respx.mock(assert_all_called=True) as mock:
        ok = mock.get("https://ok.example/feed").mock(
            return_value=httpx.Response(200, content=ATOM_DOC)
        )
        mock.get("https://down.example/feed").mock(return_value=httpx.Response(503))
        signals, failures = await RSSConnector().fetch_with_report(source)
    assert len(signals) == 1
    assert failures == ["https://down.example/feed: HTTP 503"]
    assert ok.calls[0].request.headers["user-agent"] == get_settings().live_connector_user_agent


@pytest.mark.asyncio
async def test_fetch_raises_when_every_feed_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "")
    source = _source(["https://a.example/feed", "https://b.example/feed"])
    with respx.mock() as mock:
        mock.get("https://a.example/feed").mock(side_effect=httpx.ConnectTimeout("slow"))
        mock.get("https://b.example/feed").mock(return_value=httpx.Response(200, content=XXE_DOC))
        with pytest.raises(ConnectorError, match="All feeds failed"):
            await RSSConnector().fetch(source)


@pytest.mark.asyncio
async def test_fetch_enforces_byte_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "")
    monkeypatch.setattr(get_settings(), "rss_max_bytes", 10_000)
    source = _source(["https://big.example/feed"])
    body = b"<rss version='2.0'><channel>" + b" " * 20_000 + b"</channel></rss>"
    with respx.mock() as mock:
        mock.get("https://big.example/feed").mock(return_value=httpx.Response(200, content=body))
        with pytest.raises(ConnectorError, match="byte cap"):
            await RSSConnector().fetch(source)


@pytest.mark.asyncio
async def test_fetch_requires_feeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "")
    with pytest.raises(ConnectorError, match="No RSS/Atom feeds"):
        await RSSConnector().fetch(_source([]))


def test_fixture_signals_parse_bundled_snapshots(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rss_feed_urls", "")
    assert (FIXTURE_DIR / "cbp_forced_labor.rss.xml").is_file()
    source = _source(
        [
            {"url": "https://www.cbp.gov/rss/trade/forced-labor", "jurisdiction": "US",
             "fixture": "cbp_forced_labor.rss.xml"},
            {"url": "https://www.gov.uk/x.atom", "jurisdiction": "UK",
             "fixture": "../../../etc/govuk_modern_slavery.atom.xml"},
            {"url": "https://no-fixture.example/feed"},
        ],
        max_items_per_feed=3,
    )
    signals = RSSConnector().fixture_signals(source)
    assert len(signals) == 6
    assert all(s.metadata["fixture"] for s in signals)
    assert {s.jurisdiction for s in signals} == {"US", "UK"}


@pytest.mark.asyncio
async def test_sync_marks_partial_feed_failure_as_live_but_degraded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.auth import DEMO_USERS, Role
    from app.services import sources as sources_service

    async def fake_report(self, source, *, client=None):
        return [], ["https://down.example/feed: HTTP 503"]

    async def fake_insert(*_args, **_kwargs) -> int:
        return 0

    async def fake_audit(_session, **_kwargs) -> None:
        return None

    class Session:
        async def flush(self) -> None:
            return None

    monkeypatch.setattr(get_settings(), "data_mode", "hybrid")
    monkeypatch.setattr(RSSConnector, "fetch_with_report", fake_report)
    monkeypatch.setattr(sources_service, "_insert_live_signals", fake_insert)
    monkeypatch.setattr(sources_service, "record_audit", fake_audit)
    source = SimpleNamespace(
        id="00000000-0000-0000-0000-0000000000aa", name="Feeds", stream_key="trade_feeds",
        connector_key="rss", connector_config={}, jurisdiction="GLOBAL", source_type="news",
        url="https://x", cadence="hourly", status="healthy", last_sync_mode=None,
        last_signal_count=0, last_synced_at=None, last_error=None,
        created_at=datetime(2026, 1, 1, tzinfo=UTC), updated_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    result = await sources_service.sync_source(Session(), source, DEMO_USERS[Role.ADMIN])  # type: ignore[arg-type]
    assert result.mode == "live"
    assert source.status == "degraded"
    assert "1 feed(s) failed" in (source.last_error or "")
