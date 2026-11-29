import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated, Final, Literal, NoReturn, Protocol, TypeAlias

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from typing_extensions import assert_never

from litellm._logging import verbose_proxy_logger
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable
from litellm.proxy._types import LitellmUserRoles, ProxyErrorTypes, ProxyException
from litellm.proxy.auth.auth_utils import jwt_auth_enabled
from litellm.proxy.auth.ip_address_utils import IPAddressUtils
from litellm.proxy.auth.login_throttle import declared_proxy_ranges
from litellm.proxy.auth.login_utils import LoginResult, issue_ui_session_response, mint_password_session
from litellm.proxy.auth.password_policy import is_password_breached, validate_password_policy
from litellm.proxy.auth.signup_throttle import Refused, SignupThrottle, signup_counters
from litellm.proxy.common_utils.custom_openapi_spec import inline_request_body
from litellm.proxy.common_utils.timezone_utils import get_budget_reset_time
from litellm.proxy.utils import hash_password
from litellm.repositories.account_repository import (
    AccountRepository,
    AccountStore,
    EmailTaken,
    NewSelfSignupAccount,
    SelfSignupAccount,
)
from litellm.repositories.rate_limit_tier_repository import RateLimitTierRepository
from litellm.types.proxy.management_endpoints.signup import (
    InvalidSelfSignup,
    SelfSignupOff,
    SelfSignupOn,
    SignupRequest,
    read_self_signup_settings,
)

router: Final = APIRouter()

KILL_SWITCH_ENV: Final = "LITELLM_DISABLE_SELF_SIGNUP"
EMAIL_TAKEN_MESSAGE: Final = "An account with this email already exists. Sign in instead."

ClosedReason: TypeAlias = Literal[
    "off",
    "kill_switch",
    "invalid_config",
    "sso_configured",
    "jwt_auth_configured",
    "admin_only_ui",
    "no_trusted_proxy_ranges",
    "insecure_http",
    "no_database",
    "no_master_key",
]


@dataclass(frozen=True, slots=True)
class SignupOpen:
    settings: SelfSignupOn


@dataclass(frozen=True, slots=True)
class SignupClosed:
    reason: ClosedReason


def _configured_settings(general_settings: Mapping[str, object]) -> SelfSignupOn | SignupClosed:
    settings: Final = read_self_signup_settings(general_settings)
    match settings:
        case SelfSignupOn():
            return settings
        case SelfSignupOff():
            return SignupClosed(reason="off")
        case InvalidSelfSignup():
            return SignupClosed(reason="invalid_config")
        case _:
            assert_never(settings)


def _closed_reason(
    settings: SelfSignupOn,
    general_settings: Mapping[str, object],
    env: Mapping[str, str],
    request: Request,
    sso_configured: bool,
    has_db: bool,
    has_master_key: bool,
) -> ClosedReason | None:
    if env.get(KILL_SWITCH_ENV, "").strip().lower() == "true":
        return "kill_switch"
    if sso_configured:
        return "sso_configured"
    if jwt_auth_enabled(general_settings):
        return "jwt_auth_configured"
    if general_settings.get("ui_access_mode") == "admin_only":
        return "admin_only_ui"
    if declared_proxy_ranges(general_settings) is None:
        return "no_trusted_proxy_ranges"
    if not settings.allow_insecure_http and not IPAddressUtils.is_request_https(request, general_settings):
        return "insecure_http"
    if not has_db:
        return "no_database"
    if not has_master_key:
        return "no_master_key"
    return None


def signup_availability(
    general_settings: Mapping[str, object],
    env: Mapping[str, str],
    request: Request,
    sso_configured: bool,
    has_db: bool,
    has_master_key: bool,
) -> SignupOpen | SignupClosed:
    configured: Final = _configured_settings(general_settings)
    if isinstance(configured, SignupClosed):
        return configured
    reason: Final = _closed_reason(configured, general_settings, env, request, sso_configured, has_db, has_master_key)
    return SignupOpen(settings=configured) if reason is None else SignupClosed(reason=reason)


def self_signup_startup_warnings(general_settings: Mapping[str, object], env: Mapping[str, str]) -> tuple[str, ...]:
    if not isinstance(read_self_signup_settings(general_settings), SelfSignupOn):
        return ()
    env_login_warning: Final = (
        "Self sign-up is enabled while the env admin login is still on. Set "
        "general_settings.disable_env_credential_login: true once a proxy admin account can sign in."
    )
    master_key_password_warning: Final = (
        "Self sign-up is enabled and UI_PASSWORD is unset, so the env admin password is the master key. "
        "Set UI_PASSWORD to a separate strong password."
    )
    return tuple(
        warning
        for warning, applies in (
            (env_login_warning, general_settings.get("disable_env_credential_login") is not True),
            (master_key_password_warning, not env.get("UI_PASSWORD")),
        )
        if applies
    )


