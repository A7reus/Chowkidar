from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.audit import record_audit
from app.core.auth import Role, UserContext
from app.db.models import (
    AgentRun,
    Approval,
    AuditEvent,
    Obligation,
    RemediationAction,
    ReportRun,
    Risk,
    Signal,
    User,
)
from app.schemas import (
    ActionCreateRequest,
    ActionOut,
    ActionUpdateRequest,
    ApprovalCreateRequest,
    ApprovalOut,
    RiskDetail,
    RiskLineageOut,
    RiskListResponse,
    RiskUpdateRequest,
)
from app.services.serializers import (
    action_out,
    approval_out,
    risk_detail,
    risk_lineage_out,
    risk_list_item,
)

PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# Action statuses that only the approval workflow may set: an approval request
# sets ``pending_approval``; an approver's decision sets ``approved``/``rejected``.
WORKFLOW_ONLY_ACTION_STATUSES = frozenset({"pending_approval", "approved", "rejected"})
# Work can start or finish only on an action a human approver has approved.
APPROVED_ACTION_STATUSES = frozenset({"approved", "in_progress", "done"})
# Columns that are NOT NULL; an explicit ``null`` for them is ignored.
_REQUIRED_ACTION_FIELDS = frozenset({"status", "owner_role", "description"})


class ActionTransitionError(ValueError):
    """An action status change that would bypass the human approval step."""


def check_action_transition(current: str, new: str) -> None:
    """Refuse action status changes that would skip the human approver."""
    if new == current:
        return
    if new in WORKFLOW_ONLY_ACTION_STATUSES:
        raise ActionTransitionError(
            f"Status '{new}' is set by the approval workflow, not by editing the action"
        )
    if current == "pending_approval":
        raise ActionTransitionError("The action is awaiting a human approver's decision")
    if new in {"in_progress", "done"} and current not in APPROVED_ACTION_STATUSES:
        raise ActionTransitionError(
            "Request approval first: work starts only after a human approver approves"
        )
    if new == "draft" and current not in {"draft", "rejected"}:
        raise ActionTransitionError("Only a draft or rejected action can return to draft")


def _risk_options():
    return (
        selectinload(Risk.supplier),
        selectinload(Risk.obligation)
        .selectinload(Obligation.signal)
        .selectinload(Signal.source),
        selectinload(Risk.evidence),
        selectinload(Risk.actions),
        selectinload(Risk.approvals),
    )


