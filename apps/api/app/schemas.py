from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RoleLiteral = Literal["admin", "analyst", "approver", "viewer"]
PriorityLiteral = Literal["low", "medium", "high", "critical"]
RiskStatusLiteral = Literal["open", "in_review", "mitigating", "closed"]
VerificationLiteral = Literal["verified", "needs_review", "insufficient_evidence"]
ActionStatusLiteral = Literal[
    "draft", "pending_approval", "approved", "in_progress", "done", "rejected"
]
ApprovalStatusLiteral = Literal["pending", "approved", "rejected"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class UserOut(ORMModel):
    id: str
    email: str
    name: str
    role: RoleLiteral
    is_demo: bool = False


class DemoLoginRequest(BaseModel):
    role: RoleLiteral = "approver"


class PasswordLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=512)


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=4096)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    refresh_token: str | None = None
    expires_in: int | None = None
    expires_at: int | None = None
    user: UserOut


class AuthConfigOut(BaseModel):
    auth_mode: str
    demo_mode: bool
    password_auth: bool
    demo_users: list[UserOut] = Field(default_factory=list)


class HealthOut(BaseModel):
    status: str
    app: str
    version: str
    database: str
    auth_mode: str
    demo_mode: bool
    llm_mode: str
    llm_live_ready: bool = False
    data_mode: str
    live_connectors: list[str] = Field(default_factory=list)
    live_connectors_enabled: bool = False
    scheduler_enabled: bool = False
    scheduler_running: bool = False
    scheduler_next_run_at: str | None = None
    revision: str | None = None
    timestamp: datetime


class SourceOut(ORMModel):
    id: uuid.UUID
    name: str
    stream_key: str
    source_type: str
    jurisdiction: str
    url: str
    cadence: str
    status: str
    connector_key: str = "fixture"
    last_sync_mode: str | None = None
    last_signal_count: int = 0
    last_synced_at: datetime | None
    last_error: str | None


class SourceSyncResponse(BaseModel):
    source: SourceOut
    signals_created: int
    message: str
    mode: str = "fixture"
    connector: str = "fixture"


class SignalOut(ORMModel):
    id: uuid.UUID
    source_id: uuid.UUID
    supplier_id: uuid.UUID | None
    external_id: str
    title: str
    summary: str
    url: str
    jurisdiction: str
    signal_type: str
    severity: str
    published_at: datetime
    ingested_at: datetime
    status: str
    source_name: str | None = None
    supplier_name: str | None = None


class SignalDetail(SignalOut):
    raw_text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class SignalEnrichmentOut(BaseModel):
    """Result of fetching a signal's source URL through the Fetch MCP server."""

    signal_id: uuid.UUID
    url: str
    via: str
    server: str
    server_version: str
    transport: str
    tool: str
    chars: int
    truncated: bool
    elapsed_ms: int
    fetched_at: datetime
    pii_redactions: dict[str, int] = Field(default_factory=dict)
    prompt_injection_suspected: bool = False
    excerpt: str


class SignalListResponse(BaseModel):
    items: list[SignalOut]
    total: int


class ObligationOut(ORMModel):
    id: uuid.UUID
    title: str
    description: str
    jurisdiction: str
    obligation_type: str
    applies_to: str
    effective_date: date | None
    confidence: float
    citation_url: str
    citation_quote: str
    section_path: str
    status: str


class SupplierOut(ORMModel):
    id: uuid.UUID
    name: str
    country: str
    tier: int
    category: str
    status: str
    risk_level: str


class EvidenceOut(ORMModel):
    id: uuid.UUID
    quote: str
    citation_url: str
    citation_label: str
    confidence: float
    supports: str


class ActionOut(ORMModel):
    id: uuid.UUID
    risk_id: uuid.UUID
    title: str
    description: str
    owner_role: str
    due_date: date | None
    priority: str
    status: ActionStatusLiteral
    automated: bool


class ApprovalOut(ORMModel):
    id: uuid.UUID
    risk_id: uuid.UUID
    action_id: uuid.UUID | None
    requested_by: str
    assigned_to: str
    status: ApprovalStatusLiteral
    decision: str | None
    rationale: str | None
    decided_at: datetime | None
    created_at: datetime
    risk_title: str | None = None
    action_title: str | None = None


