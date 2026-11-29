from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

import pytest
from fastapi import Request
from redis.exceptions import ConnectionError as RedisConnectionError

from litellm.caching.in_memory_cache import InMemoryCache
from litellm.constants import SIGNUP_THROTTLE_MAX_TRACKED_COUNTERS
from litellm.proxy.auth.signup_throttle import (
    Admitted,
    FixedWindowCounter,
    Refused,
    SignupCounters,
    SignupThrottle,
    signup_counters,
)
from litellm.types.proxy.management_endpoints.signup import SelfSignupOn

WINDOW: Final = 3600


@dataclass
class FakeClock:
    now: float = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def _counter(clock: FakeClock) -> FixedWindowCounter:
    return FixedWindowCounter(redis_cache=None, local=InMemoryCache(clock=clock), clock=clock)


def _counters(clock: FakeClock) -> SignupCounters:
    return SignupCounters(sources=_counter(clock), accounts=_counter(clock))


def _settings(per_source: int, per_hour: int = 30) -> SelfSignupOn:
    return SelfSignupOn(
        enabled=True,
        tier_id="free",
        models=("gpt-mini",),
        max_budget=0,
        max_attempts_per_source_per_hour=per_source,
        max_signups_per_hour=per_hour,
    )


def _request(peer: str, forwarded_for: str | None = None) -> Request:
    headers: Final = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for is not None else []
    return Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("proxy.local", 443),
            "path": "/onboarding/signup",
            "root_path": "",
            "headers": headers,
            "query_string": b"",
            "client": (peer, 5555),
        }
    )


class FailingRedis:
    def async_register_script(self, script: str) -> Callable[..., Awaitable[object]]:
        async def run(keys: Sequence[str], args: Sequence[object]) -> object:
            raise RedisConnectionError("redis is down")

        return run


@dataclass
class ScriptedRedis:
    count: int
    ttl: int

    def async_register_script(self, script: str) -> Callable[..., Awaitable[object]]:
        async def run(keys: Sequence[str], args: Sequence[object]) -> object:
            return [self.count, self.ttl]

        return run


@pytest.mark.asyncio
async def test_refuses_past_the_limit_until_the_window_expires() -> None:
    clock: Final = FakeClock()
    counter: Final = _counter(clock)

    admitted: Final = [await counter.hit("k", 2, WINDOW) for _ in range(2)]
    refused: Final = await counter.hit("k", 2, WINDOW)
    clock.now += 600
    still_refused: Final = await counter.hit("k", 2, WINDOW)
    clock.now += WINDOW
    after_window: Final = await counter.hit("k", 2, WINDOW)

    assert admitted == [Admitted(), Admitted()]
    assert refused == Refused(retry_after=WINDOW)
    assert still_refused == Refused(retry_after=WINDOW - 600)
    assert after_window == Admitted()


@pytest.mark.asyncio
async def test_a_redis_failure_falls_back_to_local_counting_and_still_refuses() -> None:
    clock: Final = FakeClock()
    counter: Final = FixedWindowCounter(redis_cache=FailingRedis(), local=InMemoryCache(clock=clock), clock=clock)

    first: Final = await counter.hit("k", 1, WINDOW)
    second: Final = await counter.hit("k", 1, WINDOW)

    assert first == Admitted()
    assert isinstance(second, Refused)
    assert second.retry_after > 0


@pytest.mark.asyncio
async def test_redis_count_over_the_limit_refuses_with_the_key_ttl() -> None:
    clock: Final = FakeClock()
    local: Final = InMemoryCache(clock=clock)

    at_limit: Final = await FixedWindowCounter(ScriptedRedis(count=3, ttl=120), local, clock).hit("k", 3, WINDOW)
    over_limit: Final = await FixedWindowCounter(ScriptedRedis(count=4, ttl=120), local, clock).hit("k", 3, WINDOW)

    assert at_limit == Admitted()
    assert over_limit == Refused(retry_after=120)


@pytest.mark.asyncio
async def test_two_ipv6_addresses_in_one_64_share_a_bucket() -> None:
    counter: Final = _counters(FakeClock())
    general_settings: Final[Mapping[str, object]] = {"trusted_proxy_ranges": []}
    settings: Final = _settings(per_source=1)

    first: Final = await SignupThrottle.from_request(
        _request("2001:db8:1:2::1"), general_settings, counter, settings
    ).admit_source()
    same_prefix: Final = await SignupThrottle.from_request(
        _request("2001:db8:1:2:ffff::9"), general_settings, counter, settings
    ).admit_source()
    other_prefix: Final = await SignupThrottle.from_request(
        _request("2001:db8:1:3::1"), general_settings, counter, settings
    ).admit_source()

    assert first == Admitted()
    assert isinstance(same_prefix, Refused)
    assert other_prefix == Admitted()


@pytest.mark.asyncio
async def test_a_spoofed_leftmost_forwarded_for_lands_in_the_real_clients_bucket() -> None:
    counter: Final = _counters(FakeClock())
    general_settings: Final[Mapping[str, object]] = {"trusted_proxy_ranges": ["10.0.0.0/8"]}
    settings: Final = _settings(per_source=1)

    honest: Final = await SignupThrottle.from_request(
        _request("10.0.0.2", "203.0.113.7"), general_settings, counter, settings
    ).admit_source()
    spoofed: Final = await SignupThrottle.from_request(
        _request("10.0.0.2", "198.51.100.1, 203.0.113.7"), general_settings, counter, settings
    ).admit_source()

    assert honest == Admitted()
    assert isinstance(spoofed, Refused)


@pytest.mark.asyncio
async def test_the_login_rate_limit_kill_switch_does_not_disable_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_DISABLE_LOGIN_RATE_LIMIT", "true")
    throttle: Final = SignupThrottle.from_request(
        _request("203.0.113.7"), {"trusted_proxy_ranges": []}, _counters(FakeClock()), _settings(per_source=1)
    )

    first: Final = await throttle.admit_source()
    second: Final = await throttle.admit_source()

    assert first == Admitted()
    assert isinstance(second, Refused)


@pytest.fixture
def production_counters() -> Iterator[SignupCounters]:
    counters: Final = signup_counters(None)
    caches: Final = tuple(
        counter.local for counter in (counters.sources, counters.accounts) if isinstance(counter.local, InMemoryCache)
    )
    _ = [cache.flush_cache() for cache in caches]
    yield counters
    _ = [cache.flush_cache() for cache in caches]


@pytest.mark.asyncio
async def test_churning_through_sources_never_evicts_the_global_signup_count(
    production_counters: SignupCounters,
) -> None:
    settings: Final = _settings(per_source=5, per_hour=1)

    def throttle(source: int) -> SignupThrottle:
        return SignupThrottle.from_request(
            _request(f"2001:db8:{source:x}::1"), {"trusted_proxy_ranges": []}, production_counters, settings
        )

    first_signup: Final = await throttle(0).admit_global()
    churned: Final = [
        await throttle(source).admit_source() for source in range(1, SIGNUP_THROTTLE_MAX_TRACKED_COUNTERS + 2)
    ]
    after_churn: Final = await throttle(0).admit_global()

    assert first_signup == Admitted()
    assert set(churned) == {Admitted()}
    assert isinstance(after_churn, Refused)