async def list_risks(
    session: AsyncSession,
    *,
    priority: str | None = None,
    status: str | None = None,
    verification_status: str | None = None,
    supplier_id: uuid.UUID | None = None,
    category: str | None = None,
    severity: str | None = None,
    likelihood: str | None = None,
    query: str | None = None,
    sort: str = "score",
    limit: int = 50,
    offset: int = 0,
) -> RiskListResponse:
    conditions = []
    if priority:
        conditions.append(Risk.priority == priority)
    if status:
        conditions.append(Risk.status == status)
    if verification_status:
        conditions.append(Risk.verification_status == verification_status)
    if supplier_id:
        conditions.append(Risk.supplier_id == supplier_id)
    if category:
        conditions.append(Risk.category == category)
    if severity:
        conditions.append(Risk.severity == severity)
    if likelihood:
        conditions.append(Risk.likelihood == likelihood)
    if query:
        pattern = f"%{query.strip()}%"
        conditions.append(
            or_(
                Risk.title.ilike(pattern),
                Risk.description.ilike(pattern),
                Risk.rationale.ilike(pattern),
            )
        )

    total = (
        await session.execute(select(func.count()).select_from(Risk).where(*conditions))
    ).scalar_one()
    order_by = {
        "score": Risk.score.desc(),
        "created_at": Risk.created_at.desc(),
        "updated_at": Risk.updated_at.desc(),
        # Severity order, not alphabetical (which puts "low" before "medium").
        "priority": case(PRIORITY_RANK, value=Risk.priority, else_=len(PRIORITY_RANK)).asc(),
    }.get(sort, Risk.score.desc())
    risks = list(
        (
            await session.execute(
                select(Risk)
                .options(*_risk_options())
                .where(*conditions)
                .order_by(order_by)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    priority_rows = (
        await session.execute(select(Risk.priority, func.count(Risk.id)).group_by(Risk.priority))
    ).all()
    counts = {priority_name: 0 for priority_name in ("critical", "high", "medium", "low")}
    for priority_name, count in priority_rows:
        counts[str(priority_name)] = int(count)
    return RiskListResponse(
        items=[risk_list_item(risk) for risk in risks],
        total=int(total),
        counts_by_priority=counts,
    )


async def get_risk(session: AsyncSession, risk_id: uuid.UUID) -> RiskDetail | None:
    risk = (
        await session.execute(select(Risk).options(*_risk_options()).where(Risk.id == risk_id))
    ).scalar_one_or_none()
    if risk is None:
        return None
    return risk_detail(risk)


async def get_risk_lineage(
    session: AsyncSession, risk_id: uuid.UUID
) -> RiskLineageOut | None:
    risk = (
        await session.execute(select(Risk).options(*_risk_options()).where(Risk.id == risk_id))
    ).scalar_one_or_none()
    if risk is None:
        return None

    trace_id = str((risk.extra or {}).get("trace_id") or "") or None
    recent_reports = list(
        (
            await session.execute(
                select(ReportRun).order_by(ReportRun.generated_at.desc()).limit(200)
            )
        )
        .scalars()
        .all()
    )
    reports = [
        report
        for report in recent_reports
        if str(risk.id)
        in {str(item) for item in (report.summary or {}).get("risk_ids", [])}
    ]

    entity_ids = [
        str(risk.id),
        *(str(action.id) for action in risk.actions),
        *(str(approval.id) for approval in risk.approvals),
        *(str(report.id) for report in reports),
    ]
    audit_conditions = [
        AuditEvent.entity_id.in_(entity_ids),
        AuditEvent.payload["risk_id"].astext == str(risk.id),
    ]
    if trace_id:
        audit_conditions.append(
            and_(
                AuditEvent.entity_type == "agent_run",
                AuditEvent.entity_id == trace_id,
            )
        )
    audit_events = list(
        (
            await session.execute(
                select(AuditEvent)
                .where(or_(*audit_conditions))
                .order_by(AuditEvent.seq.asc())
                .limit(200)
            )
        )
        .scalars()
        .all()
    )

    agent_run = None
    if trace_id:
        agent_run = (
            await session.execute(
                select(AgentRun)
                .where(AgentRun.trace_id == trace_id)
                .order_by(AgentRun.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    return risk_lineage_out(
        risk,
        reports=reports,
        audit_events=audit_events,
        agent_run=agent_run,
    )


async def create_action(
    session: AsyncSession,
    risk_id: uuid.UUID,
    payload: ActionCreateRequest,
    actor: UserContext,
) -> ActionOut | None:
    risk = await session.get(Risk, risk_id)
    if risk is None:
        return None
    action = RemediationAction(
        risk_id=risk.id,
        title=payload.title,
        description=payload.description,
        owner_role=payload.owner_role,
        due_date=payload.due_date,
        priority=payload.priority,
        status="draft",
        automated=False,
    )
    session.add(action)
    await session.flush()
    await record_audit(
        session,
        actor=actor,
        action="action.created",
        entity_type="remediation_action",
        entity_id=str(action.id),
        payload={
            "risk_id": str(risk.id),
            "title": action.title,
            "priority": action.priority,
            "demo": True,
        },
    )
    return action_out(action)


async def update_action(
    session: AsyncSession,
    action_id: uuid.UUID,
    payload: ActionUpdateRequest,
    actor: UserContext,
) -> ActionOut | None:
    action = await session.get(RemediationAction, action_id)
    if action is None:
        return None
    updates = {
        field: value
        for field, value in payload.model_dump(exclude_unset=True).items()
        if not (value is None and field in _REQUIRED_ACTION_FIELDS)
    }
    previous_status = action.status
    if payload.status is not None and "status" in updates:
        check_action_transition(previous_status, payload.status)
    for field, value in updates.items():
        setattr(action, field, value)
    await session.flush()
    await record_audit(
        session,
        actor=actor,
        action="action.updated",
        entity_type="remediation_action",
        entity_id=str(action.id),
        payload={
            "risk_id": str(action.risk_id),
            "changed": sorted(updates),
            "previous_status": previous_status,
            "status": action.status,
            "demo": True,
        },
    )
    return action_out(action)


async def update_risk_status(
    session: AsyncSession,
    risk_id: uuid.UUID,
    payload: RiskUpdateRequest,
    actor: UserContext,
) -> RiskDetail | None:
    risk = (
        await session.execute(select(Risk).options(*_risk_options()).where(Risk.id == risk_id))
    ).scalar_one_or_none()
    if risk is None:
        return None
    previous = risk.status
    risk.status = payload.status
    risk.updated_at = datetime.now(UTC)
    await session.flush()
    await record_audit(
        session,
        actor=actor,
        action="risk.status_changed",
        entity_type="risk",
        entity_id=str(risk.id),
        payload={
            "from": previous,
            "to": risk.status,
            "title": risk.title,
            "demo": True,
        },
    )
    return risk_detail(risk)


class NoApproverError(ValueError):
    """No active approver can receive the approval request."""


async def resolve_approver(session: AsyncSession, requested: str | None) -> str:
    """Return the email of the active approver who should decide a request.

    A named assignee must be an active approver or admin. Without one, the
    request goes to the first active approver (by email), then to an admin.
    """
    deciders = (Role.APPROVER.value, Role.ADMIN.value)
    if requested and requested.strip():
        email = (
            await session.execute(
                select(User.email).where(
                    func.lower(User.email) == requested.strip().lower(),
                    User.is_active.is_(True),
                    User.role.in_(deciders),
                )
            )
        ).scalar_one_or_none()
        if email is None:
            raise NoApproverError("No active approver or admin has that email")
        return email
    for role in deciders:
        email = (
            await session.execute(
                select(User.email)
                .where(User.is_active.is_(True), User.role == role)
                .order_by(User.email)
                .limit(1)
            )
        ).scalar_one_or_none()
        if email is not None:
            return email
    raise NoApproverError("No active approver is configured for this workspace")


async def request_approval(
    session: AsyncSession,
    risk_id: uuid.UUID,
    payload: ApprovalCreateRequest,
    actor: UserContext,
) -> ApprovalOut | None:
    risk = await session.get(Risk, risk_id)
    if risk is None:
        return None
    action = await session.get(RemediationAction, payload.action_id)
    if action is None or action.risk_id != risk.id:
        return None
    existing = (
        await session.execute(
            select(Approval)
            .where(
                Approval.action_id == action.id,
                Approval.status == "pending",
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return approval_out(existing, risk_title=risk.title, action_title=action.title)

    assignee = await resolve_approver(session, payload.assigned_to)
    approval = Approval(
        risk_id=risk.id,
        action_id=action.id,
        requested_by=actor.email,
        assigned_to=assignee,
        status="pending",
        extra={"note": payload.note, "demo": True},
    )
    action.status = "pending_approval"
    session.add(approval)
    await session.flush()
    await record_audit(
        session,
        actor=actor,
        action="approval.requested",
        entity_type="approval",
        entity_id=str(approval.id),
        payload={
            "risk_id": str(risk.id),
            "risk_title": risk.title,
            "action_id": str(action.id),
            "action_title": action.title,
            "assigned_to": approval.assigned_to,
            "demo": True,
        },
    )
    return approval_out(approval, risk_title=risk.title, action_title=action.title)
