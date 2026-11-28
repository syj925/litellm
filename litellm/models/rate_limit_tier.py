"""
Rate-limit tier table model.

Canonical definition for ``litellm_ratelimittiertable``: a named set of per-model request,
input-token, and output-token limits that every organization assigned to the tier shares.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Final

from pydantic import BaseModel, ConfigDict, PositiveInt

from litellm.types.llms.base import LiteLLMPydanticObjectBase


class TierModelLimit(BaseModel):
    model_config = ConfigDict(frozen=True)

    rpm: PositiveInt | None = None
    itpm: PositiveInt | None = None
    otpm: PositiveInt | None = None


class LiteLLM_RateLimitTierTable(LiteLLMPydanticObjectBase):
    model_config = ConfigDict(protected_namespaces=(), frozen=True)

    tier_id: str
    tier_alias: str | None = None
    description: str | None = None
    model_limits: Mapping[str, TierModelLimit] = {}
    default_limits: TierModelLimit | None = None
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str

    def limit_for(self, *model_names: str) -> TierModelLimit | None:
        listed: Final = (self.model_limits[name] for name in model_names if name in self.model_limits)
        return next(listed, self.default_limits)
