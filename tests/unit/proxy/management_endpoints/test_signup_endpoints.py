import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Final

import httpx2
import jwt
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict

from litellm.caching.in_memory_cache import InMemoryCache
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable
from litellm.proxy._types import ProxyException
from litellm.proxy.auth.login_utils import LoginResult
from litellm.proxy.auth.signup_throttle import FixedWindowCounter, SignupCounters, SignupThrottle
from litellm.proxy.management_endpoints.signup_endpoints import (
    ClosedReason,
    SignupClosed,
    SignupOpen,
    SignupService,
    SignupWiring,
    get_signup_wiring,
    password_policy_violation,
    router,
    self_signup_startup_warnings,
    signup_availability,
)
from litellm.proxy.proxy_server import openai_exception_handler
from litellm.proxy.utils import hash_password, verify_password
from litellm.repositories.account_repository import (
    EmailTaken,
    NewOrgInvite,
    NewSelfSignupAccount,
    OrgFull,
    OrgInviteCreated,
    SelfSignupAccount,
)
from litellm.types.proxy.management_endpoints.signup import SelfSignupOn

MASTER_KEY: Final = "sk-master-key-for-the-signup-endpoint-tests"
STRONG_PASSWORD: Final = "Correct-Horse-9-Battery"
NOW: Final = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
PROXY_PEER: Final = ("10.0.0.2", 50000)


SIGNUP_ON: Final[Mapping[str, object]] = {"enabled": True, "tier_id": "free", "models": ["gpt-mini"], "max_budget": 0.5}


def _general_settings(signup: Mapping[str, object] = SIGNUP_ON) -> Mapping[str, object]:
    return {"trusted_proxy_ranges": ["10.0.0.0/8"], "self_signup": signup}


@dataclass
class FakeStore:
    existing_emails: tuple[str, ...] = ()
    race_lost: bool = False
    lookups: tuple[str, ...] = ()
    created: tuple[NewSelfSignupAccount, ...] = ()

    async def email_exists(self, email: str) -> bool:
        self.lookups = (*self.lookups, email)
        return email.lower() in (existing.lower() for existing in self.existing_emails)

    async def create_self_signup_account(self, account: NewSelfSignupAccount) -> SelfSignupAccount | EmailTaken:
        if self.race_lost:
            return EmailTaken()
        self.created = (*self.created, account)
        return SelfSignupAccount(user_id=f"user-{len(self.created)}", organization_id=f"org-{len(self.created)}")

    async def create_org_invite(self, invite: NewOrgInvite) -> OrgInviteCreated | EmailTaken | OrgFull:
        raise AssertionError("sign-up never invites")


@dataclass
class FakeTiers:
    exists: bool = True

    async def find_by_id(self, id_value: str) -> LiteLLM_RateLimitTierTable | None:
        if not self.exists:
            return None
        return LiteLLM_RateLimitTierTable(
            tier_id=id_value, created_at=NOW, created_by="admin", updated_at=NOW, updated_by="admin"
        )


@dataclass
class FakeSession:
    fail: bool = False
    issued: tuple[tuple[str, str | None, str, str | None, bool], ...] = ()

    async def __call__(
        self,
        user_id: str,
        user_email: str | None,
        user_role: str,
        organization_id: str | None,
        password_reset_required: bool,
    ) -> LoginResult:
        if self.fail:
            raise RuntimeError("key generation failed")
        self.issued = (*self.issued, (user_id, user_email, user_role, organization_id, password_reset_required))
        return LoginResult(user_id=user_id, key="sk-session", user_email=user_email, user_role=user_role)


@dataclass
class Harness:
    store: FakeStore = field(default_factory=FakeStore)
    tiers: FakeTiers = field(default_factory=FakeTiers)
    session: FakeSession = field(default_factory=FakeSession)
    breached: bool = False
    hashed: tuple[str, ...] = ()
    breach_checked: tuple[str, ...] = ()
    counters: SignupCounters = field(
        default_factory=lambda: SignupCounters(
            sources=FixedWindowCounter(redis_cache=None, local=InMemoryCache()),
            accounts=FixedWindowCounter(redis_cache=None, local=InMemoryCache()),
        )
    )

    async def _hash(self, password: str) -> str:
        self.hashed = (*self.hashed, password)
        return await asyncio.to_thread(hash_password, password)

    async def _breach_check(self, password: str) -> bool:
        self.breach_checked = (*self.breach_checked, password)
        return self.breached

    def wiring(
        self,
        general_settings: Mapping[str, object],
        env: Mapping[str, str] | None = None,
        sso_configured: bool = False,
        has_db: bool = True,
        master_key: str | None = MASTER_KEY,
    ) -> SignupWiring:
        def service_for(request: Request, settings: SelfSignupOn) -> SignupService:
            return SignupService(
                store=self.store,
                throttle=SignupThrottle.from_request(request, general_settings, self.counters, settings),
                password_policy=lambda password: password_policy_violation(password, general_settings),
                breach_check=self._breach_check,
                hasher=self._hash,
                tiers=self.tiers,
                session=self.session,
                clock=lambda: NOW,
            )

        return SignupWiring(
            general_settings=general_settings,
            env=env if env is not None else {},
            sso_configured=sso_configured,
            has_db=has_db,
            master_key=master_key,
            premium_user=False,
            service_for=service_for,
        )

    def client(self, wiring: SignupWiring, base_url: str = "https://proxy.test") -> TestClient:
        app: Final = FastAPI()
        app.include_router(router)
        _ = app.exception_handler(ProxyException)(openai_exception_handler)
        app.dependency_overrides[get_signup_wiring] = lambda: wiring
        return TestClient(app, base_url=base_url, client=PROXY_PEER)


