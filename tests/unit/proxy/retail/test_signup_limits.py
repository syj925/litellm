from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Final

import httpx
import pytest
from fastapi import FastAPI
from starlette.requests import Request

from litellm.proxy.auth.password_policy import get_hibp_client
from litellm.proxy.retail.api import password_settings, retail_store, router
from litellm.proxy.retail.signup_limits import global_hourly_limit, signup_source_hash

STRONG_PASSWORD: Final = "Fixture-Passw0rd!"
NO_BREACH_CHECK: Final = {"password_policy_check_breached_passwords": False}
DOCKER_GATEWAY: Final = "172.18.0.1"


def _request(peer: str, forwarded_for: str | None = None) -> Request:
    headers: Final = [(b"x-forwarded-for", forwarded_for.encode())] if forwarded_for is not None else []
    return Request({"type": "http", "client": (peer, 1000), "headers": headers})


@dataclass
class _Cursor:
    row: Mapping[str, object] | None

    async def fetchone(self) -> Mapping[str, object] | None:
        return self.row


@dataclass
class _SignupDatabase:
    attempts: dict[str, int] = field(default_factory=dict)
    emails: set[str] = field(default_factory=set)

    async def execute(self, query: str, params: Mapping[str, object] | tuple[object, ...]) -> _Cursor:
        if isinstance(params, Mapping):
            bucket, ceiling = str(params["bucket"]), int(str(params["ceiling"]))
            self.attempts[bucket] = min(self.attempts.get(bucket, 0) + 1, ceiling)
            return _Cursor({"attempts": self.attempts[bucket]})
        if query.lstrip().startswith("SELECT user_id"):
            return _Cursor({"user_id": "existing"} if params[0] in self.emails else None)
        if 'INSERT INTO "LiteLLM_UserTable"' in query:
            self.emails.add(str(params[1]))
        return _Cursor(None)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator["_SignupDatabase"]:
        yield self


class _HibpReportingEveryPasswordBreached:
    async def get(self, url: str, headers: Mapping[str, str]) -> httpx.Response:
        import hashlib

        suffix: Final = hashlib.sha1(STRONG_PASSWORD.encode(), usedforsecurity=False).hexdigest().upper()[5:]
        return httpx.Response(200, text=f"{suffix}:42\r\n", request=httpx.Request("GET", url))


