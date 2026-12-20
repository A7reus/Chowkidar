from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _project_root() -> Path:
    """Find the repository root locally and the app root inside a container."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "data" / "fixtures" / "demo.json").exists():
            return parent
    for parent in here.parents:
        if (parent / "pnpm-workspace.yaml").exists():
            return parent
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return here.parent


ROOT_DIR = _project_root()

# Values shipped in examples; treated as "unset" so a copied example never
# opens the internal automation routes.
INTERNAL_KEY_PLACEHOLDERS = frozenset(
    {"change-me-internal", "replace-with-a-random-internal-key", "change-me"}
)


def _ollama_name(model: str) -> str:
    """Normalise a local model id to LiteLLM's ``ollama/<tag>`` form."""
    model = model.strip()
    if not model or model.startswith("ollama/") or model.startswith("ollama_chat/"):
        return model
    return f"ollama/{model}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "development"
    app_name: str = "Chowkidar"
    api_url: str = "http://localhost:8000"
    web_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://chowkidar:chowkidar@localhost:5432/chowkidar"
    test_database_url: str = (
        "postgresql+psycopg://chowkidar:chowkidar@localhost:5432/chowkidar_test"
    )

    auth_mode: str = "dev"
    dev_jwt_secret: str = "change-me"
    demo_mode: bool = True
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    supabase_jwt_audience: str = "authenticated"
    supabase_storage_bucket: str = "chowkidar-documents"
    supabase_auth_timeout_seconds: int = 15
    rate_limit_enabled: bool = True
    auth_rate_limit_per_minute: int = 10
    mutation_rate_limit_per_minute: int = 30
    storage_backend: str = "local"  # local | database | supabase
    report_storage_bucket: str = "chowkidar-reports"

    llm_mode: str = "mock"  # mock | live | hybrid
    data_mode: str = "fixture"  # fixture | live | hybrid
    embedding_mode: str = "mock"  # mock | live | api
    embedding_api_model: str = "gemini/gemini-embedding-001"
    embedding_api_batch_size: int = 32
    # Contextual retrieval: "template" prepends document/jurisdiction/section;
    # "llm" also asks a model for a short situating context per chunk
    # (Anthropic-style), falling back to the template when no model answers.
    rag_contextual_mode: str = "template"  # template | llm
    rag_context_timeout_seconds: int = 60
    rag_semantic_chunking: bool = True
    rag_semantic_breakpoint_percentile: int = 80
    embedding_dim: int = 1024
    embedding_model: str = "BAAI/bge-m3"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    gemini_flash_model: str = "gemini/gemini-3.5-flash"
    gemini_pro_model: str = "gemini/gemini-3.5-flash"
    groq_model: str = "groq/openai/gpt-oss-120b"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "ollama/qwen2.5:7b"
    # Optional per-role local models. Empty means "use OLLAMA_MODEL" so a
    # single-model setup keeps working unchanged.
    ollama_extraction_model: str = ""
    ollama_reasoning_model: str = ""
    ollama_triage_model: str = ""
    # The local models this build is wired and smoke-tested against
    # (comma-separated). Used by /api/v1/meta and scripts/smoke_local_models.py.
    ollama_model_suite: str = (
        "ollama/qwen2.5:3b,ollama/llama3.2:3b,ollama/deepseek-r1:1.5b,ollama/gemma2:2b"
    )
    ollama_enabled: bool = False
    # Second local runtime: llama.cpp's OpenAI-compatible ``llama-server``.
    # Model ids use the ``llamacpp/<alias>`` form; the alias is the name the
    # server was started with (``--alias``).
    llamacpp_enabled: bool = False
    llamacpp_base_url: str = "http://127.0.0.1:8080/v1"
    llamacpp_model: str = "llamacpp/qwen2.5-3b-instruct"
    llm_prefer_local: bool = False
    llm_local_only: bool = False
    llm_timeout_seconds: int = 25
    llm_provider_cooldown_seconds: int = 90

    # Graph backend for Graph RAG traversal and the /graph view. "postgres"
    # (default) walks the relational graph in memory; "neo4j" runs Cypher
    # variable-length path queries over the projection written by
    # `make graph-sync`, and falls back to Postgres when Neo4j is unreachable.
    graph_backend: str = "postgres"  # postgres | neo4j
    neo4j_uri: str = ""
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"
    neo4j_connect_timeout_seconds: float = Field(default=3.0, gt=0, le=60)
    # After a connection failure, skip Neo4j for this long instead of paying
    # the connect timeout on every request.
    neo4j_retry_cooldown_seconds: float = Field(default=30.0, ge=0, le=3600)
    # Refresh the Neo4j projection in the background after each pipeline run
    # (only when GRAPH_BACKEND=neo4j and NEO4J_URI is set).
    graph_sync_after_pipeline: bool = True

    # Machine-to-machine key for /api/v1/internal/* (n8n and other automation).
    # Empty, or one of the documented placeholders, disables those routes (404).
    internal_api_key: str = ""
    enable_scheduler: bool = False
    scheduler_interval_minutes: int = 60
    scheduler_run_on_start: bool = False
    n8n_api_url: str = "http://localhost:5678"

    # Outbound webhooks. Off unless WEBHOOK_URLS is set (comma-separated).
    # WEBHOOK_SECRET signs every delivery with HMAC-SHA256 (see docs/AUTOMATION.md).
    webhook_urls: str = ""
    webhook_secret: str = ""
    webhook_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    webhook_max_attempts: int = Field(default=3, ge=1, le=5)

    live_connector_timeout_seconds: int = 25
    live_connector_max_records: int = 10
    live_connector_user_agent: str = (
        "Chowkidar/0.1 (compliance-risk pilot; +https://github.com/A7reus/Chowkidar)"
    )

    # RSS / Atom connector. RSS_FEED_URLS (comma-separated) replaces the feed
    # list stored on the seeded source; leave empty to use the seeded feeds.
    rss_feed_urls: str = ""
    rss_max_items_per_feed: int = Field(default=5, ge=1, le=50)
    rss_max_bytes: int = Field(default=2 * 1024 * 1024, ge=10_000, le=20 * 1024 * 1024)

    # Bulk import: supplier registry (CSV/XLSX) and document upload
    # (PDF/TXT/Markdown/HTML). Files are parsed in memory (Starlette may spool a
    # large part to a temporary file for the request); only extracted text and
    # provenance are stored.
    supplier_import_max_bytes: int = Field(default=1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    supplier_import_max_rows: int = Field(default=1000, ge=1, le=10_000)
    document_upload_max_bytes: int = Field(
        default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024
    )
    document_upload_max_pages: int = Field(default=200, ge=1, le=2000)
    document_upload_max_chars: int = Field(default=100_000, ge=1000, le=2_000_000)

    # Third-party MCP server Chowkidar consumes as a client: the official
    # Fetch reference server (`mcp-server-fetch`), spawned over stdio. Off by
    # default because it makes outbound HTTP requests.
    mcp_fetch_enabled: bool = False
    mcp_fetch_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    mcp_fetch_max_chars: int = Field(default=20_000, ge=500, le=200_000)

    sentry_dsn: str = ""
    posthog_key: str = ""
    posthog_host: str = "https://us.i.posthog.com"
    phoenix_enabled: bool = False
    phoenix_collector_endpoint: str = "http://localhost:6006"

    local_storage_dir: str = "./storage"
    report_storage_dir: str = "./storage/reports"
    upload_storage_dir: str = "./storage/uploads"

    warehouse_path: str = ":memory:"  # or a file such as ./data/warehouse/chowkidar.duckdb
    warehouse_export_dir: str = "./data/warehouse/exports"
    warehouse_sync_ttl_seconds: int = Field(default=300, ge=0)
    warehouse_max_rows: int = Field(default=1000, ge=1, le=50_000)
    warehouse_query_timeout_seconds: float = Field(default=5.0, gt=0, le=60)

    pipeline_max_signals: int = Field(default=20, ge=1, le=100)
    pipeline_live_max_signals: int = Field(default=6, ge=1, le=30)
    pipeline_max_repair_attempts: int = Field(default=1, ge=0, le=3)
    # Live progress stream (SSE). The heartbeat keeps proxies from closing an
    # idle stream; the node delay is local demo pacing only and must stay 0 on
    # hosted deployments.
    pipeline_stream_heartbeat_seconds: float = Field(default=15.0, gt=0, le=60)
    pipeline_node_delay_ms: int = Field(default=0, ge=0, le=5000)

    # Public, unauthenticated status for the /docs page: aggregates only.
    public_status_cache_seconds: int = Field(default=30, ge=0, le=600)
    public_rate_limit_per_minute: int = Field(default=60, ge=1, le=1000)

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: object) -> object:
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return "postgresql+psycopg://" + value.removeprefix("postgres://")
            if value.startswith("postgresql://"):
                return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        return value

    @model_validator(mode="after")
    def _validate_runtime_modes(self) -> Settings:
        if self.auth_mode not in {"dev", "supabase"}:
            raise ValueError("AUTH_MODE must be 'dev' or 'supabase'")
        if self.llm_mode not in {"mock", "live", "hybrid"}:
            raise ValueError("LLM_MODE must be 'mock', 'live', or 'hybrid'")
        if self.llm_local_only and not self.local_runtime_enabled:
            raise ValueError(
                "OLLAMA_ENABLED or LLAMACPP_ENABLED must be true when LLM_LOCAL_ONLY=true"
            )
        if self.data_mode not in {"fixture", "live", "hybrid"}:
            raise ValueError("DATA_MODE must be 'fixture', 'live', or 'hybrid'")
        if self.embedding_mode not in {"mock", "live", "api"}:
            raise ValueError("EMBEDDING_MODE must be 'mock', 'live', or 'api'")
        if self.graph_backend not in {"postgres", "neo4j"}:
            raise ValueError("GRAPH_BACKEND must be 'postgres' or 'neo4j'")
        if self.rag_contextual_mode not in {"template", "llm"}:
            raise ValueError("RAG_CONTEXTUAL_MODE must be 'template' or 'llm'")
        if self.storage_backend not in {"local", "database", "supabase"}:
            raise ValueError("STORAGE_BACKEND must be local, database, or supabase")
        if self.is_production and self.auth_mode != "supabase":
            # The dev adapter trusts self-signed tokens and, with DEMO_MODE, an
            # X-Demo-Role header; a production deploy must never fall back to it.
            raise ValueError("AUTH_MODE=supabase is required when APP_ENV=production")
        if self.auth_mode == "supabase" and (not self.supabase_url or not self.supabase_anon_key):
            raise ValueError(
                "SUPABASE_URL and SUPABASE_ANON_KEY are required when AUTH_MODE=supabase"
            )
        if self.storage_backend == "supabase" and (
            not self.supabase_url or not self.supabase_service_role_key
        ):
            raise ValueError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required "
                "when STORAGE_BACKEND=supabase"
            )
        # Hosted production has no persistent disk. If the operator did not
        # choose a backend explicitly, use Postgres so reports survive restarts.
        if self.is_production and "storage_backend" not in self.model_fields_set:
            self.storage_backend = "database"
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def webhook_url_list(self) -> list[str]:
        return [url.strip() for url in self.webhook_urls.split(",") if url.strip()]

    @property
    def webhooks_enabled(self) -> bool:
        return bool(self.webhook_url_list)

    @property
    def internal_api_enabled(self) -> bool:
        """The internal automation routes exist only with a real, non-placeholder key."""
        key = self.internal_api_key.strip()
        return bool(key) and key not in INTERNAL_KEY_PLACEHOLDERS

    @property
    def is_local_dev(self) -> bool:
        return self.app_env.lower() in {"development", "dev", "local", "test"}

    @property
    def ollama_model_suite_list(self) -> list[str]:
        return [_ollama_name(m) for m in self.ollama_model_suite.split(",") if m.strip()]

    @property
    def ollama_role_models(self) -> dict[str, str]:
        """Local model per agent role; unset roles fall back to OLLAMA_MODEL."""
        default = _ollama_name(self.ollama_model)
        return {
            "extraction": _ollama_name(self.ollama_extraction_model) or default,
            "reasoning": _ollama_name(self.ollama_reasoning_model) or default,
            "triage": _ollama_name(self.ollama_triage_model) or default,
        }

    @property
    def llamacpp_model_name(self) -> str:
        """Normalise the llama.cpp model id to the ``llamacpp/<alias>`` form."""
        model = self.llamacpp_model.strip()
        return model if model.startswith("llamacpp/") else f"llamacpp/{model}"

    @property
    def local_runtime_enabled(self) -> bool:
        return self.ollama_enabled or self.llamacpp_enabled

    @property
    def local_runtimes(self) -> list[str]:
        return [
            name
            for name, enabled in (("ollama", self.ollama_enabled), ("llama.cpp", self.llamacpp_enabled))
            if enabled
        ]

    @property
    def demo_enabled(self) -> bool:
        """Demo access only exists in the dev auth adapter with demo mode on."""
        return self.auth_mode == "dev" and self.demo_mode

    @property
    def supabase_auth_enabled(self) -> bool:
        return self.auth_mode == "supabase"

    @property
    def llm_live_ready(self) -> bool:
        """True when a live/hybrid path has at least one configured provider."""
        if self.llm_mode == "mock":
            return False
        if self.llm_local_only:
            return self.local_runtime_enabled
        return bool(self.gemini_api_key or self.groq_api_key or self.local_runtime_enabled)

    @property
    def embedding_api_key(self) -> str:
        """Key for the hosted embedding model; Gemini shares the LLM key."""
        if self.embedding_api_model.startswith("gemini/"):
            return self.gemini_api_key
        return ""

    @property
    def neo4j_configured(self) -> bool:
        """A Neo4j URI is set, so the projection can be synced."""
        return bool(self.neo4j_uri.strip())

    @property
    def neo4j_enabled(self) -> bool:
        """Neo4j is the selected graph backend and has a URI."""
        return self.graph_backend == "neo4j" and self.neo4j_configured

    @property
    def live_connectors_enabled(self) -> bool:
        return self.data_mode in {"live", "hybrid"}

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