def _post(
    client: TestClient, email: str, source: str = "203.0.113.7", password: str = STRONG_PASSWORD
) -> httpx2.Response:
    return client.post(
        "/onboarding/signup", json={"email": email, "password": password}, headers={"x-forwarded-for": source}
    )


class _Error(BaseModel):
    model_config = ConfigDict(frozen=True)

    message: str


class _ErrorBody(BaseModel):
    model_config = ConfigDict(frozen=True)

    error: _Error


class _SignupBody(BaseModel):
    model_config = ConfigDict(frozen=True)

    redirect_url: str
    token: str


class _Claims(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    key: str
    exp: int


def _message(response: httpx2.Response) -> str:
    return _ErrorBody.model_validate_json(response.content).error.message


@pytest.fixture(autouse=True)
def no_public_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PROXY_BASE_URL", raising=False)


def _request(scheme: str) -> Request:
    return Request(
        {
            "type": "http",
            "scheme": scheme,
            "server": ("proxy.test", 443 if scheme == "https" else 80),
            "path": "/onboarding/signup",
            "root_path": "",
            "headers": [],
            "query_string": b"",
            "client": ("203.0.113.7", 5555),
        }
    )


@pytest.mark.parametrize(
    ("general_settings", "env", "sso_configured", "has_db", "has_master_key", "scheme", "reason"),
    [
        pytest.param({"trusted_proxy_ranges": []}, {}, False, True, True, "https", "off", id="absent"),
        pytest.param(
            {"trusted_proxy_ranges": [], "self_signup": {"enabled": False}}, {}, False, True, True, "https", "off"
        ),
        pytest.param(
            _general_settings(),
            {"LITELLM_DISABLE_SELF_SIGNUP": "true"},
            False,
            True,
            True,
            "https",
            "kill_switch",
        ),
        pytest.param(
            {"trusted_proxy_ranges": [], "self_signup": {"enabled": True, "tier_id": "free", "max_budget": 0}},
            {},
            False,
            True,
            True,
            "https",
            "invalid_config",
            id="enabled_without_models",
        ),
        pytest.param(
            _general_settings({**SIGNUP_ON, "budget_duration": "every so often"}),
            {},
            False,
            True,
            True,
            "https",
            "invalid_config",
            id="unparseable_budget_duration",
        ),
        pytest.param(_general_settings(), {}, True, True, True, "https", "sso_configured"),
        pytest.param(
            {**_general_settings(), "enable_jwt_auth": True}, {}, False, True, True, "https", "jwt_auth_configured"
        ),
        pytest.param(
            {**_general_settings(), "ui_access_mode": "admin_only"}, {}, False, True, True, "https", "admin_only_ui"
        ),
        pytest.param({"self_signup": SIGNUP_ON}, {}, False, True, True, "https", "no_trusted_proxy_ranges"),
        pytest.param(_general_settings(), {}, False, True, True, "http", "insecure_http"),
        pytest.param(_general_settings(), {}, False, False, True, "https", "no_database"),
        pytest.param(_general_settings(), {}, False, True, False, "https", "no_master_key"),
    ],
)
def test_availability_is_closed_with_the_reason_for_each_missing_precondition(
    general_settings: Mapping[str, object],
    env: Mapping[str, str],
    sso_configured: bool,
    has_db: bool,
    has_master_key: bool,
    scheme: str,
    reason: ClosedReason,
) -> None:
    availability: Final = signup_availability(
        general_settings, env, _request(scheme), sso_configured, has_db, has_master_key
    )

    assert availability == SignupClosed(reason=reason)


def test_availability_is_open_over_http_only_with_the_explicit_opt_in() -> None:
    availability: Final = signup_availability(
        _general_settings({**SIGNUP_ON, "allow_insecure_http": True}), {}, _request("http"), False, True, True
    )

    assert isinstance(availability, SignupOpen)
    assert availability.settings.tier_id == "free"
    assert availability.settings.allow_insecure_http is True


@pytest.mark.parametrize(
    ("general_settings", "env", "sso_configured", "has_db", "master_key", "base_url", "status_code"),
    [
        pytest.param({"trusted_proxy_ranges": []}, {}, False, True, MASTER_KEY, "https://proxy.test", 404, id="off"),
        pytest.param(
            _general_settings(),
            {"LITELLM_DISABLE_SELF_SIGNUP": "true"},
            False,
            True,
            MASTER_KEY,
            "https://proxy.test",
            404,
            id="kill_switch",
        ),
        pytest.param(_general_settings(), {}, True, True, MASTER_KEY, "https://proxy.test", 404, id="sso"),
        pytest.param(
            {"self_signup": SIGNUP_ON},
            {},
            False,
            True,
            MASTER_KEY,
            "https://proxy.test",
            404,
            id="no_trusted_proxy_ranges",
        ),
        pytest.param(_general_settings(), {}, False, False, MASTER_KEY, "https://proxy.test", 404, id="no_db"),
        pytest.param(_general_settings(), {}, False, True, None, "https://proxy.test", 404, id="no_master_key"),
        pytest.param(_general_settings(), {}, False, True, MASTER_KEY, "http://proxy.test", 403, id="insecure_http"),
    ],
)
def test_a_closed_endpoint_hides_itself_except_for_plain_http_and_writes_nothing(
    general_settings: Mapping[str, object],
    env: Mapping[str, str],
    sso_configured: bool,
    has_db: bool,
    master_key: str | None,
    base_url: str,
    status_code: int,
) -> None:
    harness: Final = Harness()
    wiring: Final = harness.wiring(general_settings, env, sso_configured, has_db, master_key)

    response: Final = _post(harness.client(wiring, base_url), "ada@example.com")

    assert response.status_code == status_code
    if status_code == 404:
        assert response.json() == {"detail": "Not Found"}
    else:
        assert _message(response) == "Sign-up requires HTTPS"
    assert harness.store.lookups == ()
    assert harness.store.created == ()


def test_a_successful_signup_creates_one_org_admin_account_and_a_bound_session() -> None:
    harness: Final = Harness()
    client: Final = harness.client(harness.wiring(_general_settings({**SIGNUP_ON, "budget_duration": "30d"})))

    response: Final = _post(client, "Ada@Example.com")

    assert response.status_code == 201
    (account,) = harness.store.created
    assert account.email == "ada@example.com"
    assert verify_password(STRONG_PASSWORD, account.password_hash) is True
    assert (account.tier_id, account.models, account.max_budget) == ("free", ("gpt-mini",), 0.5)
    assert account.budget_duration == "30d"
    assert account.budget_reset_at is not None and account.budget_reset_at > account.now
    assert harness.session.issued == (("user-1", "ada@example.com", "internal_user", "org-1", False),)
    body: Final = _SignupBody.model_validate_json(response.content)
    claims: Final = _Claims.model_validate(jwt.decode(body.token, MASTER_KEY, algorithms=["HS256"]))
    assert (claims.user_id, claims.key) == ("user-1", "sk-session")
    assert claims.exp > NOW.timestamp()
    assert body.redirect_url.endswith("/ui?login=success")
    assert response.cookies.get("token") == body.token


def test_a_case_variant_duplicate_is_refused_before_any_hashing_or_breach_lookup() -> None:
    harness: Final = Harness(store=FakeStore(existing_emails=("ADA@example.com",)))

    response: Final = _post(harness.client(harness.wiring(_general_settings())), "ada@Example.com")

    assert response.status_code == 409
    assert _message(response) == "An account with this email already exists. Sign in instead."
    assert harness.hashed == ()
    assert harness.breach_checked == ()
    assert harness.store.created == ()


def test_losing_the_creation_race_is_the_same_conflict() -> None:
    harness: Final = Harness(store=FakeStore(race_lost=True))

    response: Final = _post(harness.client(harness.wiring(_general_settings())), "ada@example.com")

    assert response.status_code == 409
    assert _message(response) == "An account with this email already exists. Sign in instead."
    assert harness.session.issued == ()


def test_a_weak_password_is_refused_without_spending_the_source_quota() -> None:
    harness: Final = Harness()
    client: Final = harness.client(
        harness.wiring(_general_settings({**SIGNUP_ON, "max_attempts_per_source_per_hour": 1}))
    )

    weak: Final = _post(client, "ada@example.com", password="short")
    strong: Final = _post(client, "ada@example.com")

    assert weak.status_code == 400
    assert _message(weak).startswith("Password does not meet the required policy")
    assert strong.status_code == 201


def test_the_sixth_attempt_from_one_source_is_throttled_before_hashing_while_others_pass() -> None:
    harness: Final = Harness(store=FakeStore(existing_emails=("taken@example.com",)))
    client: Final = harness.client(harness.wiring(_general_settings()))

    conflicts: Final = [_post(client, "taken@example.com").status_code for _ in range(5)]
    throttled: Final = _post(client, "new@example.com")
    other_source: Final = _post(client, "new@example.com", source="198.51.100.1")

    assert conflicts == [409] * 5
    assert throttled.status_code == 429
    assert _message(throttled) == "Too many sign-up attempts. Try again later."
    assert int(throttled.headers["Retry-After"]) > 0
    assert harness.hashed == (STRONG_PASSWORD,)
    assert other_source.status_code == 201


def test_the_global_cap_refuses_across_sources_and_ignores_refused_sources() -> None:
    harness: Final = Harness()
    client: Final = harness.client(
        harness.wiring(
            _general_settings({**SIGNUP_ON, "max_attempts_per_source_per_hour": 1, "max_signups_per_hour": 2})
        )
    )

    first: Final = _post(client, "a@example.com", source="203.0.113.1")
    refused_source: Final = _post(client, "b@example.com", source="203.0.113.1")
    second: Final = _post(client, "c@example.com", source="203.0.113.2")
    paused: Final = _post(client, "d@example.com", source="203.0.113.3")

    assert (first.status_code, refused_source.status_code, second.status_code) == (201, 429, 201)
    assert paused.status_code == 429
    assert _message(paused) == "Sign-ups are paused. Try again later."
    assert int(paused.headers["Retry-After"]) > 0
    assert [account.email for account in harness.store.created] == ["a@example.com", "c@example.com"]


def test_a_missing_tier_is_unavailable_and_writes_nothing() -> None:
    harness: Final = Harness(tiers=FakeTiers(exists=False))

    response: Final = _post(harness.client(harness.wiring(_general_settings())), "ada@example.com")

    assert response.status_code == 503
    assert _message(response) == "Sign-up is temporarily unavailable."
    assert harness.store.created == ()
    assert harness.hashed == ()


def test_a_breached_password_is_refused_before_hashing() -> None:
    harness: Final = Harness(breached=True)

    response: Final = _post(harness.client(harness.wiring(_general_settings())), "ada@example.com")

    assert response.status_code == 400
    assert "known data breaches" in _message(response)
    assert harness.hashed == ()
    assert harness.store.created == ()


def test_a_session_failure_keeps_the_account_and_asks_to_sign_in() -> None:
    harness: Final = Harness(session=FakeSession(fail=True))

    response: Final = _post(harness.client(harness.wiring(_general_settings())), "ada@example.com")

    assert response.status_code == 500
    assert _message(response) == "Your account was created. Sign in to continue."
    assert len(harness.store.created) == 1


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"email": "ada@example.com", "password": STRONG_PASSWORD, "user_role": "proxy_admin"}, id="role"),
        pytest.param({"email": "ada@example.com\r\nBcc: x@example.com", "password": STRONG_PASSWORD}, id="crlf"),
    ],
)
def test_a_malformed_body_is_unprocessable_and_writes_nothing(body: Mapping[str, object]) -> None:
    harness: Final = Harness()
    client: Final = harness.client(harness.wiring(_general_settings()))

    response: Final = client.post("/onboarding/signup", json=body, headers={"x-forwarded-for": "203.0.113.7"})

    assert response.status_code == 422
    assert harness.store.lookups == ()
    assert harness.store.created == ()


@pytest.mark.parametrize(
    ("general_settings", "env", "warned_settings"),
    [
        pytest.param(_general_settings(), {}, ("disable_env_credential_login", "UI_PASSWORD"), id="both_risks"),
        pytest.param(
            {**_general_settings(), "disable_env_credential_login": True}, {}, ("UI_PASSWORD",), id="ui_password_unset"
        ),
        pytest.param(
            _general_settings(), {"UI_PASSWORD": "pw"}, ("disable_env_credential_login",), id="env_login_still_on"
        ),
        pytest.param(
            {**_general_settings(), "disable_env_credential_login": True}, {"UI_PASSWORD": "pw"}, (), id="hardened"
        ),
        pytest.param({"trusted_proxy_ranges": []}, {}, (), id="signup_off"),
    ],
)
def test_startup_warns_about_the_env_admin_login_only_while_signup_is_enabled(
    general_settings: Mapping[str, object], env: Mapping[str, str], warned_settings: tuple[str, ...]
) -> None:
    warnings: Final = self_signup_startup_warnings(general_settings, env)

    assert len(warnings) == len(warned_settings)
    assert all(setting in warning for warning, setting in zip(warnings, warned_settings, strict=True))