class TierLookup(Protocol):
    async def find_by_id(self, id_value: str) -> LiteLLM_RateLimitTierTable | None: ...


class SessionIssuer(Protocol):
    async def __call__(
        self,
        user_id: str,
        user_email: str | None,
        user_role: str,
        organization_id: str | None,
        password_reset_required: bool,
    ) -> LoginResult: ...


@dataclass(frozen=True, slots=True)
class SignedUp:
    login: LoginResult


@dataclass(frozen=True, slots=True)
class WeakPassword:
    message: str


@dataclass(frozen=True, slots=True)
class SourceThrottled:
    retry_after: int


@dataclass(frozen=True, slots=True)
class GlobalThrottled:
    retry_after: int


@dataclass(frozen=True, slots=True)
class TierMissing:
    tier_id: str


@dataclass(frozen=True, slots=True)
class BreachedPassword:
    pass


@dataclass(frozen=True, slots=True)
class SessionFailed:
    pass


SignupOutcome: TypeAlias = (
    SignedUp
    | WeakPassword
    | SourceThrottled
    | GlobalThrottled
    | TierMissing
    | EmailTaken
    | BreachedPassword
    | SessionFailed
)


@dataclass(frozen=True, slots=True)
class SignupService:
    store: AccountStore
    throttle: SignupThrottle
    password_policy: Callable[[str], str | None]
    breach_check: Callable[[str], Awaitable[bool]]
    hasher: Callable[[str], Awaitable[str]]
    tiers: TierLookup
    session: SessionIssuer
    clock: Callable[[], datetime]

    async def signup(self, req: SignupRequest, settings: SelfSignupOn) -> SignupOutcome:
        violation: Final = self.password_policy(req.password)
        if violation is not None:
            return WeakPassword(message=violation)
        source: Final = await self.throttle.admit_source()
        if isinstance(source, Refused):
            return SourceThrottled(retry_after=source.retry_after)
        if await self.tiers.find_by_id(settings.tier_id) is None:
            verbose_proxy_logger.error(
                "Sign-up refused: general_settings.self_signup.tier_id %r does not exist", settings.tier_id
            )
            return TierMissing(tier_id=settings.tier_id)
        if await self.store.email_exists(req.email):
            return EmailTaken()
        admitted: Final = await self.throttle.admit_global()
        if isinstance(admitted, Refused):
            return GlobalThrottled(retry_after=admitted.retry_after)
        if await self.breach_check(req.password):
            return BreachedPassword()
        return await self._create(req, settings, await self.hasher(req.password))

    async def _create(self, req: SignupRequest, settings: SelfSignupOn, password_hash: str) -> SignupOutcome:
        created: Final = await self.store.create_self_signup_account(
            NewSelfSignupAccount(
                email=req.email,
                password_hash=password_hash,
                tier_id=settings.tier_id,
                models=settings.models,
                max_budget=settings.max_budget,
                budget_duration=settings.budget_duration,
                budget_reset_at=(
                    None if settings.budget_duration is None else get_budget_reset_time(settings.budget_duration)
                ),
                now=self.clock(),
            )
        )
        match created:
            case EmailTaken():
                return created
            case SelfSignupAccount(user_id=user_id, organization_id=organization_id):
                return await self._issue(user_id, req.email, organization_id)
            case _:
                assert_never(created)

    async def _issue(self, user_id: str, email: str, organization_id: str) -> SignedUp | SessionFailed:
        try:
            login: Final = await self.session(
                user_id=user_id,
                user_email=email,
                user_role=LitellmUserRoles.INTERNAL_USER.value,
                organization_id=organization_id,
                password_reset_required=False,
            )
        except Exception as e:  # noqa: BLE001  # the account already exists, so any minting failure becomes a sign-in prompt
            verbose_proxy_logger.exception("Sign-up created user %s but could not mint its session: %s", user_id, e)
            return SessionFailed()
        return SignedUp(login=login)


def _too_many(message: str, retry_after: int) -> ProxyException:
    return ProxyException(
        message=message,
        type=ProxyErrorTypes.auth_error,
        param=None,
        code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(retry_after)},
    )


def _error(message: str, error_type: ProxyErrorTypes, code: int, param: str | None = None) -> ProxyException:
    return ProxyException(message=message, type=error_type, param=param, code=code)


