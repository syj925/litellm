"""Live e2e: public self sign-up, against a proxy booted from gateway/self_signup_ci_config.yml.

A stranger signs up through /onboarding/signup and gets a dashboard session for a new account that is the org admin
of its own organization, on the configured rate-limit tier. Everything that account then does stays inside that
organization: its keys are bound to it and limited by the tier and the org budget, it cannot reach the proxy admin
or other tenants, and it brings teammates in through invitation links. Sources are simulated with X-Forwarded-For,
which the proxy trusts because trusted_proxy_ranges names the pytest host. The sign-up model names are registered
per test through /model/new on a real OpenAI deployment, so the tier and budget cases run on real traffic.

Not automated here, because each needs the proxy restarted with another config: sign-up turned off (404 from
/onboarding/signup, no link on the login page), sign-up over plain HTTP without allow_insecure_http (403), and
sign-up closing once SSO is configured.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Final

import pytest
from e2e_config import UI_PASSWORD, UI_USERNAME
from e2e_http import StreamingResponse, assert_auth_denied
from e2e_metadata import Domain, Provider, Route, Subject, meta
from lifecycle import ResourceManager
from models import LiteLLMParamsBody
from proxy_client import Converged, ProxyClient, await_converged
from self_signup_client import (
    FAST_MODEL,
    SIGNUP_TIER_ID,
    SMART_MODEL,
    STRONG_PASSWORD,
    InvitationNewBody,
    OrgMemberAddBody,
    OrgMemberAddEntry,
    SelfSignupClient,
    SignedUp,
    TeamMemberAddBody,
    TeamMemberEntry,
    UserNewBody,
    fresh_email,
    fresh_source,
)

pytestmark: Final = [pytest.mark.e2e, pytest.mark.self_signup_stack]

SOURCE_ATTEMPTS_PER_HOUR: Final = 5
FAST_BACKEND: Final = "openai/gpt-6-luna"
SMART_BACKEND: Final = "openai/gpt-6.1-terra"
SIGNUP_BACKENDS: Final = ((FAST_MODEL, FAST_BACKEND), (SMART_MODEL, SMART_BACKEND))
BUDGET_PROPAGATION_SECONDS: Final = 90.0


def _deploy(proxy: ProxyClient, resources: ResourceManager, name: str, backend: str) -> str:
    model_id: Final = proxy.create_model(name, LiteLLMParamsBody(model=backend, api_key="os.environ/OPENAI_API_KEY"))
    resources.defer(partial(proxy.delete_model, model_id))
    return name


@pytest.fixture
def signup_models(proxy: ProxyClient, resources: ResourceManager) -> tuple[str, ...]:
    """The model names self_signup.models grants every new organization, served by real OpenAI deployments."""
    return tuple(_deploy(proxy, resources, name, backend) for name, backend in SIGNUP_BACKENDS)


@pytest.fixture
def tier_rpm(signup_client: SelfSignupClient) -> int:
    return signup_client.ensure_signup_tier()


@pytest.fixture
def customer(signup_client: SelfSignupClient, resources: ResourceManager, tier_rpm: int) -> SignedUp:
    account: Final = signup_client.signed_up(fresh_email("owner"), fresh_source())
    resources.defer(lambda: signup_client.delete_account((account.claims.user_id,), account.organization_id))
    return account


def _assert_customer_cannot_pull_in(
    signup_client: SelfSignupClient, customer: SignedUp, source: str, team_id: str, label: str, target: str
) -> None:
    session: Final = customer.claims.key
    assert signup_client.user_exists(target), f"{label} ({target}) must exist before probing"
    assert_auth_denied(
        signup_client.post_as(
            session,
            source,
            "/organization/member_add",
            OrgMemberAddBody(
                organization_id=customer.organization_id,
                member=(OrgMemberAddEntry(user_id=target, role="org_admin"),),
            ),
        ),
        f"adding {label} to the customer's org",
    )
    invitation: Final = signup_client.post_as(session, source, "/invitation/new", InvitationNewBody(user_id=target))
    assert invitation.status_code == 400 and "only create invitations" in invitation.body, (
        f"an invite link for {label} must be refused by the tenant check: {invitation.status_code} {invitation.body}"
    )
    team_add: Final = signup_client.post_as(
        session,
        source,
        "/team/member_add",
        TeamMemberAddBody(team_id=team_id, member=(TeamMemberEntry(user_id=target, role="user"),)),
    )
    assert team_add.status_code == 403, f"{label} is outside the team's org: {team_add.status_code} {team_add.body}"


def _burst(signup_client: SelfSignupClient, key: str, model: str, calls: int) -> tuple[int, ...]:
    return tuple(signup_client.chat_status(key, model) for _ in range(calls))


class TestSelfSignup:
    @meta(Subject(domain=Domain.PROXY_AUTH))
    def test_signup_opens_a_dashboard_session_for_an_org_admin_on_the_configured_tier(
        self, signup_client: SelfSignupClient, resources: ResourceManager, tier_rpm: int
    ) -> None:
        assert signup_client.ui_config().self_signup_enabled, "ui-config must advertise sign-up on this stack"
        email: Final = fresh_email("session")
        source: Final = fresh_source()

        response: Final = signup_client.signup(email, source)
        assert response.status_code == 201, (
            f"sign-up must create the account, got {response.status_code}: {response.body}"
        )
        account: Final = signup_client.signed_up_from(email, response, source)
        resources.defer(lambda: signup_client.delete_account((account.claims.user_id,), account.organization_id))

        assert account.set_cookie.startswith("token="), (
            f"sign-up must set the dashboard's token cookie: {account.set_cookie}"
        )
        assert account.claims.exp > 0 and account.claims.user_role == "internal_user", account.claims
        me: Final = signup_client.me(account.claims.key, source)
        assert (me.user_id, me.user_email) == (account.claims.user_id, email), me
        organizations: Final = signup_client.my_organizations(account.claims.key, source)
        assert [org.can_edit_limits for org in organizations] == [True], (
            f"the new account must administer exactly its own organization, got {organizations}"
        )
        assert signup_client.organization_tier(account.claims.key, source, account.organization_id) == SIGNUP_TIER_ID

    @meta(
        Subject(
            domain=Domain.SPEND_BUDGETS,
            route=Route.CHAT_COMPLETIONS,
            providers=(Provider.OPENAI,),
            models=(FAST_BACKEND, SMART_BACKEND),
        )
    )
    @pytest.mark.usefixtures("signup_models")
    def test_customer_keys_are_bound_to_the_org_and_limited_by_its_tier(
        self, signup_client: SelfSignupClient, customer: SignedUp, tier_rpm: int
    ) -> None:
        """Rate limits count per fixed minute, so a burst of 2*rpm+1 calls that straddles a minute boundary still
        overflows one of the two windows. The burst must be refused at least once and never admit more than 2*rpm."""
        source: Final = fresh_source()
        key: Final = signup_client.generate_key(customer.claims.key, source)
        assert key.organization_id == customer.organization_id, (
            f"a key made without organization_id must be bound to the caller's only org, got {key.organization_id}"
        )

        for label, credential, model in (
            ("virtual key", key.key, FAST_MODEL),
            ("session key", customer.claims.key, SMART_MODEL),
        ):
            statuses = _burst(signup_client, credential, model, 2 * tier_rpm + 1)
            assert statuses[0] == 200, f"the {label}'s first call to {model} must succeed, got {statuses}"
            assert set(statuses) <= {200, 429} and 429 in statuses, f"the {label} must hit the tier RPM, got {statuses}"
            assert statuses.count(200) <= 2 * tier_rpm, f"the {label} got past the tier RPM of {tier_rpm}: {statuses}"

    @meta(
        Subject(
            domain=Domain.SPEND_BUDGETS,
            route=Route.CHAT_COMPLETIONS,
            providers=(Provider.OPENAI,),
            models=(SMART_BACKEND,),
        )
    )
    @pytest.mark.usefixtures("signup_models")
    def test_an_org_with_no_budget_left_refuses_its_customers_calls(
        self, signup_client: SelfSignupClient, customer: SignedUp
    ) -> None:
        """Polls through the org cache's refresh. Calls in between may also meet the tier RPM, so only a
        budget_exceeded answer ends the wait."""
        key: Final = signup_client.generate_key(customer.claims.key, fresh_source()).key
        first: Final = signup_client.chat(key, SMART_MODEL)
        assert first.status_code == 200, f"a new account's first call must be served: {first.status_code} {first.body}"

        signup_client.set_organization_budget(customer.organization_id, max_budget=0)

        outcome: Final = await_converged(
            lambda: signup_client.chat(key, SMART_MODEL),
            converged=lambda response: "budget_exceeded" in response.body,
            timeout=BUDGET_PROPAGATION_SECONDS,
            interval=2.0,
            now=time.monotonic,
            sleep=time.sleep,
        )
        refused: Final[StreamingResponse] = outcome.result if isinstance(outcome, Converged) else outcome.last_result
        assert refused.status_code != 200 and "budget_exceeded" in refused.body, (
            f"an org at its budget must refuse the call as budget exceeded: {refused.status_code} {refused.body}"
        )

    @meta(Subject(domain=Domain.PROXY_AUTH))
    def test_parallel_signups_for_one_email_create_exactly_one_account(
        self, signup_client: SelfSignupClient, resources: ResourceManager, tier_rpm: int
    ) -> None:
        email: Final = fresh_email("race")
        with ThreadPoolExecutor(max_workers=10) as pool:
            responses: Final = tuple(
                pool.map(partial(signup_client.signup, email), [fresh_source() for _ in range(10)])
            )
        created: Final = [response for response in responses if response.status_code == 201]
        if created:
            account: Final = signup_client.signed_up_from(email, created[0], fresh_source())
            resources.defer(lambda: signup_client.delete_account((account.claims.user_id,), account.organization_id))

        statuses: Final = sorted(response.status_code for response in responses)
        assert statuses == [201] + [409] * 9, f"exactly one of ten racing sign-ups may win, got {statuses}"
        assert signup_client.accounts_with_email(email) == 1

    @meta(Subject(domain=Domain.PROXY_AUTH))
    def test_one_source_is_throttled_even_behind_a_spoofed_forwarded_for(
        self, signup_client: SelfSignupClient, customer: SignedUp
    ) -> None:
        source: Final = fresh_source()
        allowed: Final = [
            signup_client.signup(customer.email, source).status_code for _ in range(SOURCE_ATTEMPTS_PER_HOUR)
        ]
        assert allowed == [409] * SOURCE_ATTEMPTS_PER_HOUR, (
            f"attempts within the source budget reach the email check: {allowed}"
        )

        refused: Final = signup_client.signup(customer.email, source)
        assert refused.status_code == 429 and int(refused.headers["retry-after"]) > 0, (
            f"attempt {SOURCE_ATTEMPTS_PER_HOUR + 1} from one source must be throttled: {refused.status_code} {refused.headers}"
        )
        spoofed: Final = signup_client.signup(customer.email, f"{fresh_source()}, {source}")
        assert spoofed.status_code == 429, (
            f"a forged leftmost X-Forwarded-For entry must not move the caller to a fresh bucket, got {spoofed.status_code}"
        )
        assert signup_client.signup(customer.email, fresh_source()).status_code == 409, (
            "another source is not throttled"
        )

    @meta(Subject(domain=Domain.PROXY_AUTH))
    def test_customer_cannot_reach_the_proxy_admin_or_other_tenants(
        self, signup_client: SelfSignupClient, resources: ResourceManager, customer: SignedUp
    ) -> None:
        """Each target is a real row, checked before the probes, so a refusal can only come from the tenant checks and
        never from the target being missing. The proxy admin row is made by the admin's own dashboard sign-in."""
        source: Final = fresh_source()
        session: Final = customer.claims.key
        org: Final = customer.organization_id
        team_id: Final = signup_client.create_team(session, source, org)
        resources.defer(lambda: signup_client.delete_team(team_id))
        other_tenant: Final = signup_client.signed_up(fresh_email("other-tenant"), fresh_source())
        resources.defer(
            lambda: signup_client.delete_account((other_tenant.claims.user_id,), other_tenant.organization_id)
        )
        proxy_admin: Final = signup_client.sign_in(UI_USERNAME, UI_PASSWORD, fresh_source())

        _assert_customer_cannot_pull_in(
            signup_client, customer, source, team_id, "the proxy admin", proxy_admin.user_id
        )
        _assert_customer_cannot_pull_in(
            signup_client, customer, source, team_id, "another tenant's admin", other_tenant.claims.user_id
        )

        audit: Final = signup_client.audit_as(session, source, org)
        assert audit.status_code in (401, 403), (
            f"/audit reads every tenant's log and must be refused: {audit.status_code}"
        )
        assert_auth_denied(
            signup_client.post_as(
                session,
                source,
                "/user/new",
                UserNewBody(user_email=fresh_email("smuggled"), user_role="internal_user", organizations=(org,)),
            ),
            "creating users in the customer's org through /user/new",
        )
        assert signup_client.organization_member_ids(org) == {customer.claims.user_id}, (
            "none of the refused calls may have added anyone to the customer's organization"
        )
        assert signup_client.organization_member_ids(other_tenant.organization_id) == {other_tenant.claims.user_id}

    @meta(Subject(domain=Domain.PROXY_AUTH))
    def test_invited_teammate_claims_the_link_and_works_inside_the_org(
        self, signup_client: SelfSignupClient, resources: ResourceManager, customer: SignedUp
    ) -> None:
        source: Final = fresh_source()
        teammate_email: Final = fresh_email("teammate")
        invite: Final = signup_client.member_invite(
            customer.claims.key, source, customer.organization_id, teammate_email, "member"
        )
        resources.defer(lambda: signup_client.proxy.delete_user(invite.user_id))

        claimed: Final = signup_client.claim_invitation(invite, source, STRONG_PASSWORD)
        assert claimed.status_code == 200, (
            f"the invitee must be able to set a password: {claimed.status_code} {claimed.body}"
        )
        teammate: Final = signup_client.sign_in(teammate_email, STRONG_PASSWORD, source)
        assert teammate.user_id == invite.user_id

        key: Final = signup_client.generate_key(teammate.key, source)
        assert key.organization_id == customer.organization_id, "the invitee's keys must be bound to the inviting org"
        changed: Final = signup_client.change_password(teammate.key, source, STRONG_PASSWORD, "Another-Horse-7-Battery")
        assert changed.status_code == 200, (
            f"/user/password/change must work for an invitee: {changed.status_code} {changed.body}"
        )
