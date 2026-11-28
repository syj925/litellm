"""
Organization rate-limit tiers.

Resolves the tier an organization is assigned to, and remembers each tier limit's peak
utilization in hourly buckets so the dashboard can show the busiest minute of the last day.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import chain
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal, Protocol, TypeAlias, get_args

from pydantic import TypeAdapter

from litellm._logging import verbose_proxy_logger
from litellm.constants import DEFAULT_IN_MEMORY_TTL
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable, OrgTierLimits
from litellm.repositories.rate_limit_tier_repository import RateLimitTierRepository

if TYPE_CHECKING:
    from litellm.proxy.common_utils.user_api_key_cache import UserApiKeyCache
    from litellm.proxy.utils import InternalUsageCache

ORG_TIER_RPM_DESCRIPTOR_KEY: Final = "model_per_org_tier"
ORG_TIER_ITPM_DESCRIPTOR_KEY: Final = "model_per_org_tier_itpm"
ORG_TIER_OTPM_DESCRIPTOR_KEY: Final = "model_per_org_tier_otpm"

TierMetric: TypeAlias = Literal["rpm", "itpm", "otpm"]
TIER_METRICS: Final[tuple[TierMetric, ...]] = get_args(TierMetric)
TIER_METRIC_BY_DESCRIPTOR_KEY: Final[Mapping[str, TierMetric]] = MappingProxyType(
    {
        ORG_TIER_RPM_DESCRIPTOR_KEY: "rpm",
        ORG_TIER_ITPM_DESCRIPTOR_KEY: "itpm",
        ORG_TIER_OTPM_DESCRIPTOR_KEY: "otpm",
    }
)

PEAK_BUCKET_SECONDS: Final = 3600
PEAK_LOOKBACK_BUCKETS: Final = 24
FULL_UTILIZATION_BPS: Final = 10_000


def org_tier_descriptor_value(org_id: str, model_group: str) -> str:
    return f"{org_id}:{model_group}"


def rate_limit_tier_cache_key(tier_id: str) -> str:
    return f"rate_limit_tier:{tier_id}"


class OrgTierResolver(Protocol):
    def __call__(self, org_id: str, /) -> Awaitable[OrgTierLimits | None]: ...


async def get_rate_limit_tier(
    tier_id: str, prisma_client: object, user_api_key_cache: "UserApiKeyCache"
) -> LiteLLM_RateLimitTierTable | None:
    cache_key: Final = rate_limit_tier_cache_key(tier_id)
    cached: Final = await user_api_key_cache.async_get_cache(key=cache_key, model_type=LiteLLM_RateLimitTierTable)
    if cached is not None:
        return cached
    tier: Final = await RateLimitTierRepository(prisma_client).find_by_id(tier_id)
    if tier is not None:
        await user_api_key_cache.async_set_cache(
            key=cache_key, value=tier, model_type=LiteLLM_RateLimitTierTable, ttl=DEFAULT_IN_MEMORY_TTL
        )
    return tier


async def resolve_org_tier_from_db(org_id: str) -> OrgTierLimits | None:
    from litellm.proxy.auth.auth_checks import get_org_object_for_request
    from litellm.proxy.proxy_server import prisma_client, proxy_logging_obj, user_api_key_cache

    if prisma_client is None:
        return None
    org: Final = await get_org_object_for_request(
        org_id=org_id,
        prisma_client=prisma_client,
        user_api_key_cache=user_api_key_cache,
        parent_otel_span=None,
        proxy_logging_obj=proxy_logging_obj,
    )
    if org is None or org.tier_id is None:
        return None
    try:
        tier: Final = await get_rate_limit_tier(org.tier_id, prisma_client, user_api_key_cache)
    except Exception:  # noqa: BLE001  # a tier lookup failure must not block traffic, same as the org lookup above
        verbose_proxy_logger.debug("rate-limit tier lookup failed, continuing without tier limits", exc_info=True)
        return None
    return None if tier is None else OrgTierLimits(tier=tier, overrides=org.rate_limit_overrides or {})


@dataclass(frozen=True, slots=True)
class TierUtilization:
    model_group: str
    metric: TierMetric
    utilization_bps: int


TierPeaks: TypeAlias = Mapping[tuple[str, TierMetric], int]

_RECORD_PEAKS_SCRIPT: Final = """
local ttl = tonumber(ARGV[1])
for i = 2, #ARGV, 2 do
  local value = tonumber(ARGV[i + 1])
  local current = tonumber(redis.call('HGET', KEYS[1], ARGV[i]))
  if current == nil or value > current then
    redis.call('HSET', KEYS[1], ARGV[i], value)
  end
