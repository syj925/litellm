"""Client for the public self sign-up e2e tests: the anonymous sign-up and onboarding routes, and the calls a
signed-up customer makes with the dashboard session key the sign-up hands back."""

from __future__ import annotations

import base64
import secrets
import warnings
from dataclasses import dataclass, field
from collections.abc import Mapping
from typing import Final, Literal, TypeAlias

from e2e_http import (
    Headers,
    NoBody,
    ProbeResult,
    StreamingResponse,
    Success,
    UnknownApiError,
    is_ok,
    unwrap,
)
from e2e_config import unique_marker
from e2e_metadata import STEP_FRAMES, step
from models import (
    ChatBody,
    ChatMessage,
    KeyGenerateBody,
    OrgDeleteBody,
    OrgDeleteResponse,
    OrgInfoParams,
    OrgInfoResponse,
    TeamDeleteBody,
    TeamNewBody,
    TeamNewResponse,
    UiLoginBody,
    UiLoginResponse,
    UserDeleteBody,
    UserDeleteResponse,
    UserInfoParams,
)
from proxy_client import ProxyClient
from pydantic import BaseModel, ConfigDict, Field, RootModel

SIGNUP_TIER_ID: Final = "e2e-signup-trial"
SIGNUP_TIER_RPM: Final = 3
FAST_MODEL: Final = "e2e-signup-fast"
SMART_MODEL: Final = "e2e-signup-smart"
SIGNUP_MODELS: Final = (FAST_MODEL, SMART_MODEL)
STRONG_PASSWORD: Final = "Correct-Horse-9-Battery"

InviteRole: TypeAlias = Literal["admin", "member", "viewer"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ClientHeaders(Headers):
    """What a browser behind the trusted ingress sends: the hop the ingress appended, and a bearer once signed in."""

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    x_forwarded_for: str = Field(serialization_alias="x-forwarded-for")
    authorization: str | None = Field(default=None, repr=False)


class SignupBody(_Frozen):
    email: str
    password: str = Field(repr=False)


class UiConfig(_Frozen):
    self_signup_enabled: bool


class SignupResponse(_Frozen):
    redirect_url: str
    token: str = Field(repr=False)


class SessionClaims(_Frozen):
    user_id: str
    key: str = Field(repr=False)
    user_email: str | None
    user_role: str
    exp: int


class OnboardingClaims(_Frozen):
    key: str = Field(repr=False)


class MeResponse(_Frozen):
    user_id: str
    user_email: str | None
    user_role: str


class CallerOrganization(_Frozen):
    organization_id: str
    can_edit_limits: bool


class CallerOrganizations(RootModel[tuple[CallerOrganization, ...]]):
    model_config = ConfigDict(frozen=True)


class OrganizationUsageParams(_Frozen):
    organization_id: str


class TierRef(_Frozen):
    tier_id: str


class OrganizationUsage(_Frozen):
    tier: TierRef | None


class TierModelLimit(_Frozen):
    rpm: int


class NewTierBody(_Frozen):
    tier_id: str
    tier_alias: str
    model_limits: Mapping[str, TierModelLimit]
    default_limits: TierModelLimit


class TierInfoParams(_Frozen):
    tier_id: str


class TierInfo(_Frozen):
    tier_id: str
    model_limits: Mapping[str, TierModelLimit]


class KeyGenerateResponse(_Frozen):
    key: str = Field(repr=False)
    organization_id: str | None


class MemberInviteBody(_Frozen):
    organization_id: str
    email: str
    role: InviteRole


class MemberInviteResponse(_Frozen):
    user_id: str
    invitation_id: str


class GetTokenParams(_Frozen):
    invite_link: str


class GetTokenResponse(_Frozen):
    token: str = Field(repr=False)


class InvitationClaimBody(_Frozen):
    invitation_link: str
    user_id: str
    password: str = Field(repr=False)


class PasswordChangeBody(_Frozen):
    current_password: str = Field(repr=False)
    new_password: str = Field(repr=False)


class InvitationNewBody(_Frozen):
    user_id: str


class OrgMemberAddEntry(_Frozen):
    user_id: str
    role: Literal["org_admin", "internal_user"]


class OrgMemberAddBody(_Frozen):
    organization_id: str
    member: tuple[OrgMemberAddEntry, ...]


class UserNewBody(_Frozen):
    user_email: str
    user_role: str
    organizations: tuple[str, ...]


class TeamMemberEntry(_Frozen):
    user_id: str
    role: Literal["admin", "user"]


class TeamMemberAddBody(_Frozen):
    team_id: str
    member: tuple[TeamMemberEntry, ...]


class AuditParams(_Frozen):
    organization_id: str


class UserListByEmailParams(_Frozen):
    user_email: str


class UserListTotal(_Frozen):
    total: int


class OrgBudgetUpdateBody(_Frozen):
    organization_id: str
    max_budget: float


class OrgBudgetUpdateResponse(_Frozen):
    organization_id: str


def fresh_source() -> str:
    """A random client address in 100.64.0.0/10, so no earlier run has spent sign-up attempts from it."""
    return f"100.{64 + secrets.randbelow(64)}.{secrets.randbelow(256)}.{1 + secrets.randbelow(254)}"


def fresh_email(label: str) -> str:
    return f"e2e-signup-{label}-{unique_marker()}@example.com"


def _jwt_payload(token: str) -> bytes:
    """The dashboard reads its JWTs client side, without the master key, so the test does too."""
    payload: Final = token.split(".")[1]
    return base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))


