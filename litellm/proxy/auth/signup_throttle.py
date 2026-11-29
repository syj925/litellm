from __future__ import annotations

import math
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Final, Protocol, TypeAlias

from fastapi import Request
from pydantic import TypeAdapter

from litellm._internal_context import with_service_target
from litellm._logging import verbose_proxy_logger
from litellm.caching.in_memory_cache import InMemoryCache
from litellm.caching.redis_cache import RedisCache
from litellm.constants import (
    LOGIN_THROTTLE_UNKNOWN_SOURCE,
    SIGNUP_THROTTLE_CACHE_KEY_PREFIX,
    SIGNUP_THROTTLE_MAX_TRACKED_COUNTERS,
    SIGNUP_THROTTLE_WINDOW_SECONDS,
)
from litellm.proxy.auth.login_throttle import REDIS_FAILURES, declared_proxy_ranges, source_group
from litellm.proxy.auth.network import TrustedProxyConfig, resolve_client_ip
from litellm.types.proxy.management_endpoints.signup import SelfSignupOn

_HIT_LUA: Final = (
    "local c = redis.call('INCR', KEYS[1]) "
    "if redis.call('TTL', KEYS[1]) < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end "
    "return {c, redis.call('TTL', KEYS[1])}"
)
_CountAndTtl: TypeAlias = tuple[int, int]
_LUA_RESULT: Final = TypeAdapter[_CountAndTtl](_CountAndTtl)
_LOCAL_EXPIRY: Final = TypeAdapter[float | None](float | None)

_LOCAL_SOURCE_COUNTS: Final = InMemoryCache(
    max_size_in_memory=SIGNUP_THROTTLE_MAX_TRACKED_COUNTERS, default_ttl=SIGNUP_THROTTLE_WINDOW_SECONDS
)
_LOCAL_ACCOUNT_COUNTS: Final = InMemoryCache(
    max_size_in_memory=SIGNUP_THROTTLE_MAX_TRACKED_COUNTERS, default_ttl=SIGNUP_THROTTLE_WINDOW_SECONDS
)


class ScriptCache(Protocol):
    def async_register_script(self, script: str) -> Callable[..., Awaitable[object]]: ...


class LocalCounts(Protocol):
    async def async_increment(self, key: str, value: float, *, ttl: int) -> float: ...

    async def async_get_ttl(self, key: str) -> int | None: ...


@dataclass(frozen=True, slots=True)
class Admitted:
    pass


@dataclass(frozen=True, slots=True)
class Refused:
    retry_after: int


@dataclass(frozen=True, slots=True)
class FixedWindowCounter:
    redis_cache: ScriptCache | None
    local: LocalCounts
    clock: Callable[[], float] = time.time

    @with_service_target("signup_throttle")
    async def hit(self, key: str, limit: int, window_seconds: int) -> Admitted | Refused:
        if self.redis_cache is not None:
            try:
                count, ttl = _LUA_RESULT.validate_python(
                    await self.redis_cache.async_register_script(_HIT_LUA)([key], [window_seconds])
                )
                return Admitted() if count <= limit else Refused(retry_after=max(ttl, 1))
            except REDIS_FAILURES as err:
                verbose_proxy_logger.warning(
                    "Redis failed while counting sign-ups; this worker counts on its own until it recovers, "
                    "so the sign-up limits now apply per worker: %s",
                    err,
                )
        return await self._local_hit(key, limit, window_seconds)

    async def _local_hit(self, key: str, limit: int, window_seconds: int) -> Admitted | Refused:
        count: Final = await self.local.async_increment(key, 1, ttl=window_seconds)
        if count <= limit:
            return Admitted()
        expires_at: Final = _LOCAL_EXPIRY.validate_python(await self.local.async_get_ttl(key))
        remaining: Final = window_seconds if expires_at is None else math.ceil(expires_at - self.clock())
        return Refused(retry_after=max(remaining, 1))


@dataclass(frozen=True, slots=True)
class SignupCounters:
    sources: FixedWindowCounter
    accounts: FixedWindowCounter


def account_counter(redis_cache: RedisCache | None) -> FixedWindowCounter:
    return FixedWindowCounter(redis_cache=redis_cache, local=_LOCAL_ACCOUNT_COUNTS)


def signup_counters(redis_cache: RedisCache | None) -> SignupCounters:
    return SignupCounters(
        sources=FixedWindowCounter(redis_cache=redis_cache, local=_LOCAL_SOURCE_COUNTS),
        accounts=account_counter(redis_cache),
    )


def source_key(group: str) -> str:
    return f"{SIGNUP_THROTTLE_CACHE_KEY_PREFIX}:{{src:{group}}}"


def global_key() -> str:
    return f"{SIGNUP_THROTTLE_CACHE_KEY_PREFIX}:{{global}}"


def org_invite_key(organization_id: str) -> str:
    return f"{SIGNUP_THROTTLE_CACHE_KEY_PREFIX}:{{org:{organization_id}}}"


async def admit_org_invite(counter: FixedWindowCounter, organization_id: str, limit: int) -> Admitted | Refused:
    return await counter.hit(org_invite_key(organization_id), limit, SIGNUP_THROTTLE_WINDOW_SECONDS)


def signup_source(request: Request, general_settings: Mapping[str, object]) -> str:
    client_ip, _ = resolve_client_ip(
        request,
        TrustedProxyConfig(use_forwarded_for=True, trusted_proxy_cidrs=declared_proxy_ranges(general_settings) or ()),
    )
    return source_group(client_ip or LOGIN_THROTTLE_UNKNOWN_SOURCE)


@dataclass(frozen=True, slots=True)
class SignupThrottle:
    counters: SignupCounters
    source: str
    settings: SelfSignupOn

    @classmethod
    def from_request(
        cls,
        request: Request,
        general_settings: Mapping[str, object],
        counters: SignupCounters,
        settings: SelfSignupOn,
    ) -> SignupThrottle:
        return cls(counters=counters, source=signup_source(request, general_settings), settings=settings)

    async def admit_source(self) -> Admitted | Refused:
        return await self.counters.sources.hit(
            source_key(self.source), self.settings.max_attempts_per_source_per_hour, SIGNUP_THROTTLE_WINDOW_SECONDS
        )

    async def admit_global(self) -> Admitted | Refused:
        return await self.counters.accounts.hit(
            global_key(), self.settings.max_signups_per_hour, SIGNUP_THROTTLE_WINDOW_SECONDS
        )
