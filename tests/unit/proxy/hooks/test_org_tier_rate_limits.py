from datetime import datetime, timedelta
from typing import Final

import pytest

from litellm.caching.caching import DualCache
from litellm.proxy.hooks.org_tier_rate_limits import TierPeakStore, TierUtilization
from litellm.proxy.utils import InternalUsageCache

_NOW: Final = datetime(2026, 11, 28, 12, 30)


def _store() -> TierPeakStore:
    return TierPeakStore(InternalUsageCache(DualCache()))


@pytest.mark.asyncio
async def test_peaks_keep_the_highest_utilization_per_model_and_metric_across_the_last_day() -> None:
    store: Final = _store()
    await store.record("org-a", (TierUtilization("gpt", "rpm", 3000),), _NOW - timedelta(hours=23))
    await store.record("org-a", (TierUtilization("gpt", "rpm", 8000),), _NOW - timedelta(hours=5))
    await store.record("org-a", (TierUtilization("gpt", "rpm", 2000), TierUtilization("gpt", "otpm", 400)), _NOW)

    assert await store.peaks("org-a", _NOW) == {("gpt", "rpm"): 8000, ("gpt", "otpm"): 400}


@pytest.mark.asyncio
async def test_a_lower_reading_in_the_same_hour_does_not_lower_the_peak() -> None:
    store: Final = _store()
    await store.record("org-a", (TierUtilization("gpt", "itpm", 9000),), _NOW)
    await store.record("org-a", (TierUtilization("gpt", "itpm", 100),), _NOW + timedelta(minutes=10))

    assert await store.peaks("org-a", _NOW + timedelta(minutes=10)) == {("gpt", "itpm"): 9000}


@pytest.mark.asyncio
async def test_peaks_older_than_the_lookback_and_other_orgs_are_left_out() -> None:
    store: Final = _store()
    await store.record("org-a", (TierUtilization("gpt", "rpm", 9000),), _NOW - timedelta(hours=26))
    await store.record("org-b", (TierUtilization("gpt", "rpm", 7000),), _NOW)

    assert await store.peaks("org-a", _NOW) == {}


@pytest.mark.asyncio
async def test_model_names_with_separator_characters_round_trip() -> None:
    store: Final = _store()
    await store.record("org:a", (TierUtilization("bedrock/us.claude|v2:0", "otpm", 1234),), _NOW)

    assert await store.peaks("org:a", _NOW) == {("bedrock/us.claude|v2:0", "otpm"): 1234}
