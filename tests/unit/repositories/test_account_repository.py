from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace, TracebackType
from typing import Final

import pytest
from pydantic import TypeAdapter

from litellm.repositories.account_repository import (
    AccountRepository,
    EmailTaken,
    NewOrgInvite,
    NewSelfSignupAccount,
    OrgFull,
    OrgInviteCreated,
    SelfSignupAccount,
)
from litellm.types.proxy.management_endpoints.signup import InviteRole

NOW: Final = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


_FILTER: Final = TypeAdapter[Mapping[str, str]](Mapping[str, str])
_METADATA: Final = TypeAdapter[Mapping[str, str]](Mapping[str, str])


def _column_matches(value: object, condition: object) -> bool:
    if not isinstance(condition, Mapping):
        return value == condition
    insensitive: Final = _FILTER.validate_python(condition)
    return isinstance(value, str) and value.lower() == insensitive["equals"].lower()


def _matches(row: Mapping[str, object], where: Mapping[str, object]) -> bool:
    return all(_column_matches(row.get(column), condition) for column, condition in where.items())


@dataclass
class FakeTable:
    rows: tuple[Mapping[str, object], ...] = ()
    generated_key: str | None = None

    async def find_first(self, where: Mapping[str, object]) -> SimpleNamespace | None:
        found: Final = next((row for row in self.rows if _matches(row, where)), None)
        return None if found is None else SimpleNamespace(**found)

    async def count(self, where: Mapping[str, object]) -> int:
        return sum(1 for row in self.rows if _matches(row, where))

    async def create(self, data: Mapping[str, object]) -> SimpleNamespace:
        generated: Final = (
            {} if self.generated_key is None else {self.generated_key: f"{self.generated_key}-{len(self.rows) + 1}"}
        )
        row: Final = {**generated, **data}
        self.rows = (*self.rows, row)
        return SimpleNamespace(**row)


@dataclass
class FakeDb:
    litellm_usertable: FakeTable = field(default_factory=FakeTable)
    litellm_budgettable: FakeTable = field(default_factory=lambda: FakeTable(generated_key="budget_id"))
    litellm_organizationtable: FakeTable = field(default_factory=FakeTable)
    litellm_organizationmembership: FakeTable = field(default_factory=FakeTable)
    litellm_invitationlink: FakeTable = field(default_factory=lambda: FakeTable(generated_key="id"))
    raw_calls: tuple[tuple[object, ...], ...] = ()

    async def execute_raw(self, query: str, *args: object) -> int:
        self.raw_calls = (*self.raw_calls, (query, *args))
        return 0

    async def query_raw(self, query: str, *args: object) -> object:
        self.raw_calls = (*self.raw_calls, (query, *args))
        return [{"locked": 1}]


@dataclass
class FakeTransaction:
    db: FakeDb

    async def __aenter__(self) -> FakeDb:
        return self.db

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        return None


@dataclass
class FakePrismaClient:
    db: FakeDb = field(default_factory=FakeDb)

    def tx(self) -> FakeTransaction:
        return FakeTransaction(self.db)


def _signup(email: str = "ada@example.com", budget_duration: str | None = None) -> NewSelfSignupAccount:
    return NewSelfSignupAccount(
        email=email,
        password_hash="scrypt:hash",
        tier_id="free",
        models=("gpt-mini", "claude-mini"),
        max_budget=1.5,
        budget_duration=budget_duration,
        budget_reset_at=None if budget_duration is None else NOW + timedelta(days=30),
        now=NOW,
    )


def _invite(role: InviteRole = "member", email: str = "bob@example.com", max_members: int = 10) -> NewOrgInvite:
    return NewOrgInvite(
        organization_id="org-1", email=email, role=role, invited_by="owner-1", max_members=max_members, now=NOW
    )


def _metadata(row: Mapping[str, object]) -> Mapping[str, str]:
    return _METADATA.validate_json(str(row["metadata"]))


@pytest.mark.asyncio
async def test_self_signup_creates_the_user_its_org_budget_and_admin_membership() -> None:
    client: Final = FakePrismaClient()

    created: Final = await AccountRepository(client).create_self_signup_account(_signup(budget_duration="30d"))

    assert isinstance(created, SelfSignupAccount)
    (user,) = client.db.litellm_usertable.rows
    (org,) = client.db.litellm_organizationtable.rows
    (budget,) = client.db.litellm_budgettable.rows
    (membership,) = client.db.litellm_organizationmembership.rows
    assert user["user_id"] == created.user_id
    assert user["user_email"] == "ada@example.com"
    assert user["password"] == "scrypt:hash"
    assert user["password_reset_required"] is False
    assert user["last_breach_check_at"] == NOW
    assert user["user_role"] == "internal_user"
    assert user["models"] == []
    assert user["organization_id"] == created.organization_id
    assert _metadata(user) == {"account_origin": "self_signup"}
    assert org["organization_id"] == created.organization_id
    assert org["organization_alias"] == "ada@example.com"
    assert org["tier_id"] == "free"
    assert org["models"] == ["gpt-mini", "claude-mini"]
    assert org["budget_id"] == budget["budget_id"]
    assert _metadata(org) == {"account_origin": "self_signup"}
    assert (budget["max_budget"], budget["budget_duration"]) == (1.5, "30d")
    assert budget["budget_reset_at"] == NOW + timedelta(days=30)
    assert membership == {
        "user_id": created.user_id,
        "organization_id": created.organization_id,
        "user_role": "org_admin",
    }


