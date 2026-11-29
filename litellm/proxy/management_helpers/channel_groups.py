"""The channel group a request runs in and the multiplier it is billed at, both fixed once at auth time."""

from collections.abc import Awaitable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol, TypeAlias

from litellm.constants import DEFAULT_IN_MEMORY_TTL
from litellm.models.channel_group import LiteLLM_ChannelGroupTable
from litellm.repositories.channel_group_repository import ChannelGroupRepository

if TYPE_CHECKING:
    from litellm.proxy.common_utils.user_api_key_cache import UserApiKeyCache


@dataclass(frozen=True, slots=True)
class Grouped:
    group: LiteLLM_ChannelGroupTable


@dataclass(frozen=True, slots=True)
class Ungrouped:
    pass


@dataclass(frozen=True, slots=True)
class MissingGroup:
    group_id: str


EffectiveChannelGroup: TypeAlias = Grouped | Ungrouped | MissingGroup


class ChannelGroupLookup(Protocol):
    def __call__(self, group_id: str, /) -> Awaitable[LiteLLM_ChannelGroupTable | None]: ...


def channel_group_cache_key(group_id: str) -> str:
    return f"channel_group:{group_id}"


async def effective_channel_group(key_group_id: str | None, find_group: ChannelGroupLookup) -> EffectiveChannelGroup:
    """A key with a group runs in it. Every other key, the proxy admin's included, runs ungrouped."""
    if key_group_id is None:
        return Ungrouped()
    group: Final = await find_group(key_group_id)
    return MissingGroup(key_group_id) if group is None else Grouped(group)


def billing_multiplier(group: Grouped | Ungrouped, org_discount: float | None) -> float:
    ratio: Final = group.group.price_ratio if isinstance(group, Grouped) else 1.0
    return ratio * (1.0 if org_discount is None else org_discount)


async def get_channel_group_object(
    group_id: str, prisma_client: object, user_api_key_cache: "UserApiKeyCache"
) -> LiteLLM_ChannelGroupTable | None:
    cache_key: Final = channel_group_cache_key(group_id)
    cached: Final = await user_api_key_cache.async_get_cache(key=cache_key, model_type=LiteLLM_ChannelGroupTable)
    if cached is not None:
        return cached
    group: Final = await ChannelGroupRepository(prisma_client).find(group_id)
    if group is not None:
        await user_api_key_cache.async_set_cache(
            key=cache_key, value=group, model_type=LiteLLM_ChannelGroupTable, ttl=DEFAULT_IN_MEMORY_TTL
        )
    return group


class ChannelGroupsInUse(Protocol):
    def __call__(self) -> Awaitable[bool]: ...


async def key_channel_group_verdict(
    channel_group_id: str | None,
    is_proxy_admin: bool,
    find_group: ChannelGroupLookup,
    groups_in_use: ChannelGroupsInUse,
) -> str | None:
    """Why a key can't be put in ``channel_group_id``, or None when it can. Once any deployment is in a channel group,
    only a proxy admin may leave a key ungrouped, since an ungrouped key routes to every deployment."""
    if channel_group_id is None:
        return None if is_proxy_admin or not await groups_in_use() else "Choose a channel group for this key"
    if await find_group(channel_group_id) is None:
        return f"Unknown channel group {channel_group_id}"
    return None
