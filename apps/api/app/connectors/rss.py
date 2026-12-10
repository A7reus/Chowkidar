"""RSS 2.0 / RSS 1.0 / Atom feed connector.

Feeds are parsed with ``defusedxml`` so a hostile feed cannot use entity
expansion ("billion laughs") or external entities (XXE). Responses are read
with a byte cap and a timeout, and each feed is fetched with the shared
generic User-Agent. One failing feed does not hide the others: the connector
only raises when every configured feed fails.
"""

from __future__ import annotations

import html
import logging
import xml.etree.ElementTree as ET  # noqa: S405 - only used for types; parsing goes through defusedxml
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring as defused_fromstring

from app.connectors.base import (
    ConnectorError,
    ConnectorSignal,
    clean_text,
    now_utc,
    severity_for,
    stable_external_id,
)
from app.core.config import ROOT_DIR, get_settings

logger = logging.getLogger(__name__)

FIXTURE_DIR = ROOT_DIR / "data" / "fixtures" / "feeds"


class FeedParseError(ConnectorError):
    """A feed document could not be parsed safely."""


@dataclass(frozen=True)
class FeedSpec:
    url: str
    label: str = ""
    jurisdiction: str = "GLOBAL"
    fixture: str = ""


@dataclass(frozen=True)
class FeedEntry:
    entry_id: str
    title: str
    link: str
    summary: str
    published_at: datetime | None
    author: str = ""


@dataclass(frozen=True)
class ParsedFeed:
    kind: str  # rss | atom | rdf
    title: str
    entries: list[FeedEntry]


def _local(tag: Any) -> str:
    """Return an element's tag without its namespace."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def _child(element: ET.Element, name: str) -> ET.Element | None:
    for child in element:
        if _local(child.tag) == name:
            return child
    return None


def _children(element: ET.Element, name: str) -> list[ET.Element]:
    return [child for child in element if _local(child.tag) == name]


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return "".join(element.itertext()).strip()


def html_to_text(value: str, *, limit: int = 8000) -> str:
    """Strip markup and decode entities (feeds often double-encode ``&nbsp;``)."""
    if not value:
        return ""
    text = BeautifulSoup(value, "html.parser").get_text(" ")
    return clean_text(html.unescape(text), limit=limit)


def parse_feed_date(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)  # RFC 822 (RSS 2.0)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))  # RFC 3339 (Atom)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _atom_link(entry: ET.Element) -> str:
    fallback = ""
    for link in _children(entry, "link"):
        href = (link.get("href") or "").strip()
        if not href:
            continue
        rel = (link.get("rel") or "alternate").lower()
        if rel == "alternate":
            return href
        fallback = fallback or href
    return fallback


def _parse_atom(root: ET.Element) -> ParsedFeed:
    entries: list[FeedEntry] = []
    for entry in _children(root, "entry"):
        summary = _text(_child(entry, "summary")) or _text(_child(entry, "content"))
        author_el = _child(entry, "author")
        author = _text(_child(author_el, "name")) if author_el is not None else ""
        entries.append(
            FeedEntry(
                entry_id=_text(_child(entry, "id")),
                title=html_to_text(_text(_child(entry, "title")), limit=500),
                link=_atom_link(entry),
                summary=html_to_text(summary),
                published_at=parse_feed_date(
                    _text(_child(entry, "published")) or _text(_child(entry, "updated"))
                ),
                author=clean_text(author, limit=160),
            )
        )
    return ParsedFeed(kind="atom", title=html_to_text(_text(_child(root, "title"))), entries=entries)


def _parse_rss_items(items: list[ET.Element]) -> list[FeedEntry]:
    entries: list[FeedEntry] = []
    for item in items:
        summary = _text(_child(item, "encoded")) or _text(_child(item, "description"))
        date_text = _text(_child(item, "pubdate")) or _text(_child(item, "date"))
        link = _text(_child(item, "link"))
        guid = _child(item, "guid")
        entries.append(
            FeedEntry(
                entry_id=_text(guid) or (item.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about") or ""),
                title=html_to_text(_text(_child(item, "title")), limit=500),
                link=link,
                summary=html_to_text(summary),
                published_at=parse_feed_date(date_text),
                author=clean_text(_text(_child(item, "creator")) or _text(_child(item, "author")), limit=160),
            )
        )
    return entries


def parse_feed(data: bytes | str) -> ParsedFeed:
    """Parse an RSS 2.0, RSS 1.0 (RDF) or Atom 1.0 document safely."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        root = defused_fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise FeedParseError(f"Feed rejected by the XML safety guard: {type(exc).__name__}") from exc
    except ET.ParseError as exc:
        raise FeedParseError(f"Feed is not well-formed XML: {exc}") from exc

    kind = _local(root.tag)
    if kind == "feed":
        return _parse_atom(root)
    if kind == "rss":
        channel = _child(root, "channel")
        if channel is None:
            raise FeedParseError("RSS document has no <channel>")
        return ParsedFeed(
            kind="rss",
            title=html_to_text(_text(_child(channel, "title"))),
            entries=_parse_rss_items(_children(channel, "item")),
        )
    if kind == "rdf":
        channel = _child(root, "channel")
        return ParsedFeed(
            kind="rdf",
            title=html_to_text(_text(_child(channel, "title"))) if channel is not None else "",
            entries=_parse_rss_items(_children(root, "item")),
        )
    raise FeedParseError(f"Not an RSS or Atom document (root element <{kind or '?'}>)")


