"""Live e2e: public self sign-up, against a proxy booted from gateway/self_signup_ci_config.yml.

A stranger signs up through /onboarding/signup and gets a dashboard session for a new account that is the org admin
of its own organization, on the configured rate-limit tier. Everything that account then does stays inside that
organization: its keys are bound to it and limited by the tier, it cannot reach the proxy admin or other tenants,
and it brings teammates in through invitation links. Sources are simulated with X-Forwarded-For, which the proxy
trusts because trusted_proxy_ranges names the pytest host. The deployments are mock_response models, since none of
this depends on what a provider answers.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Final

import pytest
from e2e_http import assert_auth_denied
from e2e_metadata import Domain, Route, Subject, meta
from lifecycle import ResourceManager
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

PROXY_ADMIN_ID: Final = "default_user_id"
SOURCE_ATTEMPTS_PER_HOUR: Final = 5


@pytest.fixture
def tier_rpm(signup_client: SelfSignupClient) -> int:
    return signup_client.ensure_signup_tier()


@pytest.fixture
def customer(signup_client: SelfSignupClient, resources: ResourceManager, tier_rpm: int) -> SignedUp:
    account: Final = signup_client.signed_up(fresh_email("owner"), fresh_source())
    resources.defer(lambda: signup_client.delete_account((account.claims.user_id,), account.organization_id))
    return account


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

    @meta(Subject(domain=Domain.SPEND_BUDGETS, route=Route.CHAT_COMPLETIONS))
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
        source: Final = fresh_source()
        session: Final = customer.claims.key
        org: Final = customer.organization_id
        team_id: Final = signup_client.create_team(session, source, org)
        resources.defer(lambda: signup_client.delete_team(team_id))

        assert_auth_denied(
            signup_client.post_as(
                session,
                source,
                "/organization/member_add",
                OrgMemberAddBody(
                    organization_id=org, member=(OrgMemberAddEntry(user_id=PROXY_ADMIN_ID, role="org_admin"),)
                ),
            ),
            "adding the proxy admin to the customer's org",
        )
        invitation: Final = signup_client.post_as(
            session, source, "/invitation/new", InvitationNewBody(user_id=PROXY_ADMIN_ID)
        )
        assert invitation.status_code == 400, f"a reset link for the proxy admin must be refused: {invitation.body}"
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
        team_add: Final = signup_client.post_as(
            session,
            source,
            "/team/member_add",
            TeamMemberAddBody(team_id=team_id, member=(TeamMemberEntry(user_id=PROXY_ADMIN_ID, role="user"),)),
        )
        assert team_add.status_code == 403, (
            f"the proxy admin is outside the team's org: {team_add.status_code} {team_add.body}"
        )

        assert signup_client.organization_member_ids(org) == {customer.claims.user_id}, (
            "none of the refused calls may have added anyone to the customer's organization"
        )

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
