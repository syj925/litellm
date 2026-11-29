from datetime import datetime
from types import SimpleNamespace
from typing import Final

import pytest

from litellm.models.channel_group import LiteLLM_ChannelGroupTable
from litellm.proxy.common_utils.user_api_key_cache import UserApiKeyCache
from litellm.proxy.management_helpers.channel_groups import (
    Grouped,
    MissingGroup,
    Ungrouped,
    billing_multiplier,
    effective_channel_group,
    get_channel_group_object,
)

_NOW: Final = datetime(2026, 11, 29, 12, 0)


def _group(group_id: str, price_ratio: float) -> LiteLLM_ChannelGroupTable:
    return LiteLLM_ChannelGroupTable(
        group_id=group_id,
        display_name=group_id,
        price_ratio=price_ratio,
        created_at=_NOW,
        created_by="admin",
        updated_at=_NOW,
        updated_by="admin",
    )


_BEDROCK: Final = _group("aws-bedrock", 1.5)


async def _find(group_id: str) -> LiteLLM_ChannelGroupTable | None:
    return _BEDROCK if group_id == _BEDROCK.group_id else None


@pytest.mark.asyncio
async def test_a_key_with_a_group_runs_in_it() -> None:
    assert await effective_channel_group("aws-bedrock", _find) == Grouped(_BEDROCK)


@pytest.mark.asyncio
async def test_a_key_without_a_group_runs_ungrouped() -> None:
    assert await effective_channel_group(None, _find) == Ungrouped()


@pytest.mark.asyncio
async def test_a_key_whose_group_is_gone_never_falls_back_to_ungrouped() -> None:
    assert await effective_channel_group("deleted-group", _find) == MissingGroup("deleted-group")


@pytest.mark.parametrize(
    ("group", "org_discount", "expected"),
    [
        (Grouped(_BEDROCK), 0.8, 1.5 * 0.8),
        (Grouped(_BEDROCK), None, 1.5),
        (Ungrouped(), 0.9, 0.9),
        (Ungrouped(), None, 1.0),
    ],
)
def test_the_billing_multiplier_is_the_group_ratio_times_the_org_discount(
    group: Grouped | Ungrouped, org_discount: float | None, expected: float
) -> None:
    assert billing_multiplier(group, org_discount) == pytest.approx(expected)


class _GroupTable:
    def __init__(self) -> None:
        self.lookups = 0

    async def find_unique(self, where: dict[str, str]) -> dict[str, object] | None:
        self.lookups += 1
        return _BEDROCK.model_dump() if where == {"group_id": "aws-bedrock"} else None


@pytest.mark.asyncio
async def test_a_group_is_read_from_the_database_once_and_then_from_the_cache() -> None:
    table: Final = _GroupTable()
    prisma_client: Final = SimpleNamespace(db=SimpleNamespace(litellm_channelgrouptable=table))
    cache: Final = UserApiKeyCache()

    first: Final = await get_channel_group_object("aws-bedrock", prisma_client, cache)
    second: Final = await get_channel_group_object("aws-bedrock", prisma_client, cache)

    assert first == second == _BEDROCK
    assert table.lookups == 1