@asynccontextmanager
async def _client(
    database: _SignupDatabase,
    peer: str,
    settings: Mapping[str, object] = NO_BREACH_CHECK,
    hibp: object | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    app: Final = FastAPI()
    app.include_router(router)
    app.dependency_overrides[retail_store] = lambda: database
    app.dependency_overrides[password_settings] = lambda: settings
    app.dependency_overrides[get_hibp_client] = lambda: hibp
    transport: Final = httpx.ASGITransport(app=app, client=(peer, 5000))
    async with httpx.AsyncClient(transport=transport, base_url="http://retail.test") as client:
        yield client


async def _sign_up(
    client: httpx.AsyncClient, email: str, forwarded_for: str | None = None, password: str = STRONG_PASSWORD
) -> int:
    headers: Final = {"x-forwarded-for": forwarded_for} if forwarded_for is not None else {}
    response: Final = await client.post("/retail/signup", json={"email": email, "password": password}, headers=headers)
    return response.status_code


def test_forwarded_addresses_are_ignored_without_trusted_proxy_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RETAIL_TRUSTED_PROXY_RANGES", raising=False)
    direct: Final = signup_source_hash(_request("192.0.2.10"), {})
    assert signup_source_hash(_request("192.0.2.10", "198.51.100.99"), {}) == direct
    assert "192.0.2.10" not in direct


def test_forwarded_addresses_are_ignored_from_a_peer_outside_the_trusted_ranges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", "172.16.0.0/12")
    assert signup_source_hash(_request("192.0.2.10", "198.51.100.99"), {}) == signup_source_hash(
        _request("192.0.2.10"), {}
    )


@pytest.mark.parametrize("configured", ("not-a-range", "172.16.0.0/12,", "172.16.0.0/12, nonsense"))
def test_an_invalid_trusted_proxy_setting_trusts_no_forwarded_address(
    monkeypatch: pytest.MonkeyPatch, configured: str
) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", configured)
    native: Final = {"trusted_proxy_ranges": ["172.16.0.0/12"]}
    assert signup_source_hash(_request(DOCKER_GATEWAY, "198.51.100.1"), native) == signup_source_hash(
        _request(DOCKER_GATEWAY, "198.51.100.2"), native
    )


def test_a_trusted_proxy_peer_buckets_by_the_forwarded_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", "10.0.0.0/8, 172.16.0.0/12")
    first: Final = signup_source_hash(_request(DOCKER_GATEWAY, "198.51.100.1"), {})
    assert first != signup_source_hash(_request(DOCKER_GATEWAY, "198.51.100.2"), {})
    assert first == signup_source_hash(_request("10.1.2.3", "198.51.100.1"), {})
    assert first == signup_source_hash(_request(DOCKER_GATEWAY, "203.0.113.66, 198.51.100.1"), {})


def test_the_native_trusted_proxy_ranges_apply_when_the_sign_up_override_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RETAIL_TRUSTED_PROXY_RANGES", raising=False)
    native: Final = {"trusted_proxy_ranges": ["172.16.0.0/12"]}
    first: Final = signup_source_hash(_request(DOCKER_GATEWAY, "203.0.113.66, 198.51.100.1"), native)
    assert first == signup_source_hash(_request(DOCKER_GATEWAY, "198.51.100.1"), native)
    assert first != signup_source_hash(_request(DOCKER_GATEWAY, "198.51.100.2"), native)


def test_the_sign_up_override_replaces_the_native_trusted_proxy_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", "10.0.0.0/8")
    native: Final = {"trusted_proxy_ranges": ["172.16.0.0/12"]}
    assert signup_source_hash(_request(DOCKER_GATEWAY, "198.51.100.1"), native) == signup_source_hash(
        _request(DOCKER_GATEWAY, "198.51.100.2"), native
    )


def test_ipv6_clients_in_one_64_share_a_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", "172.16.0.0/12")
    first: Final = signup_source_hash(_request(DOCKER_GATEWAY, "2001:db8:1:2::1"), {})
    assert first == signup_source_hash(_request(DOCKER_GATEWAY, "2001:db8:1:2:ffff::9"), {})
    assert first != signup_source_hash(_request(DOCKER_GATEWAY, "2001:db8:1:3::1"), {})


@pytest.mark.parametrize(("configured", "expected"), (("", 60), ("25", 25), ("0", 60), ("-3", 60), ("ten", 60)))
def test_the_global_hourly_limit_accepts_only_positive_integers(
    monkeypatch: pytest.MonkeyPatch, configured: str, expected: int
) -> None:
    monkeypatch.setenv("RETAIL_SIGNUP_GLOBAL_HOURLY_LIMIT", configured)
    assert global_hourly_limit() == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("override", "settings"),
    (("172.16.0.0/12", NO_BREACH_CHECK), ("", {**NO_BREACH_CHECK, "trusted_proxy_ranges": ["172.16.0.0/12"]})),
)
async def test_clients_behind_the_reverse_proxy_get_their_own_source_budget(
    monkeypatch: pytest.MonkeyPatch, override: str, settings: Mapping[str, object]
) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", override)
    monkeypatch.setenv("RETAIL_SIGNUP_GLOBAL_HOURLY_LIMIT", "100")
    database: Final = _SignupDatabase()
    async with _client(database, DOCKER_GATEWAY, settings) as client:
        first_client: Final = [await _sign_up(client, f"a{n}@example.com", "198.51.100.1") for n in range(6)]
        second_client: Final = await _sign_up(client, "b@example.com", "198.51.100.2")
    assert first_client == [201] * 5 + [429]
    assert second_client == 201


@pytest.mark.asyncio
async def test_the_global_cap_stops_sign_ups_spread_across_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETAIL_TRUSTED_PROXY_RANGES", "172.16.0.0/12")
    monkeypatch.setenv("RETAIL_SIGNUP_GLOBAL_HOURLY_LIMIT", "6")
    database: Final = _SignupDatabase()
    async with _client(database, DOCKER_GATEWAY) as client:
        flooding: Final = [await _sign_up(client, f"a{n}@example.com", "198.51.100.1") for n in range(7)]
        within_cap: Final = await _sign_up(client, "b@example.com", "198.51.100.2")
        over_cap: Final = await _sign_up(client, "c@example.com", "198.51.100.3")
    assert flooding == [201] * 5 + [429] * 2
    assert (within_cap, over_cap) == (201, 429)
    assert database.emails == {f"a{n}@example.com" for n in range(5)} | {"b@example.com"}


@pytest.mark.asyncio
@pytest.mark.parametrize("password", ("all-lowercase-password", "ALL-UPPERCASE-PASSWORD", "NoDigitsOrSymbolsHere"))
async def test_a_password_outside_the_policy_is_refused_without_spending_the_budget(
    monkeypatch: pytest.MonkeyPatch, password: str
) -> None:
    monkeypatch.delenv("RETAIL_TRUSTED_PROXY_RANGES", raising=False)
    database: Final = _SignupDatabase()
    async with _client(database, "192.0.2.10") as client:
        response: Final = await client.post("/retail/signup", json={"email": "a@example.com", "password": password})
    assert response.status_code == 400
    assert "Password does not meet the required policy" in response.json()["detail"]
    assert database.attempts == {} and database.emails == set()


@pytest.mark.asyncio
async def test_a_breached_password_is_refused_and_no_account_is_created(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RETAIL_TRUSTED_PROXY_RANGES", raising=False)
    database: Final = _SignupDatabase()
    async with _client(database, "192.0.2.10", settings={}, hibp=_HibpReportingEveryPasswordBreached()) as client:
        response: Final = await client.post(
            "/retail/signup", json={"email": "a@example.com", "password": STRONG_PASSWORD}
        )
    assert response.status_code == 400
    assert "known data breaches" in response.json()["detail"]
    assert database.emails == set()
