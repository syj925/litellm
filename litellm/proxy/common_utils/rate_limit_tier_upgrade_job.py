"""
Moves organizations up the rate-limit tier ladder as their lifetime spend grows.

Only tiers with a `min_lifetime_spend` form the ladder. An organization is never moved down,
and never moved off a tier without a threshold, which an admin assigned by hand.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import Final

from pydantic import BaseModel, ConfigDict

from litellm._logging import verbose_proxy_logger
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable
from litellm.repositories.rate_limit_tier_repository import RateLimitTierStore

TIER_AUTO_UPGRADE_ACTOR: Final = "litellm_tier_auto_upgrade"


class TierUpgrade(BaseModel):
    model_config = ConfigDict(frozen=True)

    organization_id: str
    from_tier_id: str | None
    to_tier_id: str


@dataclass(frozen=True, slots=True)
class _LadderStep:
    tier: LiteLLM_RateLimitTierTable
    threshold: float


def _ladder(tiers: Sequence[LiteLLM_RateLimitTierTable]) -> tuple[_LadderStep, ...]:
    steps: Final = (
        _LadderStep(tier=tier, threshold=tier.min_lifetime_spend)
        for tier in tiers
        if tier.min_lifetime_spend is not None
    )
    return tuple(sorted(steps, key=lambda step: step.threshold))


def upgrade_target(
    current: LiteLLM_RateLimitTierTable | None, tiers: Sequence[LiteLLM_RateLimitTierTable], lifetime_spend: float
) -> LiteLLM_RateLimitTierTable | None:
    reached: Final = tuple(step for step in _ladder(tiers) if step.threshold <= lifetime_spend)
    if not reached:
        return None
    best: Final = reached[-1]
    if current is None:
        return best.tier
    if current.min_lifetime_spend is None:
        return None
    return best.tier if best.threshold > current.min_lifetime_spend else None


def next_tier(
    current: LiteLLM_RateLimitTierTable | None, tiers: Sequence[LiteLLM_RateLimitTierTable]
) -> LiteLLM_RateLimitTierTable | None:
    if current is not None and current.min_lifetime_spend is None:
        return None
    floor: Final = -1.0 if current is None or current.min_lifetime_spend is None else current.min_lifetime_spend
    return next((step.tier for step in _ladder(tiers) if step.threshold > floor), None)


def _org_cache_keys(organization_id: str) -> tuple[str, str]:
    return (f"org_id:{organization_id}", f"org_id:{organization_id}:with_budget")


async def run_tier_auto_upgrades(
    store: RateLimitTierStore, evict: Callable[[Sequence[str]], Awaitable[None]], dry_run: bool = False
) -> tuple[TierUpgrade, ...]:
    tiers: Final = await store.list_all()
    if not any(tier.min_lifetime_spend is not None for tier in tiers):
        return ()
    tiers_by_id: Final = {tier.tier_id: tier for tier in tiers}
    organizations: Final = await store.organization_tier_views()
    spend: Final = await store.lifetime_spend(tuple(org.organization_id for org in organizations))
    planned: Final = tuple(
        TierUpgrade(organization_id=org.organization_id, from_tier_id=org.tier_id, to_tier_id=target.tier_id)
        for org in organizations
        if (
            target := upgrade_target(
                tiers_by_id.get(org.tier_id) if org.tier_id is not None else None,
                tiers,
                spend.get(org.organization_id, 0.0),
            )
        )
        is not None
    )
    if dry_run:
        return planned
    outcomes: Final = await asyncio.gather(
        *(
            store.assign_organization(upgrade.organization_id, upgrade.to_tier_id, TIER_AUTO_UPGRADE_ACTOR)
            for upgrade in planned
        )
    )
    applied: Final = tuple(upgrade for upgrade, assigned in zip(planned, outcomes) if assigned)
    if applied:
        await evict(tuple(chain.from_iterable(_org_cache_keys(upgrade.organization_id) for upgrade in applied)))
        verbose_proxy_logger.info(
            "rate-limit tier auto-upgrade moved %d organization(s): %s",
            len(applied),
            ", ".join(f"{u.organization_id} {u.from_tier_id} -> {u.to_tier_id}" for u in applied),
        )
    return applied


async def scheduled_tier_auto_upgrades() -> None:
    from litellm.proxy.common_utils.auth_cache_invalidation_pubsub import evict_and_broadcast
    from litellm.proxy.proxy_server import prisma_client, user_api_key_cache
    from litellm.repositories.rate_limit_tier_repository import RateLimitTierRepository

    if prisma_client is None:
        return

    async def evict(cache_keys: Sequence[str]) -> None:
        await evict_and_broadcast(cache_keys=cache_keys, user_api_key_cache=user_api_key_cache)

    try:
        await run_tier_auto_upgrades(RateLimitTierRepository(prisma_client), evict)
    except Exception:  # noqa: BLE001  # one failed run must not stop the scheduler; the next run retries
        verbose_proxy_logger.warning("rate-limit tier auto-upgrade run failed", exc_info=True)
