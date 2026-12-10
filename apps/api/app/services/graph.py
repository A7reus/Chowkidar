from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.models import Company, Policy, Risk, Supplier
from app.schemas import GraphEdge, GraphNode, GraphOut


def _short(text: str, limit: int = 58) -> str:
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


def build_supply_graph(
    data: Mapping[str, list[dict[str, Any]]],
) -> tuple[list[GraphNode], list[GraphEdge]]:
    """Nodes and edges for the /graph view from plain rows.

    Both backends produce the same rows (Postgres from ORM objects, Neo4j from
    Cypher), so the view is identical whichever one served it.
    """
    nodes: dict[str, GraphNode] = {}
    edges: dict[str, GraphEdge] = {}

    def add_node(node: GraphNode) -> None:
        nodes.setdefault(node.id, node)

    def add_edge(source: str, target: str, label: str) -> None:
        edge_id = f"{source}->{target}"
        edges.setdefault(edge_id, GraphEdge(id=edge_id, source=source, target=target, label=label))

    company = (data.get("company") or [None])[0]
    company_node_id = ""
    if company is not None:
        company_node_id = company["id"]
        add_node(
            GraphNode(
                id=company_node_id,
                label=company["name"],
                kind="company",
                detail=f"{company['country']} · {company['sector']}",
            )
        )

    for supplier in data.get("suppliers", []):
        add_node(
            GraphNode(
                id=supplier["id"],
                label=supplier["name"],
                kind="supplier",
                detail=f"Tier {supplier['tier']} · {supplier['country']}",
            )
        )
        if company_node_id:
            add_edge(company_node_id, supplier["id"], "sources from")

    for policy in data.get("policies", []):
        add_node(
            GraphNode(
                id=policy["id"],
                label=policy["name"],
                kind="policy",
                detail=f"v{policy['version']} · {policy['owner']}",
            )
        )
        if company_node_id:
            add_edge(company_node_id, policy["id"], "governed by")

    for risk in data.get("risks", []):
        add_node(
            GraphNode(
                id=risk["id"],
                label=_short(risk["title"]),
                kind="risk",
                priority=risk["priority"],
                detail=f"Score {float(risk['score']):.1f} · {risk['status']}",
            )
        )
        if risk.get("supplier"):
            add_edge(risk["id"], risk["supplier"], "affects")
        if risk.get("obligation"):
            add_node(
                GraphNode(
                    id=risk["obligation"],
                    label=_short(risk["obligation_title"]),
                    kind="obligation",
                    detail=f"{risk['obligation_jurisdiction']} · {risk['obligation_type']}",
                )
            )
            add_edge(risk["id"], risk["obligation"], "arises from")

    return list(nodes.values()), list(edges.values())


async def _postgres_rows(session: AsyncSession) -> dict[str, list[dict[str, Any]]]:
    company = (await session.execute(select(Company).limit(1))).scalar_one_or_none()
    suppliers = (
        (await session.execute(select(Supplier).order_by(Supplier.tier, Supplier.name)))
        .scalars()
        .all()
    )
    risks = (
        (
            await session.execute(
                select(Risk)
                .options(selectinload(Risk.supplier), selectinload(Risk.obligation))
                .order_by(Risk.score.desc())
                .limit(8)
            )
        )
        .scalars()
        .all()
    )
    policies = (
        (await session.execute(select(Policy).order_by(Policy.name).limit(5))).scalars().all()
    )
    return {
        "company": (
            [
                {
                    "id": f"company:{company.id}",
                    "name": company.name,
                    "country": company.country,
                    "sector": company.sector,
                }
            ]
            if company is not None
            else []
        ),
        "suppliers": [
            {
                "id": f"supplier:{supplier.id}",
                "name": supplier.name,
                "tier": supplier.tier,
                "country": supplier.country,
            }
            for supplier in suppliers
        ],
        "policies": [
            {
                "id": f"policy:{policy.id}",
                "name": policy.name,
                "version": policy.version,
                "owner": policy.owner,
            }
            for policy in policies
        ],
        "risks": [
            {
                "id": f"risk:{risk.id}",
                "title": risk.title,
                "priority": risk.priority,
                "score": risk.score,
                "status": risk.status,
                "supplier": f"supplier:{risk.supplier_id}" if risk.supplier_id else None,
                "obligation": f"obligation:{risk.obligation.id}" if risk.obligation else None,
                "obligation_title": risk.obligation.title if risk.obligation else None,
                "obligation_jurisdiction": (
                    risk.obligation.jurisdiction if risk.obligation else None
                ),
                "obligation_type": risk.obligation.obligation_type if risk.obligation else None,
            }
            for risk in risks
        ],
    }


async def _neo4j_graph(session: AsyncSession) -> GraphOut | str:
    """The /graph view from Neo4j, or the reason it could not be served."""
    from app.graph.backend import neo4j_skip_reason, read_supply_graph
    from app.graph.neo4j_client import get_store, status
    from app.graph.neo4j_sync import workspace_id

    reason = neo4j_skip_reason()
    store = get_store() if reason is None else None
    if store is None:
        return reason or "neo4j_not_configured"
    company_id = (await session.execute(select(Company.id).limit(1))).scalar_one_or_none()
    try:
        data = await read_supply_graph(store, workspace_id(company_id))
    except Exception as exc:
        return status.record_failure(exc)
    if company_id is not None and not data.get("company"):
        status.last_error = "No Neo4j projection for this workspace; run `make graph-sync`."
        return "projection_empty"
    synced_at = (data.get("sync") or [{}])[0].get("synced_at")
    nodes, edges = build_supply_graph(data)
    return GraphOut(
        nodes=nodes,
        edges=edges,
        backend="neo4j",
        projection_synced_at=synced_at,
    )


async def get_graph(session: AsyncSession) -> GraphOut:
    note: str | None = None
    if get_settings().graph_backend == "neo4j":
        from app.graph.neo4j_client import status

        served = await _neo4j_graph(session)
        if isinstance(served, GraphOut):
            status.record("neo4j")
            return served
        note = served
        status.record("postgres", note)
    nodes, edges = build_supply_graph(await _postgres_rows(session))
    return GraphOut(
        nodes=nodes,
        edges=edges,
        backend="postgres",
        backend_note=note,
    )
