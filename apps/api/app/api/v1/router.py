from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    approvals,
    audit,
    auth,
    dashboard,
    evals,
    graph,
    internal,
    meta,
    pipeline,
    public,
    reports,
    risks,
    search,
    signals,
    sources,
    suppliers,
    warehouse,
    webhooks,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(meta.router)
api_router.include_router(dashboard.router)
api_router.include_router(sources.router)
api_router.include_router(signals.router)
api_router.include_router(suppliers.router)
api_router.include_router(risks.router)
api_router.include_router(approvals.router)
api_router.include_router(audit.router)
api_router.include_router(search.router)
api_router.include_router(graph.router)
api_router.include_router(reports.router)
api_router.include_router(pipeline.router)
api_router.include_router(evals.router)
api_router.include_router(public.router)
api_router.include_router(warehouse.router)
api_router.include_router(webhooks.router)
api_router.include_router(internal.router)
