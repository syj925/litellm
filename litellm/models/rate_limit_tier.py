"""
Rate-limit tier table model.

Canonical definition for ``litellm_ratelimittiertable``: a named set of per-model request,
input-token, and output-token limits that every organization assigned to the tier shares.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, NonNegativeFloat, PositiveInt

from litellm.types.llms.base import LiteLLMPydanticObjectBase


class TierModelLimit(BaseModel):
    model_config = ConfigDict(frozen=True)

    rpm: PositiveInt | None = None
    itpm: PositiveInt | None = None
    otpm: PositiveInt | None = None

    def value_of(self, metric: Literal["rpm", "itpm", "otpm"]) -> int | None:
        return {"rpm": self.rpm, "itpm": self.itpm, "otpm": self.otpm}[metric]

    def capped_by(self, cap: "TierModelLimit | None") -> "TierModelLimit":
        if cap is None:
            return self
        return TierModelLimit(
            rpm=_lower(self.rpm, cap.rpm), itpm=_lower(self.itpm, cap.itpm), otpm=_lower(self.otpm, cap.otpm)
        )

    def exceeds(self, ceiling: "TierModelLimit") -> bool:
        pairs: Final = ((self.rpm, ceiling.rpm), (self.itpm, ceiling.itpm), (self.otpm, ceiling.otpm))
        return any(own is not None and top is not None and own > top for own, top in pairs)


def _lower(first: int | None, second: int | None) -> int | None:
    if first is None:
        return second
    if second is None:
        return first
    return min(first, second)


class LiteLLM_RateLimitTierTable(LiteLLMPydanticObjectBase):
    model_config = ConfigDict(protected_namespaces=(), frozen=True)

    tier_id: str
    tier_alias: str | None = None
    description: str | None = None
    model_limits: Mapping[str, TierModelLimit] = {}
    default_limits: TierModelLimit | None = None
    min_lifetime_spend: NonNegativeFloat | None = None
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str

    def limit_for(self, *model_names: str) -> TierModelLimit | None:
        listed: Final = (self.model_limits[name] for name in model_names if name in self.model_limits)
        return next(listed, self.default_limits)


class OrgTierLimits(BaseModel):
    """An organization's tier together with the per-model limits the organization lowered for itself."""

    model_config = ConfigDict(frozen=True, protected_namespaces=())

    tier: LiteLLM_RateLimitTierTable
    overrides: Mapping[str, TierModelLimit] = {}

    def limit_for(self, *model_names: str) -> TierModelLimit | None:
        tier_limit: Final = self.tier.limit_for(*model_names)
        if tier_limit is None:
            return None
        override: Final = next((self.overrides[name] for name in model_names if name in self.overrides), None)
        return tier_limit.capped_by(override)
