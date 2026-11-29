from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Annotated, Final, Literal, TypeAlias

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    TypeAdapter,
    ValidationError,
)

from litellm._logging import verbose_proxy_logger
from litellm.litellm_core_utils.duration_parser import duration_in_seconds

DEFAULT_MAX_MEMBERS_PER_ORG: Final = 10
DEFAULT_MAX_INVITES_PER_ORG_PER_HOUR: Final = 20


def _parseable_duration(duration: str) -> str:
    _ = duration_in_seconds(duration)
    return duration


class SelfSignupOff(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    enabled: Literal[False] = False


class SelfSignupOn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: Literal[True]
    tier_id: str = Field(min_length=1)
    models: tuple[str, ...] = Field(min_length=1)
    max_budget: float = Field(ge=0)
    budget_duration: Annotated[str, AfterValidator(_parseable_duration)] | None = None
    max_attempts_per_source_per_hour: int = Field(default=5, ge=1)
    max_signups_per_hour: int = Field(default=30, ge=1)
    max_members_per_org: int = Field(default=DEFAULT_MAX_MEMBERS_PER_ORG, ge=1)
    max_invites_per_org_per_hour: int = Field(default=DEFAULT_MAX_INVITES_PER_ORG_PER_HOUR, ge=1)
    allow_insecure_http: bool = False


_BOOLEAN_STRINGS: Final = MappingProxyType({"true": True, "false": False})


_RAW_SETTINGS: Final = TypeAdapter[Mapping[str, object]](Mapping[str, object])


def _enabled_as_bool(raw: object) -> object:
    try:
        settings: Final = _RAW_SETTINGS.validate_python(raw)
    except ValidationError:
        return raw
    if "enabled" not in settings:
        return {**settings, "enabled": False}
    enabled: Final = settings.get("enabled")
    flag: Final = _BOOLEAN_STRINGS.get(enabled.strip().lower()) if isinstance(enabled, str) else None
    if flag is None:
        return raw
    return {**settings, "enabled": flag}


SelfSignupSettings: TypeAlias = Annotated[
    Annotated[SelfSignupOff | SelfSignupOn, Field(discriminator="enabled")], BeforeValidator(_enabled_as_bool)
]
SELF_SIGNUP_SETTINGS: Final = TypeAdapter[SelfSignupOff | SelfSignupOn](SelfSignupSettings)


@dataclass(frozen=True, slots=True)
class InvalidSelfSignup:
    pass


def read_self_signup_settings(
    general_settings: Mapping[str, object],
) -> SelfSignupOff | SelfSignupOn | InvalidSelfSignup:
    raw: Final = general_settings.get("self_signup")
    if raw is None:
        return SelfSignupOff()
    try:
        return SELF_SIGNUP_SETTINGS.validate_python(raw)
    except ValidationError as e:
        verbose_proxy_logger.error("general_settings.self_signup is invalid, so sign-up stays closed: %s", e)
        return InvalidSelfSignup()


def self_signup_enabled_in_config(general_settings: Mapping[str, object]) -> bool:
    return isinstance(read_self_signup_settings(general_settings), SelfSignupOn)


@dataclass(frozen=True, slots=True)
class InviteLimits:
    max_members_per_org: int
    max_invites_per_org_per_hour: int


def invite_limits(general_settings: Mapping[str, object]) -> InviteLimits:
    settings: Final = read_self_signup_settings(general_settings)
    if isinstance(settings, SelfSignupOn):
        return InviteLimits(
            max_members_per_org=settings.max_members_per_org,
            max_invites_per_org_per_hour=settings.max_invites_per_org_per_hour,
        )
    return InviteLimits(
        max_members_per_org=DEFAULT_MAX_MEMBERS_PER_ORG,
        max_invites_per_org_per_hour=DEFAULT_MAX_INVITES_PER_ORG_PER_HOUR,
    )


NormalizedEmail: TypeAlias = Annotated[EmailStr, Field(max_length=254), AfterValidator(str.lower)]


class SignupRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: NormalizedEmail
    password: str = Field(min_length=1, max_length=256)


InviteRole: TypeAlias = Literal["admin", "member", "viewer"]


class MemberInviteRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_id: str
    email: NormalizedEmail
    role: InviteRole


class MemberInviteResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    invitation_id: str
    expires_at: datetime
