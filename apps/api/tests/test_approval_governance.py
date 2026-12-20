"""Human-approval rules for remediation actions and approval assignment."""

from __future__ import annotations

from typing import Any

import pytest
from app.schemas import ActionUpdateRequest, ApprovalCreateRequest
from app.services.approvals import approver_may_decide
from app.services.risks import (
    ActionTransitionError,
    NoApproverError,
    check_action_transition,
    resolve_approver,
)
from pydantic import ValidationError


@pytest.mark.parametrize("new", ["approved", "rejected", "pending_approval"])
@pytest.mark.parametrize("current", ["draft", "in_progress", "rejected", "done"])
def test_workflow_only_statuses_cannot_be_set_by_editing(current: str, new: str) -> None:
    if current == new:
        check_action_transition(current, new)  # resending the same status is a no-op
        return
    with pytest.raises(ActionTransitionError):
        check_action_transition(current, new)


@pytest.mark.parametrize("new", ["in_progress", "done"])
@pytest.mark.parametrize("current", ["draft", "rejected"])
def test_work_cannot_start_before_approval(current: str, new: str) -> None:
    with pytest.raises(ActionTransitionError, match="Request approval first"):
        check_action_transition(current, new)


@pytest.mark.parametrize("new", ["draft", "in_progress", "done"])
def test_pending_action_waits_for_the_approver(new: str) -> None:
    with pytest.raises(ActionTransitionError, match="awaiting"):
        check_action_transition("pending_approval", new)


@pytest.mark.parametrize(
    ("current", "new"),
    [
        ("approved", "in_progress"),
        ("approved", "done"),
        ("in_progress", "done"),
        ("done", "in_progress"),
        ("rejected", "draft"),
        ("draft", "draft"),
        ("approved", "approved"),
    ],
)
def test_allowed_transitions(current: str, new: str) -> None:
    check_action_transition(current, new)


def test_approved_action_cannot_return_to_draft() -> None:
    with pytest.raises(ActionTransitionError):
        check_action_transition("approved", "draft")


def test_action_update_limits_field_lengths() -> None:
    with pytest.raises(ValidationError):
        ActionUpdateRequest(owner_role="x" * 65)
    with pytest.raises(ValidationError):
        ActionUpdateRequest(description="x" * 5001)


def test_approval_request_no_longer_defaults_to_a_demo_address() -> None:
    assert ApprovalCreateRequest.model_validate(
        {"action_id": "00000000-0000-0000-0000-000000000001"}
    ).assigned_to is None


def test_assigned_approver_may_decide_case_insensitively() -> None:
    assert approver_may_decide("Approver@Chowkidar.app", "approver@chowkidar.app", True)


def test_other_approver_cannot_decide_an_active_assignees_approval() -> None:
    assert not approver_may_decide("second@chowkidar.app", "approver@chowkidar.app", True)


def test_orphaned_assignment_is_open_to_any_approver() -> None:
    # Seeded approvals name approver@chowkidar.demo; the hosted approver signs in
    # as approver@chowkidar.app, so the seeded address has no active account.
    assert approver_may_decide("approver@chowkidar.app", "approver@chowkidar.demo", False)


class _Result:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _FakeSession:
    """Returns queued scalar results in order; records the number of queries."""

    def __init__(self, results: list[Any]) -> None:
        self._results = list(results)
        self.queries = 0

    async def execute(self, _statement: Any) -> _Result:
        self.queries += 1
        return _Result(self._results.pop(0))


@pytest.mark.asyncio
async def test_resolve_approver_defaults_to_the_active_approver() -> None:
    session = _FakeSession(["approver@chowkidar.app"])
    assert await resolve_approver(session, None) == "approver@chowkidar.app"  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_resolve_approver_falls_back_to_an_admin() -> None:
    session = _FakeSession([None, "admin@chowkidar.app"])
    assert await resolve_approver(session, "  ") == "admin@chowkidar.app"  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_resolve_approver_returns_the_stored_email_for_a_named_assignee() -> None:
    session = _FakeSession(["approver@chowkidar.app"])
    assert (
        await resolve_approver(session, "APPROVER@chowkidar.app")  # type: ignore[arg-type]
        == "approver@chowkidar.app"
    )
    assert session.queries == 1


@pytest.mark.asyncio
async def test_resolve_approver_rejects_an_unknown_assignee() -> None:
    session = _FakeSession([None])
    with pytest.raises(NoApproverError):
        await resolve_approver(session, "approver@chowkidar.demo")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_resolve_approver_requires_someone_to_decide() -> None:
    session = _FakeSession([None, None])
    with pytest.raises(NoApproverError):
        await resolve_approver(session, None)  # type: ignore[arg-type]
