"""
Rate-limit tier repository for database operations on LiteLLM_RateLimitTierTable,
and for pointing an organization at a tier.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import chain
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Generic, Protocol, TypeAlias, TypeVar

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from litellm.models.organization import LiteLLM_OrganizationTable
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable, TierModelLimit
from litellm.repositories.base_repository import BaseRepository, is_unique_violation
from litellm.repositories.chunked_in import IN_LIST_CHUNK_SIZE
from litellm.repositories.organization_repository import OrganizationRepository
from litellm.repositories.prisma_protocols import TableActions
from litellm.repositories.table_repositories import PrismaTableRepository

if TYPE_CHECKING:
    from prisma import models as prisma_models

T_co: Final = TypeVar("T_co", covariant=True)


@dataclass(frozen=True, slots=True)
class Keep:
    pass


@dataclass(frozen=True, slots=True)
class SetTo(Generic[T_co]):
    value: T_co


Change: TypeAlias = Keep | SetTo[T_co]


@dataclass(frozen=True, slots=True)
class DuplicateTier:
    tier_id: str


@dataclass(frozen=True, slots=True)
class OrganizationNotFound:
    organization_id: str


@dataclass(frozen=True, slots=True)
class TierFields:
    tier_alias: str | None
    description: str | None
    model_limits: Mapping[str, TierModelLimit]
    default_limits: TierModelLimit | None
    min_lifetime_spend: float | None = None


@dataclass(frozen=True, slots=True)
class OrganizationTierView:
    organization_id: str
    tier_id: str | None
    overrides: Mapping[str, TierModelLimit]


@dataclass(frozen=True, slots=True)
class TierChanges:
    tier_alias: "Change[str | None]" = Keep()
    description: "Change[str | None]" = Keep()
    model_limits: "Change[Mapping[str, TierModelLimit]]" = Keep()
    default_limits: "Change[TierModelLimit | None]" = Keep()
    min_lifetime_spend: "Change[float | None]" = Keep()

    def columns(self) -> Mapping[str, object]:
        plain_changes: Final[tuple[tuple[str, Change[str | float | None]], ...]] = (
            ("tier_alias", self.tier_alias),
            ("description", self.description),
            ("min_lifetime_spend", self.min_lifetime_spend),
        )
        text_columns: Final = {column: change.value for column, change in plain_changes if isinstance(change, SetTo)}
        limits_column: Final = (
            {"model_limits": _model_limits_json(self.model_limits.value)}
            if isinstance(self.model_limits, SetTo)
            else {}
        )
        default_column: Final = (
            {"default_limits": _limit_json(self.default_limits.value)} if isinstance(self.default_limits, SetTo) else {}
        )
        return MappingProxyType({**text_columns, **limits_column, **default_column})


def _limit_json(limit: TierModelLimit | None) -> str | None:
    return None if limit is None else limit.model_dump_json(exclude_none=True)


def _model_limits_json(model_limits: Mapping[str, TierModelLimit]) -> str:
    return json.dumps({model: limit.model_dump(exclude_none=True) for model, limit in model_limits.items()})


class RateLimitTierStore(Protocol):
    async def list_all(self) -> tuple[LiteLLM_RateLimitTierTable, ...]: ...

    async def find_by_id(self, id_value: str) -> LiteLLM_RateLimitTierTable | None: ...

    async def create_tier(
        self, tier_id: str, fields: TierFields, created_by: str
    ) -> LiteLLM_RateLimitTierTable | DuplicateTier: ...

    async def update_tier(
        self, tier_id: str, changes: TierChanges, updated_by: str
    ) -> LiteLLM_RateLimitTierTable | None: ...

    async def delete_tier(self, tier_id: str) -> LiteLLM_RateLimitTierTable | None: ...

    async def assign_organization(self, organization_id: str, tier_id: str | None, updated_by: str) -> bool: ...

    async def organization_tier_view(self, organization_id: str) -> OrganizationTierView | OrganizationNotFound: ...

    async def organization_ids_on_tier(self, tier_id: str) -> tuple[str, ...]: ...

    async def organization_tier_views(self) -> tuple[OrganizationTierView, ...]: ...

    async def set_organization_overrides(
        self, organization_id: str, overrides: Mapping[str, TierModelLimit], updated_by: str
    ) -> bool: ...

    async def lifetime_spend(self, organization_ids: Sequence[str]) -> Mapping[str, float]: ...

    async def organization_aliases(self, organization_ids: Sequence[str]) -> Mapping[str, str]: ...


class _RateLimitTierTable(PrismaTableRepository["prisma_models.LiteLLM_RateLimitTierTable"]):
    table_name = "litellm_ratelimittiertable"


class _DailyOrganizationSpendTable(PrismaTableRepository["prisma_models.LiteLLM_DailyOrganizationSpend"]):
    table_name = "litellm_dailyorganizationspend"


class _SpendSum(BaseModel):
    model_config = ConfigDict(frozen=True)

    spend: float | None = None


class _OrganizationSpendRow(BaseModel):
    model_config = ConfigDict(frozen=True, populate_by_name=True)

    organization_id: str
    sum: _SpendSum = Field(alias="_sum")


_SPEND_ROWS: Final = TypeAdapter(tuple[_OrganizationSpendRow, ...])


def _tier_view(organization: LiteLLM_OrganizationTable) -> OrganizationTierView:
    return OrganizationTierView(
        organization_id=organization.organization_id or "",
        tier_id=organization.tier_id,
        overrides=organization.rate_limit_overrides or MappingProxyType({}),
    )


class RateLimitTierRepository(BaseRepository[LiteLLM_RateLimitTierTable]):
    def __init__(self, prisma_client: object) -> None:
        super().__init__(prisma_client)
        self._table: Final = _RateLimitTierTable(prisma_client)
        self._organizations: Final = OrganizationRepository(prisma_client)
        self._daily_spend: Final = _DailyOrganizationSpendTable(prisma_client)

    @property
    def table(self) -> TableActions["prisma_models.LiteLLM_RateLimitTierTable"]:
        return self._table.table

    @property
    def model_class(self) -> type[LiteLLM_RateLimitTierTable]:
        return LiteLLM_RateLimitTierTable

    async def list_all(self) -> tuple[LiteLLM_RateLimitTierTable, ...]:
        return tuple(await self.find_many(order={"tier_id": "asc"}))

    async def find_by_id(self, id_value: str, id_field: str = "tier_id") -> LiteLLM_RateLimitTierTable | None:
        return await super().find_by_id(id_value, id_field)

    async def create_tier(
        self, tier_id: str, fields: TierFields, created_by: str
    ) -> LiteLLM_RateLimitTierTable | DuplicateTier:
        try:
            return await self.create(
                {
                    "tier_id": tier_id,
                    "tier_alias": fields.tier_alias,
                    "description": fields.description,
                    "model_limits": _model_limits_json(fields.model_limits),
                    "default_limits": _limit_json(fields.default_limits),
                    "min_lifetime_spend": fields.min_lifetime_spend,
                    "created_by": created_by,
                    "updated_by": created_by,
                }
            )
        except Exception as exc:
            if is_unique_violation(exc):
                return DuplicateTier(tier_id=tier_id)
            raise

    async def update_tier(
        self, tier_id: str, changes: TierChanges, updated_by: str
    ) -> LiteLLM_RateLimitTierTable | None:
        return await self.update(tier_id, {**changes.columns(), "updated_by": updated_by}, id_field="tier_id")

    async def delete_tier(self, tier_id: str) -> LiteLLM_RateLimitTierTable | None:
        return await self.delete(tier_id, id_field="tier_id")

    async def assign_organization(self, organization_id: str, tier_id: str | None, updated_by: str) -> bool:
        updated: Final = await self._organizations.update(
            organization_id, {"tier_id": tier_id, "updated_by": updated_by}, id_field="organization_id"
        )
        return updated is not None

    async def organization_tier_view(self, organization_id: str) -> OrganizationTierView | OrganizationNotFound:
        organization: Final = await self._organizations.find_by_id(organization_id)
        return OrganizationNotFound(organization_id) if organization is None else _tier_view(organization)

    async def organization_tier_views(self) -> tuple[OrganizationTierView, ...]:
        return tuple(_tier_view(organization) for organization in await self._organizations.find_many())

    async def set_organization_overrides(
        self, organization_id: str, overrides: Mapping[str, TierModelLimit], updated_by: str
    ) -> bool:
        updated: Final = await self._organizations.update(
            organization_id,
            {"rate_limit_overrides": _model_limits_json(overrides), "updated_by": updated_by},
            id_field="organization_id",
        )
        return updated is not None

    async def lifetime_spend(self, organization_ids: Sequence[str]) -> Mapping[str, float]:
        unique: Final = tuple(dict.fromkeys(organization_ids))
        starts: Final = range(0, len(unique), IN_LIST_CHUNK_SIZE)
        chunks: Final = [await self._spend_of(unique[start : start + IN_LIST_CHUNK_SIZE]) for start in starts]
        return MappingProxyType({row.organization_id: row.sum.spend or 0.0 for row in chain.from_iterable(chunks)})

    async def _spend_of(self, organization_ids: tuple[str, ...]) -> tuple[_OrganizationSpendRow, ...]:
        rows: Final = await self._daily_spend.table.group_by(
            ["organization_id"],
            # bounded-ok: lifetime_spend hands this at most IN_LIST_CHUNK_SIZE ids per statement
            where={"organization_id": {"in": list(organization_ids)}},
            sum={"spend": True},
        )
        return _SPEND_ROWS.validate_python(rows)

    async def organization_ids_on_tier(self, tier_id: str) -> tuple[str, ...]:
        organizations: Final = await self._organizations.find_many(where={"tier_id": tier_id})
        return tuple(org.organization_id for org in organizations if org.organization_id is not None)

    async def organization_aliases(self, organization_ids: Sequence[str]) -> Mapping[str, str]:
        organizations: Final = await self._organizations.find_many_in("organization_id", organization_ids)
        return MappingProxyType(
            {org.organization_id: org.organization_alias or "" for org in organizations if org.organization_id}
        )
