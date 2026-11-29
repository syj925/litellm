from typing import Annotated, Final, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

from litellm.models.channel_group import LiteLLM_ChannelGroupTable

CHANNEL_GROUP_ID_PATTERN: Final = r"^[a-z0-9][a-z0-9-]{0,62}$"

PriceRatio: TypeAlias = Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]
DiscountMultiplier: TypeAlias = Annotated[float, Field(gt=0, le=10, allow_inf_nan=False)]


class NewChannelGroupRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    group_id: str = Field(pattern=CHANNEL_GROUP_ID_PATTERN)
    display_name: str = Field(min_length=1)
    description: str | None = None
    price_ratio: PriceRatio = 1.0


class UpdateChannelGroupRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    group_id: str
    display_name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    price_ratio: PriceRatio | None = None


class DeleteChannelGroupRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    group_id: str


class ChannelGroupAdminView(LiteLLM_ChannelGroupTable):
    model_names: tuple[str, ...]
    deployment_count: int
    key_count: int
    price_mismatch_models: tuple[str, ...]


class ChannelGroupCatalogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    group_id: str
    display_name: str
    description: str | None
    price_ratio: float
    effective_multiplier: float
    model_names: tuple[str, ...]


class ChannelGroupCatalog(BaseModel):
    model_config = ConfigDict(frozen=True)

    organization_id: str | None
    discount_multiplier: float
    groups: tuple[ChannelGroupCatalogEntry, ...]


class OrganizationDiscountRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_id: str
    discount_multiplier: DiscountMultiplier


class OrganizationDiscountResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    organization_id: str
    discount_multiplier: float