end
redis.call('EXPIRE', KEYS[1], ttl)
return 1
"""

_READ_PEAKS_SCRIPT: Final = """
local peaks = {}
for _, key in ipairs(KEYS) do
  local entries = redis.call('HGETALL', key)
  for i = 1, #entries, 2 do
    local value = tonumber(entries[i + 1])
    local current = peaks[entries[i]]
    if current == nil or value > current then
      peaks[entries[i]] = value
    end
  end
end
local flat = {}
for field, value in pairs(peaks) do
  table.insert(flat, field)
  table.insert(flat, value)
end
return flat
"""

_SCRIPT_REPLY: Final = TypeAdapter(list[str | bytes | int])
_IN_MEMORY_BUCKET: Final = TypeAdapter(Mapping[str, int])


def _bucket_index(at: datetime) -> int:
    return int(at.timestamp()) // PEAK_BUCKET_SECONDS


def _bucket_key(org_id: str, bucket_index: int) -> str:
    return f"litellm:tier_peak:{{{org_id}}}:{bucket_index}"


def _field(model_group: str, metric: TierMetric) -> str:
    return f"{metric}|{model_group}"


_METRIC_BY_NAME: Final[Mapping[str, TierMetric]] = MappingProxyType({metric: metric for metric in TIER_METRICS})


def _parse_field(field: str) -> tuple[str, TierMetric] | None:
    metric_name, _, model_group = field.partition("|")
    metric: Final = _METRIC_BY_NAME.get(metric_name)
    return (model_group, metric) if metric is not None and model_group else None


def _text(value: str | bytes | int) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def _peaks_from_fields(fields: Mapping[str, int]) -> TierPeaks:
    parsed: Final = ((_parse_field(field), value) for field, value in fields.items())
    return MappingProxyType({scope: value for scope, value in parsed if scope is not None})


def _max_merge(buckets: Sequence[Mapping[str, int]]) -> Mapping[str, int]:
    fields: Final = frozenset(chain.from_iterable(buckets))
    return MappingProxyType({field: max(bucket.get(field, 0) for bucket in buckets) for field in fields})


ScriptRunner: TypeAlias = Callable[..., Awaitable[object]]


class _LocalCache(Protocol):
    def get_cache(self, key: str) -> object: ...

    def set_cache(self, key: str, value: object, *, ttl: int) -> None: ...


class TierPeakStore:
    """Hourly peak utilization per (organization, model, metric), shared through Redis when one is configured."""

    def __init__(self, internal_usage_cache: "InternalUsageCache") -> None:
        self._in_memory: Final[_LocalCache] = internal_usage_cache.dual_cache.in_memory_cache
        redis_cache: Final = internal_usage_cache.dual_cache.redis_cache
        self._record_script: Final[ScriptRunner | None] = (
            None if redis_cache is None else redis_cache.async_register_script(_RECORD_PEAKS_SCRIPT)
        )
        self._read_script: Final[ScriptRunner | None] = (
            None if redis_cache is None else redis_cache.async_register_script(_READ_PEAKS_SCRIPT)
        )

    async def record(self, org_id: str, utilizations: Sequence[TierUtilization], at: datetime) -> None:
        if not utilizations:
            return
        key: Final = _bucket_key(org_id, _bucket_index(at))
        fields: Final = MappingProxyType({_field(u.model_group, u.metric): u.utilization_bps for u in utilizations})
        ttl: Final = PEAK_BUCKET_SECONDS * (PEAK_LOOKBACK_BUCKETS + 1)
        if self._record_script is not None:
            args: Final = (ttl, *chain.from_iterable(fields.items()))
            await self._record_script(keys=[key], args=list(args))
            return
        existing: Final = _IN_MEMORY_BUCKET.validate_python(self._in_memory.get_cache(key) or {})
        self._in_memory.set_cache(key, dict(_max_merge((existing, fields))), ttl=ttl)

    async def peaks(self, org_id: str, now: datetime) -> TierPeaks:
        current: Final = _bucket_index(now)
        keys: Final = [_bucket_key(org_id, current - offset) for offset in range(PEAK_LOOKBACK_BUCKETS + 1)]
        if self._read_script is not None:
            reply: Final = _SCRIPT_REPLY.validate_python(await self._read_script(keys=keys, args=[]))
            flat: Final = tuple(_text(item) for item in reply)
            return _peaks_from_fields(MappingProxyType(dict(zip(flat[::2], (int(v) for v in flat[1::2])))))
        buckets: Final = tuple(_IN_MEMORY_BUCKET.validate_python(self._in_memory.get_cache(key) or {}) for key in keys)
        return _peaks_from_fields(_max_merge(buckets))
