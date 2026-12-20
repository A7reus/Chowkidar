"""Supabase identities map to workspace users by Supabase id first."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from app.core.auth import Role, UserContext
from app.services.users import WorkspaceUserError, resolve_workspace_user

TOKEN_USER = UserContext(
    id="sb-approver", email="Approver@Chowkidar.app", name="x", role=Role.VIEWER
)
ROW = SimpleNamespace(
    id="u-approver",
    email="approver@chowkidar.app",
    name="Nusrat Jahan",
    role="approver",
    is_active=True,
)


class _Result:
    def __init__(self, value: Any) -> None:
        self.value = value

    def scalar_one_or_none(self) -> Any:
        return self.value


class _Session:
    def __init__(self, *results: Any) -> None:
        self.results = list(results)
        self.queries = 0

    async def execute(self, _statement: Any) -> _Result:
        self.queries += 1
        return _Result(self.results.pop(0))


@pytest.mark.asyncio
async def test_linked_supabase_id_is_used_without_an_email_lookup() -> None:
    session = _Session(ROW)
    user = await resolve_workspace_user(session, TOKEN_USER)  # type: ignore[arg-type]
    assert user.role == Role.APPROVER and user.id == "u-approver"
    assert session.queries == 1


@pytest.mark.asyncio
async def test_unlinked_row_is_matched_by_email() -> None:
    session = _Session(None, ROW)
    user = await resolve_workspace_user(session, TOKEN_USER)  # type: ignore[arg-type]
    assert user.email == "approver@chowkidar.app"
    assert session.queries == 2


@pytest.mark.asyncio
async def test_identity_without_a_matching_row_is_refused() -> None:
    # No row has this Supabase id, and the email query only matches unlinked
    # rows, so a row linked to another Supabase account is not returned.
    session = _Session(None, None)
    with pytest.raises(WorkspaceUserError, match="not provisioned"):
        await resolve_workspace_user(session, TOKEN_USER)  # type: ignore[arg-type]
