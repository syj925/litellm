"""
Channel group repository for database operations on LiteLLM_ChannelGroupTable, the keys that point at a group,
and the organization discount every key in an organization is billed at.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol

from litellm.models.channel_group import LiteLLM_ChannelGroupTable
from litellm.models.organization import LiteLLM_OrganizationTable
from litellm.repositories.base_repository import BaseRepository, is_unique_violation
from litellm.repositories.organization_repository import OrganizationRepository
from litellm.repositories.prisma_protocols import TableActions
from litellm.repositories.rate_limit_tier_repository import Change, Keep, OrganizationNotFound, SetTo
from litellm.repositories.table_repositories import PrismaTableRepository

if TYPE_CHECKING:
    from prisma import models as prisma_models

__all__ = [
    "BUILTIN_CHANNEL_GROUPS",
    "BuiltinSeeder",
    "ChannelGroupChanges",
    "ChannelGroupFields",
    "ChannelGroupRepository",
    "ChannelGroupStore",
    "DuplicateGroup",
    "Keep",
    "OrganizationNotFound",
    "SetTo",
]


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    group_id: str


@dataclass(frozen=True, slots=True)
class ChannelGroupFields:
    display_name: str
    description: str | None
    price_ratio: float


@dataclass(frozen=True, slots=True)
class BuiltinChannelGroup:
    group_id: str
    display_name: str
    description: str


BUILTIN_CHANNEL_GROUPS: Final = (
    BuiltinChannelGroup("claude-official", "Claude 官转", "Direct Anthropic API"),
    BuiltinChannelGroup("aws-bedrock", "AWS Bedrock", "Claude on AWS Bedrock"),
)


@dataclass(frozen=True, slots=True)
class ChannelGroupChanges:
    display_name: "Change[str]" = Keep()
    description: "Change[str | None]" = Keep()
    price_ratio: "Change[float]" = Keep()

    def columns(self) -> Mapping[str, object]:
        changes: Final[tuple[tuple[str, Change[str | float | None]], ...]] = (
            ("display_name", self.display_name),
            ("description", self.description),
            ("price_ratio", self.price_ratio),
        )
        return MappingProxyType({column: change.value for column, change in changes if isinstance(change, SetTo)})


class BuiltinSeeder(Protocol):
    async def seed_builtins(self, actor: str) -> None: ...


class ChannelGroupStore(BuiltinSeeder, Protocol):
    async def list_all(self) -> tuple[LiteLLM_ChannelGroupTable, ...]: ...

    async def find(self, group_id: str) -> LiteLLM_ChannelGroupTable | None: ...

    async def create_group(
        self, group_id: str, fields: ChannelGroupFields, created_by: str
    ) -> LiteLLM_ChannelGroupTable | DuplicateGroup: ...

    async def update_group(
        self, group_id: str, changes: ChannelGroupChanges, updated_by: str
    ) -> LiteLLM_ChannelGroupTable | None: ...

    async def delete_group(self, group_id: str) -> LiteLLM_ChannelGroupTable | None: ...

    async def key_count(self, group_id: str) -> int: ...

    async def set_org_discount(
        self, organization_id: str, discount_multiplier: float, updated_by: str
    ) -> LiteLLM_OrganizationTable | OrganizationNotFound: ...


class _ChannelGroupTable(PrismaTableRepository["prisma_models.LiteLLM_ChannelGroupTable"]):
    table_name = "litellm_channelgrouptable"


class _VerificationTokenTable(PrismaTableRepository["prisma_models.LiteLLM_VerificationToken"]):
    table_name = "litellm_verificationtoken"


class ChannelGroupRepository(BaseRepository[LiteLLM_ChannelGroupTable]):
    def __init__(self, prisma_client: object) -> None:
        super().__init__(prisma_client)
        self._table: Final = _ChannelGroupTable(prisma_client)
        self._keys: Final = _VerificationTokenTable(prisma_client)
        self._organizations: Final = OrganizationRepository(prisma_client)

    @property
    def table(self) -> TableActions["prisma_models.LiteLLM_ChannelGroupTable"]:
        return self._table.table

    @property
    def model_class(self) -> type[LiteLLM_ChannelGroupTable]:
        return LiteLLM_ChannelGroupTable

    async def list_all(self) -> tuple[LiteLLM_ChannelGroupTable, ...]:
        return tuple(await self.find_many(order={"group_id": "asc"}))

    async def find(self, group_id: str) -> LiteLLM_ChannelGroupTable | None:
        return await self.find_by_id(group_id, id_field="group_id")

    async def create_group(
        self, group_id: str, fields: ChannelGroupFields, created_by: str
    ) -> LiteLLM_ChannelGroupTable | DuplicateGroup:
        try:
            return await self.create(
                {
                    "group_id": group_id,
                    "display_name": fields.display_name,
                    "description": fields.description,
                    "price_ratio": fields.price_ratio,
                    "created_by": created_by,
                    "updated_by": created_by,
                }
            )
        except Exception as exc:
            if is_unique_violation(exc):
                return DuplicateGroup(group_id=group_id)
            raise

    async def update_group(
        self, group_id: str, changes: ChannelGroupChanges, updated_by: str
    ) -> LiteLLM_ChannelGroupTable | None:
        return await self.update(group_id, {**changes.columns(), "updated_by": updated_by}, id_field="group_id")

    async def delete_group(self, group_id: str) -> LiteLLM_ChannelGroupTable | None:
        return await self.delete(group_id, id_field="group_id")

    async def key_count(self, group_id: str) -> int:
        return await self._keys.table.count(where={"channel_group_id": group_id})

    async def any_group_exists(self) -> bool:
        return await self.table.find_first() is not None

    async def seed_builtins(self, actor: str) -> None:
        _ = await self.table.create_many(
            data=[
                {
                    "group_id": builtin.group_id,
                    "display_name": builtin.display_name,
                    "description": builtin.description,
                    "price_ratio": 1.0,
                    "is_builtin": True,
                    "created_by": actor,
                    "updated_by": actor,
                }
                for builtin in BUILTIN_CHANNEL_GROUPS
            ],
            skip_duplicates=True,
        )

    async def set_org_discount(
        self, organization_id: str, discount_multiplier: float, updated_by: str
    ) -> LiteLLM_OrganizationTable | OrganizationNotFound:
        updated: Final = await self._organizations.update(
            organization_id,
            {"discount_multiplier": discount_multiplier, "updated_by": updated_by},
            id_field="organization_id",
        )
        return OrganizationNotFound(organization_id) if updated is None else updated