class ScoreBreakdown(BaseModel):
    severity: str
    likelihood: str
    exposure: str
    severity_weight: float
    likelihood_weight: float
    exposure_weight: float
    severity_value: int
    likelihood_value: int
    exposure_value: int
    score: float
    priority: str
    formula: str


class RiskListItem(ORMModel):
    id: uuid.UUID
    title: str
    description: str
    category: str
    severity: str
    likelihood: str
    exposure: str
    score: float
    priority: str
    status: str
    confidence: float
    verification_status: VerificationLiteral
    supplier_name: str | None = None
    obligation_title: str | None = None
    evidence_count: int = 0
    action_count: int = 0
    created_at: datetime
    updated_at: datetime


class RiskDetail(RiskListItem):
    rationale: str
    score_breakdown: dict[str, Any]
    supplier: SupplierOut | None = None
    obligation: ObligationOut | None = None
    evidence: list[EvidenceOut] = Field(default_factory=list)
    actions: list[ActionOut] = Field(default_factory=list)
    approvals: list[ApprovalOut] = Field(default_factory=list)


class RiskListResponse(BaseModel):
    items: list[RiskListItem]
    total: int
    counts_by_priority: dict[str, int]


class ActionCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=500)
    description: str = Field(default="", max_length=5000)
    owner_role: str = Field(default="analyst", min_length=1, max_length=64)
    due_date: date | None = None
    priority: PriorityLiteral = "medium"


class ActionUpdateRequest(BaseModel):
    """Fields an analyst may edit on a remediation action.

    The statuses pending_approval, approved and rejected are set only by the
    approval workflow, and work can start only after a human approver approves.
    """

    status: ActionStatusLiteral | None = None
    owner_role: str | None = Field(default=None, min_length=1, max_length=64)
    due_date: date | None = None
    description: str | None = Field(default=None, max_length=5000)


class RiskUpdateRequest(BaseModel):
    status: RiskStatusLiteral


class ApprovalCreateRequest(BaseModel):
    action_id: uuid.UUID
    # Email of an active approver (or admin). Omit it to assign the request to
    # the workspace's active approver.
    assigned_to: str | None = Field(default=None, max_length=255)
    note: str = Field(default="", max_length=2000)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    rationale: str = Field(min_length=5, max_length=3000)


class ApprovalListResponse(BaseModel):
    items: list[ApprovalOut]
    total: int


class TrendPoint(BaseModel):
    date: str
    open: int
    high: int


class TopRisk(BaseModel):
    id: uuid.UUID
    title: str
    priority: str
    score: float
    supplier_name: str | None = None
    status: str


class SourceHealth(BaseModel):
    id: uuid.UUID
    name: str
    stream_key: str
    jurisdiction: str
    status: str
    connector_key: str = "fixture"
    last_sync_mode: str | None = None
    last_synced_at: datetime | None
    signal_count: int


class DashboardSummary(BaseModel):
    company_name: str
    total_risks: int
    open_risks: int
    critical_risks: int
    high_risks: int
    pending_approvals: int
    signals_last_7_days: int
    verified_evidence_rate: float
    trend: list[TrendPoint]
    top_risks: list[TopRisk]
    source_health: list[SourceHealth]
    recent_signals: list[SignalOut]


class ReportCreateRequest(BaseModel):
    format: Literal["pdf", "json", "markdown"] = "json"


class ReportOut(ORMModel):
    id: uuid.UUID
    format: str
    status: str
    storage_backend: str
    content_sha256: str
    size_bytes: int
    summary: dict[str, Any]
    generated_at: datetime


class ReportListResponse(BaseModel):
    items: list[ReportOut]
    total: int


class ReportDownloadResponse(BaseModel):
    report: ReportOut
    download_url: str
    content_type: str


class AuditEventOut(ORMModel):
    id: uuid.UUID
    actor_id: str
    actor_email: str
    action: str
    entity_type: str
    entity_id: str
    payload: dict[str, Any]
    prev_hash: str
    hash: str
    created_at: datetime


class AuditListResponse(BaseModel):
    items: list[AuditEventOut]
    total: int


class AuditVerifyOut(BaseModel):
    valid: bool
    events: int
    head: str | None = None
    broken_at: int | None = None
    reason: str | None = None


