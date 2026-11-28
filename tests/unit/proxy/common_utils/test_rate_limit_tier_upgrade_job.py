from datetime import datetime
from typing import Final

import pytest

from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable
from litellm.proxy.common_utils.rate_limit_tier_upgrade_job import next_tier, upgrade_target

_NOW: Final = datetime(2026, 11, 28)


def _tier(tier_id: str, min_lifetime_spend: float | None) -> LiteLLM_RateLimitTierTable:
    return LiteLLM_RateLimitTierTable(
        tier_id=tier_id,
        min_lifetime_spend=min_lifetime_spend,
        created_at=_NOW,
        created_by="admin",
        updated_at=_NOW,
        updated_by="admin",
    )


_TIER_1: Final = _tier("tier-1", 0)
_TIER_2: Final = _tier("tier-2", 50)
_TIER_3: Final = _tier("tier-3", 500)
_CUSTOM: Final = _tier("custom", None)
_TIERS: Final = (_TIER_3, _CUSTOM, _TIER_1, _TIER_2)


@pytest.mark.parametrize(
    ("current", "spend", "expected"),
    [
        (None, 0.0, _TIER_1),
        (None, 600.0, _TIER_3),
        (_TIER_1, 49.99, None),
        (_TIER_1, 50.0, _TIER_2),
        (_TIER_1, 10_000.0, _TIER_3),
        (_TIER_3, 60.0, None),
        (_TIER_2, 60.0, None),
        (_CUSTOM, 10_000.0, None),
    ],
)
def test_upgrade_target_climbs_to_the_highest_tier_reached_and_never_down_or_off_a_manual_tier(
    current: LiteLLM_RateLimitTierTable | None, spend: float, expected: LiteLLM_RateLimitTierTable | None
) -> None:
    assert upgrade_target(current, _TIERS, spend) == expected


def test_without_any_spend_threshold_nobody_is_moved() -> None:
    assert upgrade_target(None, (_CUSTOM,), 1_000_000.0) is None


@pytest.mark.parametrize(
    ("current", "expected"),
    [(None, _TIER_1), (_TIER_1, _TIER_2), (_TIER_2, _TIER_3), (_TIER_3, None), (_CUSTOM, None)],
)
def test_next_tier_is_the_closest_threshold_above_the_current_one(
    current: LiteLLM_RateLimitTierTable | None, expected: LiteLLM_RateLimitTierTable | None
) -> None:
    assert next_tier(current, _TIERS) == expected