@pytest.mark.asyncio
async def test_self_signup_takes_the_email_lock_on_the_lowercased_address() -> None:
    client: Final = FakePrismaClient()

    await AccountRepository(client).create_self_signup_account(_signup(email="Ada@Example.com"))

    lock_calls: Final = [call for call in client.db.raw_calls if "pg_advisory_xact_lock" in str(call[0])]
    assert lock_calls[0][1:] == ("ada@example.com",)


@pytest.mark.asyncio
async def test_self_signup_for_a_case_variant_of_an_existing_email_writes_nothing() -> None:
    client: Final = FakePrismaClient()
    client.db.litellm_usertable.rows = ({"user_id": "existing", "user_email": "Ada@Example.com"},)

    created: Final = await AccountRepository(client).create_self_signup_account(_signup())

    assert created == EmailTaken()
    assert len(client.db.litellm_usertable.rows) == 1
    assert client.db.litellm_organizationtable.rows == ()
    assert client.db.litellm_budgettable.rows == ()
    assert client.db.litellm_organizationmembership.rows == ()


@pytest.mark.asyncio
async def test_email_exists_ignores_case() -> None:
    client: Final = FakePrismaClient()
    client.db.litellm_usertable.rows = ({"user_id": "existing", "user_email": "Ada@Example.com"},)
    repository: Final = AccountRepository(client)

    assert await repository.email_exists("ada@example.com") is True
    assert await repository.email_exists("bob@example.com") is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "user_role", "membership_role"),
    [
        ("admin", "internal_user", "org_admin"),
        ("member", "internal_user", "internal_user"),
        ("viewer", "internal_user_viewer", "internal_user_viewer"),
    ],
)
async def test_org_invite_creates_a_passwordless_user_membership_and_week_long_link(
    role: InviteRole, user_role: str, membership_role: str
) -> None:
    client: Final = FakePrismaClient()

    created: Final = await AccountRepository(client).create_org_invite(_invite(role=role))

    assert isinstance(created, OrgInviteCreated)
    (user,) = client.db.litellm_usertable.rows
    (membership,) = client.db.litellm_organizationmembership.rows
    (link,) = client.db.litellm_invitationlink.rows
    assert user["user_id"] == created.user_id
    assert user["user_email"] == "bob@example.com"
    assert user["user_role"] == user_role
    assert "password" not in user
    assert user["organization_id"] == "org-1"
    assert user["models"] == []
    assert _metadata(user) == {"account_origin": "org_invite"}
    assert membership == {"user_id": created.user_id, "organization_id": "org-1", "user_role": membership_role}
    assert link["id"] == created.invitation_id
    assert link["user_id"] == created.user_id
    assert link["expires_at"] == created.expires_at == NOW + timedelta(days=7)
    assert (link["created_by"], link["updated_by"]) == ("owner-1", "owner-1")


@pytest.mark.asyncio
async def test_org_invite_for_a_registered_email_leaves_that_account_alone() -> None:
    client: Final = FakePrismaClient()
    client.db.litellm_usertable.rows = ({"user_id": "existing", "user_email": "BOB@example.com"},)

    created: Final = await AccountRepository(client).create_org_invite(_invite())

    assert created == EmailTaken()
    assert len(client.db.litellm_usertable.rows) == 1
    assert client.db.litellm_organizationmembership.rows == ()
    assert client.db.litellm_invitationlink.rows == ()


@pytest.mark.asyncio
async def test_org_invite_stops_at_the_member_limit() -> None:
    client: Final = FakePrismaClient()
    client.db.litellm_organizationmembership.rows = (
        {"user_id": "a", "organization_id": "org-1", "user_role": "org_admin"},
        {"user_id": "b", "organization_id": "org-1", "user_role": "internal_user"},
        {"user_id": "c", "organization_id": "org-2", "user_role": "internal_user"},
    )
    repository: Final = AccountRepository(client)

    full: Final = await repository.create_org_invite(_invite(max_members=2))
    room: Final = await repository.create_org_invite(_invite(max_members=3))

    assert full == OrgFull()
    assert isinstance(room, OrgInviteCreated)
    assert [row["user_id"] for row in client.db.litellm_usertable.rows] == [room.user_id]
