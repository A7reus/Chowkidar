from __future__ import annotations

from fastapi import APIRouter

from app.connectors import live_connector_keys
from app.core.config import get_settings
from app.graph.neo4j_client import backend_status
from app.services.scheduler import scheduler_next_run_at, scheduler_running

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("")
async def meta() -> dict:
    settings = get_settings()
    live_capable = settings.live_connectors_enabled
    # These three pages are read by the web scraper, which returns labelled
    # sample bulletins when a page cannot be read; the Sources page shows the
    # mode of the latest sync.
    scraper_mode = settings.data_mode if live_capable else "fixture"
    streams = [
        {
            "key": "bd_bank",
            "name": "Bangladesh Bank",
            "role": "primary",
            "jurisdiction": "BD",
            "connector": "web_scraper",
            "mode": scraper_mode,
        },
        {
            "key": "eu_eurlex",
            "name": "EUR-Lex",
            "role": "primary",
            "jurisdiction": "EU",
            "connector": "web_scraper",
            "mode": scraper_mode,
        },
        {
            "key": "us_uflpa",
            "name": "DHS UFLPA Entity List",
            "role": "supporting",
            "jurisdiction": "US",
            "connector": "web_scraper",
            "mode": scraper_mode,
        },
        {
            "key": "gdelt",
            "name": "GDELT news",
            "role": "signals",
            "jurisdiction": "GLOBAL",
            "connector": "gdelt",
            "mode": settings.data_mode if live_capable else "fixture",
        },
        {
            "key": "us_federal_register",
            "name": "US Federal Register",
            "role": "supporting",
            "jurisdiction": "US",
            "connector": "federal_register",
            "mode": settings.data_mode if live_capable else "fixture",
        },
        {
            "key": "trade_feeds",
            "name": "Trade & labour RSS/Atom feeds",
            "role": "signals",
            "jurisdiction": "GLOBAL",
            "connector": "rss",
            "mode": settings.data_mode if live_capable else "fixture",
        },
    ]
    return {
        "app": settings.app_name,
        "tagline": "See the risk. Approve the fix.",
        "version": "0.1.0",
        "demo": settings.demo_enabled,
        "company": {
            "name": "Padma Apparel Ltd.",
            "country": "Bangladesh",
            "sector": "Ready-made garments",
            "location": "Gazipur, Bangladesh",
            "note": "Fictional pilot company used to evaluate Chowkidar.",
        },
        "buyers": [
            {"name": "Nordwear EU", "country": "Germany", "market": "EU"},
            {"name": "Liberty Threads", "country": "United States", "market": "US"},
        ],
        "streams": streams,
        "capabilities": [
            "Live GDELT, Federal Register, RSS/Atom and web-scraped regulatory pages with labelled fixture fallback",
            "Supplier-registry import (CSV/XLSX) and document upload (PDF/TXT/MD/HTML)",
            "Evidence-first risk extraction and scoring",
            "Conditional LangGraph evidence-repair loop",
            "Automated remediation drafting",
            "Human-in-the-loop approval",
            "Append-only audit trail with hash chain",
        ],
        "disclaimer": (
            "Compliance risk intelligence, not legal advice. Every finding is a reviewable "
            "signal, not a determination of legal liability."
        ),
        "llm_mode": settings.llm_mode,
        "llm_live_ready": settings.llm_live_ready,
        "llm_local_enabled": settings.local_runtime_enabled,
        "llm_local_runtimes": settings.local_runtimes,
        "llm_prefer_local": settings.llm_prefer_local,
        "llm_local_only": settings.llm_local_only,
        # Models this build is wired for; a model only counts as "run" once
        # scripts/smoke_local_models.py has produced a benchmark log for it.
        "llm_local_models": settings.ollama_model_suite_list,
        "llm_local_routing": settings.ollama_role_models,
        "embedding_mode": settings.embedding_mode,
        "auth_mode": settings.auth_mode,
        "data_mode": settings.data_mode,
        "live_connectors": live_connector_keys(),
        "live_connectors_enabled": live_capable,
        "scheduler_enabled": settings.enable_scheduler,
        "scheduler_running": scheduler_running(),
        "scheduler_next_run_at": scheduler_next_run_at(),
        "storage_backend": settings.storage_backend,
        # Configured graph backend, the backend that served the most recent
        # graph read in this process, and the last Neo4j projection sync.
        **backend_status(),
        "roles": ["admin", "analyst", "approver", "viewer"],
    }