def entries_to_signals(
    feed: ParsedFeed,
    spec: FeedSpec,
    *,
    max_items: int,
    retrieved_at: str,
    fixture: bool = False,
) -> list[ConnectorSignal]:
    signals: list[ConnectorSignal] = []
    seen: set[str] = set()
    feed_title = feed.title or spec.label or spec.url
    for entry in feed.entries:
        if len(signals) >= max_items:
            break
        link = entry.link if entry.link.startswith(("http://", "https://")) else ""
        if not entry.title:
            continue
        identity = entry.entry_id or link or f"{entry.title}|{entry.published_at}"
        external_id = stable_external_id("rss", identity)
        if external_id in seen:
            continue
        seen.add(external_id)
        label = spec.label or feed_title
        body = entry.summary or entry.title
        raw_text = (
            f"{entry.title}. {body} "
            f"Published in the {label} feed ({feed.kind.upper()})."
        ).strip()
        signals.append(
            ConnectorSignal(
                external_id=external_id,
                title=entry.title,
                summary=(entry.summary or label)[:1000],
                raw_text=raw_text,
                url=link or spec.url,
                jurisdiction=spec.jurisdiction or "GLOBAL",
                signal_type="news",
                severity=severity_for(f"{entry.title} {entry.summary}"),
                published_at=entry.published_at or now_utc(),
                metadata={
                    "connector": "rss",
                    "feed_url": spec.url,
                    "feed_label": label,
                    "feed_title": feed_title,
                    "feed_format": feed.kind,
                    "entry_id": entry.entry_id,
                    "author": entry.author,
                    "retrieved_at": retrieved_at,
                    "quote": entry.title,
                    "fixture": fixture,
                },
            )
        )
    return signals


def feed_specs(source: Any) -> list[FeedSpec]:
    """Feed list: ``RSS_FEED_URLS`` overrides the source's ``connector_config.feeds``."""
    settings = get_settings()
    default_jurisdiction = str(getattr(source, "jurisdiction", None) or "GLOBAL")
    override = [url.strip() for url in settings.rss_feed_urls.split(",") if url.strip()]
    if override:
        return [FeedSpec(url=url, jurisdiction=default_jurisdiction) for url in override]
    config = getattr(source, "connector_config", None) or {}
    specs: list[FeedSpec] = []
    for item in config.get("feeds") or []:
        if isinstance(item, str):
            specs.append(FeedSpec(url=item, jurisdiction=default_jurisdiction))
        elif isinstance(item, dict) and item.get("url"):
            specs.append(
                FeedSpec(
                    url=str(item["url"]),
                    label=str(item.get("label") or ""),
                    jurisdiction=str(item.get("jurisdiction") or default_jurisdiction),
                    fixture=str(item.get("fixture") or ""),
                )
            )
    return specs