class GraphNode(BaseModel):
    id: str
    label: str
    kind: Literal["company", "supplier", "obligation", "risk", "policy"]
    priority: str | None = None
    detail: str | None = None


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    label: str


GraphBackend = Literal["postgres", "neo4j"]


class GraphOut(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    backend: GraphBackend = Field(
        default="postgres", description="Store that actually served this graph."
    )
    backend_note: str | None = Field(
        default=None,
        description=(
            "Why Postgres served the graph although GRAPH_BACKEND=neo4j "
            "(neo4j_not_configured, neo4j_unreachable, neo4j_error, projection_empty)."
        ),
    )
    projection_synced_at: str | None = Field(
        default=None, description="When the Neo4j projection was last synced (Neo4j only)."
    )


class SearchResult(BaseModel):
    chunk_id: uuid.UUID
    content: str
    citation_label: str
    citation_url: str
    section_path: str
    score: float
    signal_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    mode: str


GraphRAGNodeKind = Literal[
    "company", "supplier", "buyer", "policy", "signal", "obligation", "risk"
]


class GraphRAGEntityRef(BaseModel):
    id: str
    kind: GraphRAGNodeKind
    label: str
    relevance: float


class GraphRAGSearchResult(SearchResult):
    """A cited chunk plus the knowledge-graph entities it connects to."""

    related_entity_ids: list[str]
    related_entities: list[GraphRAGEntityRef]
    retrieval_score: float
    graph_score: float
    origin: Literal["retrieval", "graph"]


class GraphRAGEntity(BaseModel):
    """An entity resolved from the query text or from a retrieved chunk."""

    node_id: str
    kind: GraphRAGNodeKind
    label: str
    matched_text: str
    score: float
    source: Literal["query", "evidence"]
    chunk_id: uuid.UUID | None = None


class GraphRAGNode(BaseModel):
    id: str
    label: str
    kind: GraphRAGNodeKind
    detail: str | None = None
    priority: str | None = None
    hop: int
    relevance: float
    seed: bool
    matched_by: list[str]


class GraphRAGEdge(BaseModel):
    id: str
    source: str
    target: str
    label: str
    inferred: bool = False


class GraphRAGSubgraph(BaseModel):
    nodes: list[GraphRAGNode]
    edges: list[GraphRAGEdge]


class GraphRAGPath(BaseModel):
    node_ids: list[str]
    description: str


class GraphRAGResponse(SearchResponse):
    """Hybrid retrieval fused with multi-hop supply-chain graph traversal."""

    results: list[GraphRAGSearchResult]
    graph_evidence: list[GraphRAGSearchResult]
    entities: list[GraphRAGEntity]
    jurisdictions: list[str]
    subgraph: GraphRAGSubgraph
    paths: list[GraphRAGPath]
    traversal_summary: str
    hops: int
    graph_backend: GraphBackend = Field(
        default="postgres", description="Store that actually ran the multi-hop traversal."
    )
    graph_backend_note: str | None = Field(
        default=None,
        description=(
            "Why Postgres ran the traversal although GRAPH_BACKEND=neo4j "
            "(neo4j_not_configured, neo4j_unreachable, neo4j_error, projection_stale)."
        ),
    )


class PipelineRunRequest(BaseModel):
    source_ids: list[uuid.UUID] | None = None
    mode: Literal["mock", "live"] = "mock"


class AgentRunOut(ORMModel):
    id: uuid.UUID
    workflow: str
    status: str
    input: dict[str, Any]
    output: dict[str, Any]
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    trace_id: str


class PipelineRunResponse(BaseModel):
    run: AgentRunOut
    message: str
    counts: dict[str, int]
    created_risk_ids: list[uuid.UUID]
    errors: list[str]


class SupplierImportRow(BaseModel):
    row: int
    status: Literal["created", "updated", "unchanged", "rejected"]
    name: str = ""
    country: str | None = None
    supplier_id: uuid.UUID | None = None
    reason: str | None = None
    changed_fields: list[str] = Field(default_factory=list)


class SupplierImportReport(BaseModel):
    dry_run: bool
    format: Literal["csv", "xlsx"]
    filename: str
    sha256: str
    total_rows: int
    created: int
    updated: int
    unchanged: int
    rejected: int
    rows: list[SupplierImportRow]


class DocumentUploadResponse(BaseModel):
    duplicate: bool
    signal_id: uuid.UUID
    source_id: uuid.UUID
    title: str
    filename: str
    sha256: str
    size_bytes: int
    content_type: str
    parser: str
    pages: int | None = None
    chars: int
    truncated: bool = False
    chunks: int
    message: str
    pipeline: PipelineRunResponse | None = None
    pipeline_error: str | None = None
class PipelineRunStarted(BaseModel):
    run: AgentRunOut
    events_url: str


class PublicModes(BaseModel):
    auth_mode: str
    demo_mode: bool
    llm_mode: str
    llm_live_ready: bool
    llm_local_enabled: bool
    data_mode: str
    embedding_mode: str
    rag_contextual_mode: str
    storage_backend: str
    live_connectors: list[str]
    scheduler_enabled: bool
    scheduler_running: bool
    scheduler_next_run_at: str | None = None


class PublicCounts(BaseModel):
    sources: int
    signals: int
    signals_set_aside: int
    evidence_chunks: int
    obligations: int
    risks: int
    open_risks: int
    risks_by_priority: dict[str, int]
    verified_risks: int
    remediation_actions: int
    approvals_pending: int
    approvals_decided: int
    reports: int
    agent_runs: int


class PublicEval(BaseModel):
    name: str
    total_cases: int
    passed_cases: int
    pass_rate: float
    extraction_accuracy: float
    citation_coverage: float
    verifier_pass_rate: float
    no_legal_advice_rate: float
    priority_agreement: float
    generated_at: datetime | None = None


class PublicAudit(BaseModel):
    valid: bool
    events: int
    head_prefix: str | None = None
    last_event_at: datetime | None = None


class PublicPipelineRun(BaseModel):
    status: str
    mode: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    counts: dict[str, int] = Field(default_factory=dict)


class PublicSourceSync(BaseModel):
    stream_key: str
    name: str
    jurisdiction: str
    connector_key: str
    status: str
    last_sync_mode: str | None = None
    last_synced_at: datetime | None = None


class PublicStatus(BaseModel):
    """Read-only, unauthenticated aggregates for the public /docs page.

    Counts and modes only: no risk titles, supplier names, quotes, users or
    error strings.
    """

    app: str
    version: str
    revision: str | None = None
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unavailable"]
    modes: PublicModes
    counts: PublicCounts | None = None
    evals: PublicEval | None = None
    audit: PublicAudit | None = None
    last_pipeline_run: PublicPipelineRun | None = None
    sources: list[PublicSourceSync] = Field(default_factory=list)
    generated_at: datetime
    cache_seconds: int


class LineageNode(BaseModel):
    id: str
    kind: Literal[
        "source",
        "signal",
        "obligation",
        "risk",
        "evidence",
        "action",
        "approval",
        "report",
    ]
    label: str
    status: str | None = None
    href: str | None = None
    detail: str | None = None
    occurred_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RiskLineageOut(BaseModel):
    risk_id: uuid.UUID
    trace_id: str | None = None
    nodes: list[LineageNode] = Field(default_factory=list)
    reports: list[ReportOut] = Field(default_factory=list)
    audit_events: list[AuditEventOut] = Field(default_factory=list)
    agent_run: AgentRunOut | None = None


class EvalCaseResult(BaseModel):
    case_id: str
    passed: bool
    citation_coverage: float
    verifier_pass: bool
    no_legal_advice: bool
    notes: list[str]


class EvalSummary(BaseModel):
    name: str
    total_cases: int
    passed_cases: int
    extraction_accuracy: float
    citation_coverage: float
    verifier_pass_rate: float
    no_legal_advice_rate: float
    priority_agreement: float
    results: list[EvalCaseResult]
    generated_at: datetime


class MessageResponse(BaseModel):
    message: str


WarehouseDatasetLiteral = Literal["risks", "audit_events", "signals", "suppliers"]
WarehousePresetLiteral = Literal["risk_distribution", "audit_integrity", "supplier_exposure"]
WarehouseFormatLiteral = Literal["parquet", "csv"]


class WarehouseTableOut(BaseModel):
    name: str
    row_count: int


class WarehouseSummaryOut(BaseModel):
    status: Literal["ready", "empty"]
    engine: Literal["duckdb"] = "duckdb"
    duckdb_version: str
    storage: str
    tables: list[WarehouseTableOut]
    total_rows: int
    presets: list[WarehousePresetLiteral]
    last_synced_at: datetime | None


class WarehouseQueryIn(BaseModel):
    view: WarehousePresetLiteral | None = None
    sql: str | None = Field(default=None, max_length=10_000)
    refresh: bool = False


class WarehouseQueryOut(BaseModel):
    view: WarehousePresetLiteral | None
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    execution_ms: float
    synced_at: datetime | None


class WarehouseExportIn(BaseModel):
    table: WarehouseDatasetLiteral
    format: WarehouseFormatLiteral = "parquet"
    refresh: bool = False


class WarehouseExportOut(BaseModel):
    table: WarehouseDatasetLiteral
    format: WarehouseFormatLiteral
    file_name: str
    path: str
    row_count: int
    size_bytes: int
    exported_at: datetime
    download_url: str


class InternalSourceOut(BaseModel):
    """A source as automation sees it: addressed by its stable slug (stream_key)."""

    slug: str
    name: str
    connector: str
    live_capable: bool
    status: str
    last_sync_mode: str | None = None
    last_synced_at: datetime | None = None


class InternalPipelineRunRequest(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    source_slugs: list[str] | None = Field(default=None, max_length=20)


class WebhookTargetOut(BaseModel):
    target: str


class WebhookStatusOut(BaseModel):
    enabled: bool
    signed: bool
    targets: list[WebhookTargetOut]
    events: list[str]


class WebhookDeliveryOut(BaseModel):
    target: str
    outcome: Literal["delivered", "failed", "refused"]
    ok: bool
    attempts: int
    status_code: int | None = None
    error: str | None = None


class WebhookTestResponse(BaseModel):
    enabled: bool
    delivery_id: str | None = None
    results: list[WebhookDeliveryOut]


class SignalAnomalyOut(BaseModel):
    source: str
    stream_key: str
    day: date
    direction: Literal["spike", "drop"]
    method: Literal["zscore", "poisson"]
    observed: int
    expected: float
    baseline_days: int
    baseline_stdev: float | None
    z_score: float | None
    p_value: float | None
    threshold: float
    explanation: str


class SourceVolumeOut(BaseModel):
    source: str
    stream_key: str
    status: Literal["ok", "anomaly", "inactive", "insufficient_history"]
    days_observed: int
    total_signals: int
    latest_count: int
    baseline_mean: float | None
    anomaly_count: int


class SignalVolumeOut(BaseModel):
    as_of: date
    lookback_days: int
    baseline_window_days: int
    sources: list[SourceVolumeOut]
    anomalies: list[SignalAnomalyOut]


class ScoreOutlierOut(BaseModel):
    risk_id: str
    title: str
    score: float
    side: Literal["high", "low"]


class ScoreDistributionOut(BaseModel):
    count: int
    mean: float | None
    median: float | None
    stdev: float | None
    minimum: float | None
    maximum: float | None
    p25: float | None
    p75: float | None
    p90: float | None
    iqr: float | None
    lower_fence: float | None
    upper_fence: float | None
    outliers: list[ScoreOutlierOut]


class ConcentrationShareOut(BaseModel):
    supplier_id: str
    name: str
    tier: int | None
    open_risks: int
    total_score: float
    share: float


class ConcentrationOut(BaseModel):
    hhi: float
    band: Literal["none", "unconcentrated", "moderate", "high"]
    effective_suppliers: float | None
    supplier_count: int
    top_share: float | None
    shares: list[ConcentrationShareOut]


class HeatmapCellOut(BaseModel):
    severity: str
    likelihood: str
    risk_count: int
    open_count: int
    max_score: float


class WarehouseInsightsOut(BaseModel):
    as_of: date
    signal_volume: SignalVolumeOut
    score_distribution: ScoreDistributionOut
    concentration: ConcentrationOut
    heatmap: list[HeatmapCellOut]
    thresholds: dict[str, float]
    synced_at: datetime | None
