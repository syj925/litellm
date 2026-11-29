import json
import uuid
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal, Protocol, TypeAlias

from typing_extensions import assert_never

from litellm.proxy.management_helpers.account_organization import account_origin_of
from litellm.repositories.prisma_protocols import TableActions
from litellm.repositories.table_repositories import PrismaTableRepository
from litellm.types.proxy.auth.user_roles import LitellmUserRoles
from litellm.types.proxy.management_endpoints.signup import InviteRole

if TYPE_CHECKING:
    from prisma import models as prisma_models

_EMAIL_LOCK_SQL: Final = "SELECT 1 AS locked FROM pg_advisory_xact_lock(468530002, hashtext($1))"
_ORG_LOCK_SQL: Final = "SELECT 1 AS locked FROM pg_advisory_xact_lock(468530003, hashtext($1))"
INVITE_LIFETIME: Final = timedelta(days=7)

AccountOrigin: TypeAlias = Literal["self_signup", "org_invite"]


@dataclass(frozen=True, slots=True)
class EmailTaken:
    pass


@dataclass(frozen=True, slots=True)
class OrgFull:
    pass


@dataclass(frozen=True, slots=True)
class LastOrgAdmin:
    pass


@dataclass(frozen=True, slots=True)
class NewSelfSignupAccount:
    email: str
    password_hash: str
    tier_id: str
    models: tuple[str, ...]
    max_budget: float
    budget_duration: str | None
    budget_reset_at: datetime | None
    now: datetime


@dataclass(frozen=True, slots=True)
class SelfSignupAccount:
    user_id: str
    organization_id: str


@dataclass(frozen=True, slots=True)
class NewOrgInvite:
    organization_id: str
    email: str
    role: InviteRole
    invited_by: str
    max_members: int
    now: datetime


@dataclass(frozen=True, slots=True)
class OrgInviteCreated:
    user_id: str
    invitation_id: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class RoleGrant:
    user_role: LitellmUserRoles
    membership_role: LitellmUserRoles


def invite_role_grant(role: InviteRole) -> RoleGrant:
    match role:
        case "admin":
            return RoleGrant(user_role=LitellmUserRoles.INTERNAL_USER, membership_role=LitellmUserRoles.ORG_ADMIN)
        case "member":
            return RoleGrant(user_role=LitellmUserRoles.INTERNAL_USER, membership_role=LitellmUserRoles.INTERNAL_USER)
        case "viewer":
            return RoleGrant(
                user_role=LitellmUserRoles.INTERNAL_USER_VIEW_ONLY,
                membership_role=LitellmUserRoles.INTERNAL_USER_VIEW_ONLY,
            )
        case _:
            assert_never(role)


class OrgInviteStore(Protocol):
    async def create_org_invite(self, invite: NewOrgInvite) -> OrgInviteCreated | EmailTaken | OrgFull: ...


class AccountStore(OrgInviteStore, Protocol):
    async def email_exists(self, email: str) -> bool: ...

    async def create_self_signup_account(self, account: NewSelfSignupAccount) -> SelfSignupAccount | EmailTaken: ...


class _AccountTransaction(Protocol):
    @property
    def litellm_usertable(self) -> TableActions["prisma_models.LiteLLM_UserTable"]: ...

    @property
    def litellm_budgettable(self) -> TableActions["prisma_models.LiteLLM_BudgetTable"]: ...

    @property
    def litellm_organizationtable(self) -> TableActions["prisma_models.LiteLLM_OrganizationTable"]: ...

    @property
    def litellm_organizationmembership(self) -> TableActions["prisma_models.LiteLLM_OrganizationMembership"]: ...

    @property
    def litellm_invitationlink(self) -> TableActions["prisma_models.LiteLLM_InvitationLink"]: ...

    async def execute_raw(self, query: str, *args: object) -> int: ...

    async def query_raw(self, query: str, *args: object) -> object: ...


class _TransactionalClient(Protocol):
    def tx(self) -> AbstractAsyncContextManager[_AccountTransaction]: ...


def _email_filter(email: str) -> Mapping[str, object]:
    return MappingProxyType({"user_email": {"equals": email, "mode": "insensitive"}})


def _origin_metadata(origin: AccountOrigin) -> str:
    return json.dumps({"account_origin": origin})


