from collections.abc import Mapping
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat

from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable, TierModelLimit
from litellm.proxy.hooks.org_tier_rate_limits import TierMetric

TIER_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"


class NewRateLimitTierRequest(BaseModel):
    model_config = ConfigDict(frozen=True, protected_namespaces=())

    tier_id: str = Field(pattern=TIER_ID_PATTERN)
    tier_alias: str | None = None
    description: str | None = None
    model_limits: Mapping[str, TierModelLimit] = Field(default_factory=lambda: {})
    default_limits: TierModelLimit | None = None
    min_lifetime_spend: NonNegativeFloat | None = None


class UpdateRateLimitTierRequest(BaseModel):
    model_config = ConfigDict(frozen=True, protected_namespaces=())

    tier_id: str
    tier_alias: str | None = None
    description: str | None = None
    model_limits: Mapping[str, TierModelLimit] | None = None
    default_limits: TierModelLimit | None = None
    min_lifetime_spend: NonNegativeFloat | None = None


class DeleteRateLimitTierRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    tier_id: str


class AssignRateLimitTierRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    organization_id: str
    tier_id: str | None


class TierMetricUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: TierMetric
    limit: int
    tier_limit: int | None
    peak_utilization_bps: int
    peak_used: int


class ModelTierUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str
    uses_default_limits: bool
    metrics: tuple[TierMetricUsage, ...]


class NextTier(BaseModel):
    model_config = ConfigDict(frozen=True)

    tier_id: str
    tier_alias: str | None
    min_lifetime_spend: float


class OrganizationTierUsageResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    organization_id: str
    tier: LiteLLM_RateLimitTierTable | None
    models: tuple[ModelTierUsage, ...]
    lifetime_spend: float
    next_tier: NextTier | None
    can_edit_limits: bool


class SetOrganizationModelLimitsRequest(BaseModel):
    model_config = ConfigDict(frozen=True, protected_namespaces=())

    organization_id: str
    model: str = Field(min_length=1)
    limits: TierModelLimit | None


class CallerOrganization(BaseModel):
    model_config = ConfigDict(frozen=True)

    organization_id: str
    organization_alias: str | None
    can_edit_limits: bool


class RunTierAutoUpgradesRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    dry_run: bool = False