def signup_outcome_response(outcome: SignupOutcome, issue: Callable[[LoginResult], JSONResponse]) -> JSONResponse:
    match outcome:
        case SignedUp(login=login):
            return issue(login)
        case WeakPassword(message=message):
            raise _error(message, ProxyErrorTypes.validation_error, status.HTTP_400_BAD_REQUEST, "password")
        case SourceThrottled(retry_after=retry_after):
            raise _too_many("Too many sign-up attempts. Try again later.", retry_after)
        case GlobalThrottled(retry_after=retry_after):
            raise _too_many("Sign-ups are paused. Try again later.", retry_after)
        case TierMissing():
            raise _error(
                "Sign-up is temporarily unavailable.",
                ProxyErrorTypes.internal_server_error,
                status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        case EmailTaken():
            raise _error(EMAIL_TAKEN_MESSAGE, ProxyErrorTypes.bad_request_error, status.HTTP_409_CONFLICT, "email")
        case BreachedPassword():
            raise _error(
                "This password appears in known data breaches and cannot be used. Please choose a different password.",
                ProxyErrorTypes.validation_error,
                status.HTTP_400_BAD_REQUEST,
                "password",
            )
        case SessionFailed():
            raise _error(
                "Your account was created. Sign in to continue.",
                ProxyErrorTypes.internal_server_error,
                status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        case _:
            assert_never(outcome)


def raise_signup_closed(closed: SignupClosed) -> NoReturn:
    match closed.reason:
        case "insecure_http":
            raise _error("Sign-up requires HTTPS", ProxyErrorTypes.auth_error, status.HTTP_403_FORBIDDEN)
        case (
            "off"
            | "kill_switch"
            | "invalid_config"
            | "sso_configured"
            | "jwt_auth_configured"
            | "admin_only_ui"
            | "no_trusted_proxy_ranges"
            | "no_database"
            | "no_master_key"
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
        case _:
            assert_never(closed.reason)


def password_policy_violation(password: str, general_settings: Mapping[str, object]) -> str | None:
    try:
        validate_password_policy(password, general_settings)
    except ProxyException as e:
        return e.message
    return None


@dataclass(frozen=True, slots=True)
class SignupWiring:
    general_settings: Mapping[str, object]
    env: Mapping[str, str]
    sso_configured: bool
    has_db: bool
    master_key: str | None
    premium_user: bool
    service_for: Callable[[Request, SelfSignupOn], SignupService]


def get_signup_wiring() -> SignupWiring:
    from litellm.proxy.auth.auth_utils import has_user_setup_sso
    from litellm.proxy.proxy_server import (
        general_settings_view,
        master_key,
        premium_user,
        prisma_client,
        redis_usage_cache,
    )

    general_settings: Final = general_settings_view()

    def service_for(request: Request, settings: SelfSignupOn) -> SignupService:
        return SignupService(
            store=AccountRepository(prisma_client),
            throttle=SignupThrottle.from_request(
                request, general_settings, signup_counters(redis_usage_cache), settings
            ),
            password_policy=lambda password: password_policy_violation(password, general_settings),
            breach_check=lambda password: is_password_breached(password, general_settings),
            hasher=lambda password: asyncio.to_thread(hash_password, password),
            tiers=RateLimitTierRepository(prisma_client),
            session=mint_password_session,
            clock=lambda: datetime.now(timezone.utc),
        )

    return SignupWiring(
        general_settings=general_settings,
        env=os.environ,
        sso_configured=has_user_setup_sso(),
        has_db=prisma_client is not None,
        master_key=master_key,
        premium_user=premium_user,
        service_for=service_for,
    )


def _parse_signup_request(body: bytes) -> SignupRequest:
    try:
        return SignupRequest.model_validate_json(body)
    except ValidationError as e:
        raise RequestValidationError(e.errors(include_url=False, include_input=False)) from e


@router.post(
    "/onboarding/signup",
    include_in_schema=False,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": inline_request_body(SignupRequest, {"email": "you@example.com", "password": "<password>"})
    },
)
async def onboarding_signup(
    request: Request, wiring: Annotated[SignupWiring, Depends(get_signup_wiring)]
) -> JSONResponse:
    availability: Final = signup_availability(
        wiring.general_settings,
        wiring.env,
        request,
        sso_configured=wiring.sso_configured,
        has_db=wiring.has_db,
        has_master_key=wiring.master_key is not None,
    )
    match availability, wiring.master_key:
        case SignupClosed() as closed, _:
            raise_signup_closed(closed)
        case SignupOpen(), None:
            raise_signup_closed(SignupClosed(reason="no_master_key"))
        case SignupOpen(settings=settings), str(master_key):
            req: Final = _parse_signup_request(await request.body())
            outcome: Final = await wiring.service_for(request, settings).signup(req, settings)
            return signup_outcome_response(
                outcome,
                lambda login: issue_ui_session_response(
                    login,
                    request,
                    wiring.general_settings,
                    wiring.premium_user,
                    master_key,
                    status.HTTP_201_CREATED,
                ),
            )