async def _lock_email_if_free(tx: _AccountTransaction, email: str) -> bool:
    await tx.execute_raw("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    await tx.query_raw(_EMAIL_LOCK_SQL, email.lower())
    return await tx.litellm_usertable.find_first(where=_email_filter(email)) is None


async def _self_signup_org_is_full(tx: _AccountTransaction, organization_id: str, max_members: int) -> bool:
    organization: Final = await tx.litellm_organizationtable.find_unique(where={"organization_id": organization_id})
    if account_origin_of(organization) != "self_signup":
        return False
    members: Final = await tx.litellm_organizationmembership.count(where={"organization_id": organization_id})
    return members >= max_members


def _membership_key(organization_id: str, user_id: str) -> Mapping[str, object]:
    return MappingProxyType({"user_id_organization_id": {"user_id": user_id, "organization_id": organization_id}})


async def _is_last_admin_under_org_lock(tx: _AccountTransaction, organization_id: str, user_id: str) -> bool:
    await tx.execute_raw("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    await tx.query_raw(_ORG_LOCK_SQL, organization_id)
    admins: Final = await tx.litellm_organizationmembership.find_many(
        where={"organization_id": organization_id, "user_role": LitellmUserRoles.ORG_ADMIN.value}
    )
    admin_ids: Final = frozenset(admin.user_id for admin in admins)
    return user_id in admin_ids and admin_ids <= {user_id}


class AccountRepository(PrismaTableRepository["prisma_models.LiteLLM_UserTable"]):
    table_name = "litellm_usertable"

    @property
    def _client(self) -> _TransactionalClient:
        client: Final[_TransactionalClient] = self.prisma_client
        return client

    async def email_exists(self, email: str) -> bool:
        return await self.table.find_first(where=_email_filter(email)) is not None

    async def create_self_signup_account(self, account: NewSelfSignupAccount) -> SelfSignupAccount | EmailTaken:
        user_id: Final = str(uuid.uuid4())
        organization_id: Final = str(uuid.uuid4())
        async with self._client.tx() as tx:
            if not await _lock_email_if_free(tx, account.email):
                return EmailTaken()
            budget: Final = await tx.litellm_budgettable.create(
                data={
                    "max_budget": account.max_budget,
                    "budget_duration": account.budget_duration,
                    "budget_reset_at": account.budget_reset_at,
                    "created_by": user_id,
                    "updated_by": user_id,
                }
            )
            await tx.litellm_organizationtable.create(
                data={
                    "organization_id": organization_id,
                    "organization_alias": account.email,
                    "budget_id": budget.budget_id,
                    "tier_id": account.tier_id,
                    "models": list(account.models),
                    "metadata": _origin_metadata("self_signup"),
                    "created_by": user_id,
                    "updated_by": user_id,
                }
            )
            await tx.litellm_usertable.create(
                data={
                    "user_id": user_id,
                    "user_email": account.email,
                    "password": account.password_hash,
                    "password_reset_required": False,
                    "last_breach_check_at": account.now,
                    "user_role": LitellmUserRoles.INTERNAL_USER.value,
                    "models": [],
                    "organization_id": organization_id,
                    "metadata": _origin_metadata("self_signup"),
                }
            )
            await tx.litellm_organizationmembership.create(
                data={
                    "user_id": user_id,
                    "organization_id": organization_id,
                    "user_role": LitellmUserRoles.ORG_ADMIN.value,
                }
            )
        return SelfSignupAccount(user_id=user_id, organization_id=organization_id)

    async def create_org_invite(self, invite: NewOrgInvite) -> OrgInviteCreated | EmailTaken | OrgFull:
        user_id: Final = str(uuid.uuid4())
        grant: Final = invite_role_grant(invite.role)
        expires_at: Final = invite.now + INVITE_LIFETIME
        async with self._client.tx() as tx:
            if not await _lock_email_if_free(tx, invite.email):
                return EmailTaken()
            await tx.query_raw(_ORG_LOCK_SQL, invite.organization_id)
            if await _self_signup_org_is_full(tx, invite.organization_id, invite.max_members):
                return OrgFull()
            await tx.litellm_usertable.create(
                data={
                    "user_id": user_id,
                    "user_email": invite.email,
                    "user_role": grant.user_role.value,
                    "models": [],
                    "organization_id": invite.organization_id,
                    "metadata": _origin_metadata("org_invite"),
                }
            )
            await tx.litellm_organizationmembership.create(
                data={
                    "user_id": user_id,
                    "organization_id": invite.organization_id,
                    "user_role": grant.membership_role.value,
                }
            )
            invitation: Final = await tx.litellm_invitationlink.create(
                data={
                    "user_id": user_id,
                    "created_at": invite.now,
                    "expires_at": expires_at,
                    "created_by": invite.invited_by,
                    "updated_at": invite.now,
                    "updated_by": invite.invited_by,
                }
            )
        return OrgInviteCreated(user_id=user_id, invitation_id=invitation.id, expires_at=expires_at)

    async def update_org_member_role(
        self, organization_id: str, user_id: str, role: str, keep_an_admin: bool
    ) -> LastOrgAdmin | None:
        async with self._client.tx() as tx:
            if keep_an_admin and await _is_last_admin_under_org_lock(tx, organization_id, user_id):
                return LastOrgAdmin()
            await tx.litellm_organizationmembership.update(
                where=_membership_key(organization_id, user_id), data={"user_role": role}
            )
        return None

    async def remove_org_member(
        self, organization_id: str, user_id: str, keep_an_admin: bool
    ) -> "prisma_models.LiteLLM_OrganizationMembership | LastOrgAdmin | None":
        async with self._client.tx() as tx:
            if keep_an_admin and await _is_last_admin_under_org_lock(tx, organization_id, user_id):
                return LastOrgAdmin()
            return await tx.litellm_organizationmembership.delete(where=_membership_key(organization_id, user_id))
