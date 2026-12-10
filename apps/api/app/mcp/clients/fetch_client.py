"""MCP client for the official Fetch reference server (``mcp-server-fetch``).

Chowkidar acts as an MCP *host/client* here: it spawns the third-party server
as a subprocess (``python -m mcp_server_fetch``), talks to it over stdio with
the MCP Python SDK, and calls exactly one tool, ``fetch``. The result is page
text converted to markdown by the server.

Permission boundary:

* Opt-in only (``MCP_FETCH_ENABLED``, default false).
* Only ``http``/``https`` URLs whose host resolves exclusively to public
  addresses. Private, loopback, link-local, multicast and reserved ranges are
  refused before the server is spawned. The Fetch server's own private-address
  guard stays on as a second layer (we never pass ``--allow-private-ips``), and
  it re-checks at connect time, which covers DNS rebinding.
* robots.txt is honoured (we never pass ``--ignore-robots-txt``).
* Hard wall-clock timeout around the whole session, and a character cap.
* Fetched text is untrusted: PII is redacted and prompt-injection markers are
  flagged before anything is stored.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.core.config import Settings, get_settings
from app.core.security import has_prompt_injection, redact_pii

SERVER_PACKAGE = "mcp-server-fetch"
SERVER_MODULE = "mcp_server_fetch"
TOOL_NAME = "fetch"
TRANSPORT = "stdio"
VIA = "mcp:fetch"

# Bounds the Fetch server accepts for --timeout-ms.
_SERVER_MIN_TIMEOUT_MS = 100
_SERVER_MAX_TIMEOUT_MS = 600_000
_TRUNCATION_MARKER = "<error>Content truncated."


class FetchMCPError(Exception):
    """Base error for the Fetch MCP client."""


class FetchMCPDisabledError(FetchMCPError):
    """MCP_FETCH_ENABLED is false."""


class FetchMCPRefusedError(FetchMCPError):
    """The URL failed the scheme/host allowlist (SSRF guard)."""


class FetchMCPTimeoutError(FetchMCPError):
    """The MCP session did not finish within MCP_FETCH_TIMEOUT_SECONDS."""


class FetchMCPFailedError(FetchMCPError):
    """The server could not be reached or the tool reported an error."""


@dataclass(frozen=True)
class FetchResult:
    url: str
    text: str
    chars: int
    truncated: bool
    elapsed_ms: int
    server_name: str
    server_version: str
    transport: str = TRANSPORT
    tool: str = TOOL_NAME
    via: str = VIA
    pii_redactions: dict[str, int] = field(default_factory=dict)
    prompt_injection_suspected: bool = False


class _ToolSession(Protocol):
    """The subset of ``mcp.ClientSession`` this module uses."""

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any: ...

    @property
    def server_info(self) -> Any: ...


def _is_public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def _resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


async def validate_public_url(url: str) -> str:
    """Return the URL if it is an http(s) URL on a public host; raise otherwise."""
    candidate = (url or "").strip()
    try:
        parts = urlsplit(candidate)
        port = parts.port
    except ValueError as exc:
        raise FetchMCPRefusedError(f"Malformed URL: {exc}") from exc
    if parts.scheme not in {"http", "https"}:
        raise FetchMCPRefusedError("Only http and https URLs can be fetched")
    host = parts.hostname
    if not host:
        raise FetchMCPRefusedError("URL has no host")
    if parts.username or parts.password:
        raise FetchMCPRefusedError("URLs with embedded credentials are refused")
    if host == "localhost" or host.endswith(".localhost"):
        raise FetchMCPRefusedError("Loopback hosts are refused")
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            addresses = await _resolve(host, port or (443 if parts.scheme == "https" else 80))
        except OSError as exc:
            raise FetchMCPRefusedError(f"Host {host!r} could not be resolved") from exc
    if not addresses:
        raise FetchMCPRefusedError(f"Host {host!r} could not be resolved")
    blocked = [addr for addr in addresses if not _is_public_ip(addr)]
    if blocked:
        raise FetchMCPRefusedError(
            f"Host {host!r} resolves to a non-public address; private, loopback "
            "and link-local destinations are refused"
        )
    return candidate


def server_args(settings: Settings) -> list[str]:
    timeout_ms = int(settings.mcp_fetch_timeout_seconds * 1000)
    timeout_ms = max(_SERVER_MIN_TIMEOUT_MS, min(timeout_ms, _SERVER_MAX_TIMEOUT_MS))
    return [
        "-m",
        SERVER_MODULE,
        "--timeout-ms",
        str(timeout_ms),
        "--user-agent",
        settings.live_connector_user_agent,
        # Pure-Python HTML extraction: never start Node.js/npm from the API.
        "--no-readability-js",
    ]


@asynccontextmanager
async def open_fetch_session(settings: Settings) -> AsyncIterator[_ToolSession]:
    """Spawn the Fetch server over stdio and yield an initialised MCP session."""
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(command=sys.executable, args=server_args(settings))
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        yield session


def _text_from_result(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return "\n".join(parts).strip()


async def fetch_via_mcp(url: str, *, settings: Settings | None = None) -> FetchResult:
    """Fetch ``url`` through the Fetch MCP server and return guarded markdown."""
    settings = settings or get_settings()
    if not settings.mcp_fetch_enabled:
        raise FetchMCPDisabledError("Fetch MCP integration is disabled (MCP_FETCH_ENABLED=false)")
    safe_url = await validate_public_url(url)
    max_chars = settings.mcp_fetch_max_chars

    started = time.perf_counter()
    try:
        async with asyncio.timeout(settings.mcp_fetch_timeout_seconds):
            async with open_fetch_session(settings) as session:
                result = await session.call_tool(
                    TOOL_NAME, {"url": safe_url, "max_length": max_chars}
                )
                info = session.server_info
    except TimeoutError as exc:
        raise FetchMCPTimeoutError(
            f"Fetch MCP server did not answer within {settings.mcp_fetch_timeout_seconds:g}s"
        ) from exc
    except FetchMCPError:
        raise
    except Exception as exc:
        raise FetchMCPFailedError(f"Fetch MCP session failed: {type(exc).__name__}") from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    text = _text_from_result(result)
    if getattr(result, "is_error", False):
        raise FetchMCPFailedError(f"Fetch tool reported an error: {text[:300] or 'no detail'}")
    # The server prefixes the page with "Contents of <url>:"; drop it so only
    # page text is stored.
    first, _, rest = text.partition("\n")
    if first.startswith("Contents of ") and first.endswith(":"):
        text = rest.strip()
    if not text:
        raise FetchMCPFailedError("Fetch tool returned no text content")
    # Some failures (e.g. HTML that cannot be simplified) come back as a
    # successful result whose body is only an <error> element.
    if text.startswith("<error>") and not text.startswith(_TRUNCATION_MARKER):
        raise FetchMCPFailedError(f"Fetch tool could not extract the page: {text[:300]}")

    # The server caps the page at max_length and appends a continuation hint
    # when more content exists; we do not page further, so record truncation.
    truncated = _TRUNCATION_MARKER in text or len(text) > max_chars
    text = text.split(_TRUNCATION_MARKER, 1)[0].strip()[:max_chars]
    redacted, counts = redact_pii(text)
    return FetchResult(
        url=safe_url,
        text=redacted,
        chars=len(redacted),
        truncated=truncated,
        elapsed_ms=elapsed_ms,
        server_name=str(getattr(info, "name", None) or SERVER_PACKAGE),
        server_version=str(getattr(info, "version", None) or "unknown"),
        pii_redactions=counts,
        prompt_injection_suspected=has_prompt_injection(redacted),
    )