async def _read_capped(response: httpx.Response, max_bytes: int) -> bytes:
    declared = response.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise ConnectorError(f"Feed is larger than the {max_bytes} byte cap")
    buffer = bytearray()
    async for chunk in response.aiter_bytes():
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise ConnectorError(f"Feed is larger than the {max_bytes} byte cap")
    return bytes(buffer)


class RSSConnector:
    key = "rss"
    # Feed entries are short (title + summary) and arrive in volume; skip the
    # per-document LLM chunk context so a sync cannot exhaust model quota.
    contextual_chunks = False

    def _max_items(self, source: Any) -> int:
        settings = get_settings()
        config = getattr(source, "connector_config", None) or {}
        value = int(config.get("max_items_per_feed") or settings.rss_max_items_per_feed)
        return max(1, min(value, 50))

    async def fetch_feed(self, http: httpx.AsyncClient, spec: FeedSpec) -> ParsedFeed:
        settings = get_settings()
        if not spec.url.startswith(("http://", "https://")):
            raise ConnectorError("Feed URL must be http(s)")
        try:
            async with http.stream(
                "GET",
                spec.url,
                headers={
                    "Accept": "application/rss+xml, application/atom+xml, "
                    "application/xml;q=0.9, text/xml;q=0.8, */*;q=0.1"
                },
            ) as response:
                response.raise_for_status()
                data = await _read_capped(response, settings.rss_max_bytes)
        except httpx.HTTPStatusError as exc:
            raise ConnectorError(f"HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise ConnectorError(type(exc).__name__) from exc
        return parse_feed(data)

    async def fetch(
        self,
        source: Any,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> list[ConnectorSignal]:
        signals, _failures = await self.fetch_with_report(source, client=client)
        return signals

    async def fetch_with_report(
        self,
        source: Any,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> tuple[list[ConnectorSignal], list[str]]:
        """Fetch every feed; return signals plus per-feed failure messages.

        Raises only when every configured feed fails, so a single broken feed
        degrades the source instead of hiding the healthy ones.
        """
        settings = get_settings()
        specs = feed_specs(source)
        if not specs:
            raise ConnectorError("No RSS/Atom feeds configured for this source")
        max_items = self._max_items(source)
        owns_client = client is None
        http = client or httpx.AsyncClient(
            timeout=settings.live_connector_timeout_seconds,
            headers={"User-Agent": settings.live_connector_user_agent},
            follow_redirects=True,
        )
        signals: list[ConnectorSignal] = []
        failures: list[str] = []
        retrieved_at = now_utc().isoformat()
        try:
            for spec in specs:
                try:
                    feed = await self.fetch_feed(http, spec)
                except ConnectorError as exc:
                    failures.append(f"{spec.label or spec.url}: {exc}")
                    logger.warning("RSS feed failed: %s (%s)", spec.url, exc)
                    continue
                signals.extend(
                    entries_to_signals(feed, spec, max_items=max_items, retrieved_at=retrieved_at)
                )
        finally:
            if owns_client:
                await http.aclose()
        if failures and len(failures) == len(specs):
            raise ConnectorError("All feeds failed: " + "; ".join(failures)[:600])
        return signals, failures

    def fixture_signals(self, source: Any) -> list[ConnectorSignal]:
        """Parse the bundled feed snapshots for fixture mode (no network)."""
        specs = feed_specs(source)
        max_items = self._max_items(source)
        retrieved_at = now_utc().isoformat()
        signals: list[ConnectorSignal] = []
        for spec in specs:
            if not spec.fixture:
                continue
            path = (FIXTURE_DIR / Path(spec.fixture).name).resolve()
            if not path.is_file():
                continue
            feed = parse_feed(path.read_bytes())
            signals.extend(
                entries_to_signals(
                    feed, spec, max_items=max_items, retrieved_at=retrieved_at, fixture=True
                )
            )
        return signals