def session_claims(token: str) -> SessionClaims:
    return SessionClaims.model_validate_json(_jwt_payload(token))


def onboarding_key(token: str) -> str:
    return OnboardingClaims.model_validate_json(_jwt_payload(token)).key


@dataclass(frozen=True, slots=True)
class SignedUp:
    email: str
    claims: SessionClaims
    organization_id: str
    set_cookie: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class SelfSignupClient:
    proxy: ProxyClient

    def _as(self, source: str, key: str | None = None) -> ClientHeaders:
        return ClientHeaders(x_forwarded_for=source, authorization=None if key is None else f"Bearer {key}")

    @step("Make sure the sign-up tier exists with {rpm} requests per minute per model")
    def ensure_signup_tier(self, rpm: int = SIGNUP_TIER_RPM) -> int:
        """The tier the gateway config names. Its per-model RPM is read back, so a stack that already has it with a
        different limit is judged by the limit it really enforces."""
        existing: Final = self.proxy.transport.get(
            "/rate_limit_tier/info",
            headers=self.proxy.transport.master,
            params=TierInfoParams(tier_id=SIGNUP_TIER_ID),
            response_type=TierInfo,
        )
        if is_ok(existing):
            return min(unwrap(existing).model_limits[model].rpm for model in SIGNUP_MODELS)
        limit: Final = TierModelLimit(rpm=rpm)
        _ = unwrap(
            self.proxy.transport.post(
                "/rate_limit_tier/new",
                headers=self.proxy.transport.master,
                json=NewTierBody(
                    tier_id=SIGNUP_TIER_ID,
                    tier_alias="e2e sign-up trial",
                    model_limits={model: limit for model in SIGNUP_MODELS},
                    default_limits=limit,
                ),
                response_type=TierInfo,
            )
        )
        return rpm

    @step("Read the dashboard's ui-config as an anonymous visitor")
    def ui_config(self) -> UiConfig:
        return unwrap(
            self.proxy.transport.get(
                "/.well-known/litellm-ui-config",
                headers=NoBody(),
                params=NoBody(),
                response_type=UiConfig,
            )
        )

    @step("Sign up {email} from the client address {source}")
    def signup(self, email: str, source: str, password: str = STRONG_PASSWORD) -> StreamingResponse:
        return self.proxy.transport.send(
            "/onboarding/signup", headers=self._as(source), json=SignupBody(email=email, password=password)
        )

    @step("Sign up {email} and read the organization the account was given")
    def signed_up(self, email: str, source: str) -> SignedUp:
        response: Final = self.signup(email, source)
        assert response.status_code == 201, (
            f"sign-up of {email} must succeed, got {response.status_code}: {response.body}"
        )
        return self.signed_up_from(email, response, source)

    @step("Read the organization the sign-up of {email} created")
    def signed_up_from(self, email: str, response: StreamingResponse, source: str) -> SignedUp:
        claims: Final = session_claims(SignupResponse.model_validate_json(response.body).token)
        organizations: Final = self.my_organizations(claims.key, source)
        assert len(organizations) == 1, f"a new account belongs to exactly its own organization, got {organizations}"
        return SignedUp(
            email=email,
            claims=claims,
            organization_id=organizations[0].organization_id,
            set_cookie=response.headers.get("set-cookie", ""),
        )

    @step("Read the signed-in account from /management/v1/users/me")
    def me(self, session_key: str, source: str) -> MeResponse:
        return unwrap(
            self.proxy.transport.get(
                "/management/v1/users/me",
                headers=self._as(source, session_key),
                params=NoBody(),
                response_type=MeResponse,
            )
        )

    @step("List the caller's organizations from /rate_limit_tier/my_organizations")
    def my_organizations(self, session_key: str, source: str) -> tuple[CallerOrganization, ...]:
        return unwrap(
            self.proxy.transport.get(
                "/rate_limit_tier/my_organizations",
                headers=self._as(source, session_key),
                params=NoBody(),
                response_type=CallerOrganizations,
            )
        ).root

    @step("Read the organization's rate-limit tier from /rate_limit_tier/organization_usage")
    def organization_tier(self, session_key: str, source: str, organization_id: str) -> str | None:
        usage: Final = unwrap(
            self.proxy.transport.get(
                "/rate_limit_tier/organization_usage",
                headers=self._as(source, session_key),
                params=OrganizationUsageParams(organization_id=organization_id),
                response_type=OrganizationUsage,
            )
        )
        return None if usage.tier is None else usage.tier.tier_id

    @step("Generate a virtual key as the signed-in customer, naming no organization")
    def generate_key(self, session_key: str, source: str) -> KeyGenerateResponse:
        return unwrap(
            self.proxy.transport.post(
                "/key/generate",
                headers=self._as(source, session_key),
                json=KeyGenerateBody(),
                response_type=KeyGenerateResponse,
            )
        )

    @step("Send /chat/completions to {model} with the customer's key")
    def chat(self, key: str, model: str) -> StreamingResponse:
        return self.proxy.transport.send(
            "/chat/completions",
            headers=self.proxy.transport.bearer(key),
            json=ChatBody(model=model, messages=[ChatMessage(role="user", content=f"say hello {unique_marker()}")]),
        )

    def chat_status(self, key: str, model: str) -> int:
        return self.chat(key, model).status_code

    @step("Set the organization's budget to {max_budget} as the proxy admin")
    def set_organization_budget(self, organization_id: str, max_budget: float) -> None:
        _ = unwrap(
            self.proxy.transport.patch(
                "/organization/update",
                headers=self.proxy.transport.master,
                json=OrgBudgetUpdateBody(organization_id=organization_id, max_budget=max_budget),
                response_type=OrgBudgetUpdateResponse,
            )
        )

    @step("Check as the proxy admin that the user {user_id} exists")
    def user_exists(self, user_id: str) -> bool:
        return (
            self.proxy.transport.probe(
                "/user/info", params=UserInfoParams(user_id=user_id), headers=self.proxy.transport.master
            ).status_code
            == 200
        )

    @step("Invite {email} into the organization as {role}")
    def member_invite(
        self, session_key: str, source: str, organization_id: str, email: str, role: InviteRole
    ) -> MemberInviteResponse:
        return unwrap(
            self.proxy.transport.post(
                "/organization/member_invite",
                headers=self._as(source, session_key),
                json=MemberInviteBody(organization_id=organization_id, email=email, role=role),
                response_type=MemberInviteResponse,
            )
        )

    @step("Open the invitation link and set a password, the way the onboarding page does")
    def claim_invitation(self, invite: MemberInviteResponse, source: str, password: str) -> StreamingResponse:
        onboarding: Final = unwrap(
            self.proxy.transport.get(
                "/onboarding/get_token",
                headers=self._as(source),
                params=GetTokenParams(invite_link=invite.invitation_id),
                response_type=GetTokenResponse,
            )
        )
        return self.proxy.transport.send(
            "/onboarding/claim_token",
            headers=self._as(source, onboarding_key(onboarding.token)),
            json=InvitationClaimBody(invitation_link=invite.invitation_id, user_id=invite.user_id, password=password),
        )

    @step("Sign in to the dashboard as {email}")
    def sign_in(self, email: str, password: str, source: str) -> SessionClaims:
        response: Final = unwrap(
            self.proxy.transport.post(
                "/v2/login",
                headers=self._as(source),
                json=UiLoginBody(username=email, password=password),
                response_type=UiLoginResponse,
            )
        )
        return session_claims(response.token)

    @step("Change the signed-in account's own password")
    def change_password(self, session_key: str, source: str, current: str, new: str) -> StreamingResponse:
        return self.proxy.transport.send(
            "/user/password/change",
            headers=self._as(source, session_key),
            json=PasswordChangeBody(current_password=current, new_password=new),
        )

    @step("POST {path} as the customer")
    def post_as(self, session_key: str, source: str, path: str, body: BaseModel) -> StreamingResponse:
        return self.proxy.transport.send(path, headers=self._as(source, session_key), json=body)

    @step("GET /audit for the customer's own organization as the customer")
    def audit_as(self, session_key: str, source: str, organization_id: str) -> ProbeResult:
        return self.proxy.transport.probe(
            "/audit", params=AuditParams(organization_id=organization_id), headers=self._as(source, session_key)
        )

    @step("Create a team inside the customer's organization as the customer")
    def create_team(self, session_key: str, source: str, organization_id: str) -> str:
        return unwrap(
            self.proxy.transport.post(
                "/team/new",
                headers=self._as(source, session_key),
                json=TeamNewBody(team_alias=f"e2e-signup-team-{unique_marker()}", organization_id=organization_id),
                response_type=TeamNewResponse,
            )
        ).team_id

    @step("Read the organization's members from /organization/info as the proxy admin")
    def organization_member_ids(self, organization_id: str) -> frozenset[str]:
        info: Final = unwrap(
            self.proxy.transport.get(
                "/organization/info",
                headers=self.proxy.transport.master,
                params=OrgInfoParams(organization_id=organization_id),
                response_type=OrgInfoResponse,
            )
        )
        return frozenset(member.user_id for member in info.members)

    @step("Count the accounts registered as {email}")
    def accounts_with_email(self, email: str) -> int:
        return unwrap(
            self.proxy.transport.get(
                "/user/list",
                headers=self.proxy.transport.master,
                params=UserListByEmailParams(user_email=email),
                response_type=UserListTotal,
            )
        ).total

    @step("Delete the signed-up account and its organization")
    def delete_account(self, user_ids: tuple[str, ...], organization_id: str) -> None:
        users: Final = self.proxy.transport.post(
            "/user/delete",
            headers=self.proxy.transport.master,
            json=UserDeleteBody(user_ids=list(user_ids)),
            response_type=UserDeleteResponse,
        )
        organization: Final = self.proxy.transport.delete(
            "/organization/delete",
            headers=self.proxy.transport.master,
            json=OrgDeleteBody(organization_ids=[organization_id]),
            response_type=OrgDeleteResponse,
        )
        for result in (users, organization):
            match result:
                case Success() | UnknownApiError(status_code=404):
                    pass
                case _:
                    warnings.warn(f"delete_account failed: {result}", stacklevel=2 + STEP_FRAMES)

    @step("Delete the customer's team")
    def delete_team(self, team_id: str) -> None:
        _ = self.proxy.transport.post(
            "/team/delete",
            headers=self.proxy.transport.master,
            json=TeamDeleteBody(team_ids=[team_id]),
            response_type=NoBody,
        )


def build_client(proxy: ProxyClient) -> SelfSignupClient:
    return SelfSignupClient(proxy=proxy)
