import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable
from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.hooks.org_tier_rate_limits import TierPeaks
from litellm.proxy.management_endpoints.rate_limit_tier_endpoints import (
    get_cache_evictor,
    get_clock,
    get_org_access_check,
    get_rate_limit_tier_repository,
    get_tier_peak_reader,
    router,
)
from litellm.repositories.rate_limit_tier_repository import (
    DuplicateTier,
    OrganizationNotFound,
    TierChanges,
    TierFields,
)

_NOW: Final = datetime(2026, 11, 28, 12, 0)


class _FakeStore:
    def __init__(self, organizations: dict[str, str | None]) -> None:
        self.tiers: dict[str, LiteLLM_RateLimitTierTable] = {}
        self.organizations = organizations

    async def list_all(self) -> tuple[LiteLLM_RateLimitTierTable, ...]:
        return tuple(self.tiers[tier_id] for tier_id in sorted(self.tiers))

    async def find_by_id(self, id_value: str) -> LiteLLM_RateLimitTierTable | None:
        return self.tiers.get(id_value)

    async def create_tier(
        self, tier_id: str, fields: TierFields, created_by: str
    ) -> LiteLLM_RateLimitTierTable | DuplicateTier:
        if tier_id in self.tiers:
            return DuplicateTier(tier_id=tier_id)
        tier = LiteLLM_RateLimitTierTable(
            tier_id=tier_id,
            tier_alias=fields.tier_alias,
            description=fields.description,
            model_limits=fields.model_limits,
            default_limits=fields.default_limits,
            created_at=_NOW,
            created_by=created_by,
            updated_at=_NOW,
            updated_by=created_by,
        )
        self.tiers[tier_id] = tier
        return tier

    async def update_tier(
        self, tier_id: str, changes: TierChanges, updated_by: str
    ) -> LiteLLM_RateLimitTierTable | None:
        existing = self.tiers.get(tier_id)
        if existing is None:
            return None
        updated = LiteLLM_RateLimitTierTable.model_validate(
            {**existing.model_dump(), **_decoded(changes.columns()), "updated_by": updated_by}
        )
        self.tiers[tier_id] = updated
        return updated

    async def delete_tier(self, tier_id: str) -> LiteLLM_RateLimitTierTable | None:
        deleted = self.tiers.pop(tier_id, None)
        if deleted is not None:
            self.organizations.update({org: None for org, tier in self.organizations.items() if tier == tier_id})
        return deleted

    async def assign_organization(self, organization_id: str, tier_id: str | None, updated_by: str) -> bool:
        if organization_id not in self.organizations:
            return False
        self.organizations[organization_id] = tier_id
        return True

    async def organization_tier_id(self, organization_id: str) -> str | None | OrganizationNotFound:
        if organization_id not in self.organizations:
            return OrganizationNotFound(organization_id)
        return self.organizations[organization_id]

    async def organization_ids_on_tier(self, tier_id: str) -> tuple[str, ...]:
        return tuple(org for org, tier in self.organizations.items() if tier == tier_id)


def _decoded(columns: Mapping[str, object]) -> dict[str, object]:
    return {
        column: json.loads(value) if column in ("model_limits", "default_limits") and isinstance(value, str) else value
        for column, value in columns.items()
    }


@dataclass
class _Harness:
    client: TestClient
    store: _FakeStore
    evicted: list[str] = field(default_factory=list)
    peaks: dict[str, TierPeaks] = field(default_factory=dict)


class _PeakReader:
    def __init__(self, harness_peaks: dict[str, TierPeaks]) -> None:
        self._peaks = harness_peaks

    async def peaks(self, org_id: str, now: datetime) -> TierPeaks:
        assert now == _NOW
        return self._peaks.get(org_id, {})


def _resolve_auth(request: Request) -> UserAPIKeyAuth:
    role: Final = LitellmUserRoles(request.headers.get("x-user-role", LitellmUserRoles.PROXY_ADMIN.value))
    return UserAPIKeyAuth(user_id="admin", user_role=role, api_key="sk-test")


async def _org_access(organization_id: str, user_api_key_dict: UserAPIKeyAuth) -> None:
    if organization_id == "org-forbidden":
        raise HTTPException(status_code=403, detail="You do not have access to this organization")


@pytest.fixture
def harness() -> Iterator[_Harness]:
    store: Final = _FakeStore({"org-a": None, "org-b": None, "org-forbidden": None})
    app: Final = FastAPI()
    app.include_router(router)
    built: Final = _Harness(client=TestClient(app), store=store)

    async def evict(cache_keys: Sequence[str]) -> None:
        built.evicted.extend(cache_keys)

    app.dependency_overrides[get_rate_limit_tier_repository] = lambda: store
    app.dependency_overrides[get_cache_evictor] = lambda: evict
    app.dependency_overrides[get_tier_peak_reader] = lambda: _PeakReader(built.peaks)
    app.dependency_overrides[get_org_access_check] = lambda: _org_access
    app.dependency_overrides[get_clock] = lambda: lambda: _NOW
    app.dependency_overrides[user_api_key_auth] = _resolve_auth
    with built.client:
        yield built


_TIER_1: Final = {
    "tier_id": "tier_1",
    "tier_alias": "Tier 1",
    "model_limits": {"claude-opus": {"rpm": 50, "itpm": 30000, "otpm": 8000}},
    "default_limits": {"rpm": 5},
}


def _create(harness: _Harness, body: dict[str, object] = _TIER_1) -> dict[str, object]:
    response: Final = harness.client.post("/rate_limit_tier/new", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_admin_creates_a_tier_and_a_second_tier_with_the_same_id_is_refused(harness: _Harness) -> None:
    created: Final = _create(harness)

    assert created["model_limits"] == {"claude-opus": {"rpm": 50, "itpm": 30000, "otpm": 8000}}
    assert created["default_limits"] == {"rpm": 5, "itpm": None, "otpm": None}
    assert harness.client.post("/rate_limit_tier/new", json=_TIER_1).status_code == 400
    assert [tier["tier_id"] for tier in harness.client.get("/rate_limit_tier/list").json()] == ["tier_1"]


@pytest.mark.parametrize(
    "body",
    [
        {"tier_id": "has space"},
        {"tier_id": "tier_x", "model_limits": {"m": {"rpm": 0}}},
        {"tier_id": "tier_x", "default_limits": {"otpm": -1}},
    ],
)
def test_tier_ids_and_limits_are_validated(harness: _Harness, body: dict[str, object]) -> None:
    assert harness.client.post("/rate_limit_tier/new", json=body).status_code == 422


@pytest.mark.parametrize("role", [LitellmUserRoles.INTERNAL_USER, LitellmUserRoles.PROXY_ADMIN_VIEW_ONLY])
def test_only_a_proxy_admin_can_change_tiers(harness: _Harness, role: LitellmUserRoles) -> None:
    _create(harness)
    headers: Final = {"x-user-role": role.value}

    assert harness.client.post("/rate_limit_tier/new", json={"tier_id": "x"}, headers=headers).status_code == 403
    assert (
        harness.client.post("/rate_limit_tier/update", json={"tier_id": "tier_1"}, headers=headers).status_code == 403
    )
    assert (
        harness.client.post(
            "/rate_limit_tier/assign", json={"organization_id": "org-a", "tier_id": "tier_1"}, headers=headers
        ).status_code
        == 403
    )
    assert harness.store.organizations["org-a"] is None


def test_update_writes_only_the_named_fields_and_evicts_the_cached_tier(harness: _Harness) -> None:
    _create(harness)

    response: Final = harness.client.post(
        "/rate_limit_tier/update", json={"tier_id": "tier_1", "model_limits": {"claude-haiku": {"rpm": 100}}}
    )

    assert response.status_code == 200, response.text
    assert response.json()["model_limits"] == {"claude-haiku": {"rpm": 100, "itpm": None, "otpm": None}}
    assert response.json()["tier_alias"] == "Tier 1"
    assert response.json()["default_limits"] == {"rpm": 5, "itpm": None, "otpm": None}
    assert harness.evicted == ["rate_limit_tier:tier_1"]


def test_assigning_a_tier_checks_both_sides_exist_and_evicts_the_cached_org(harness: _Harness) -> None:
    _create(harness)

    assert (
        harness.client.post(
            "/rate_limit_tier/assign", json={"organization_id": "org-a", "tier_id": "no-such-tier"}
        ).status_code
        == 404
    )
    assert (
        harness.client.post(
            "/rate_limit_tier/assign", json={"organization_id": "no-such-org", "tier_id": "tier_1"}
        ).status_code
        == 404
    )
    assert harness.evicted == []

    assigned: Final = harness.client.post(
        "/rate_limit_tier/assign", json={"organization_id": "org-a", "tier_id": "tier_1"}
    )
    assert assigned.status_code == 200, assigned.text
    assert harness.store.organizations["org-a"] == "tier_1"
    assert harness.evicted == ["org_id:org-a", "org_id:org-a:with_budget"]

    assert (
        harness.client.post("/rate_limit_tier/assign", json={"organization_id": "org-a", "tier_id": None}).status_code
        == 200
    )
    assert harness.store.organizations["org-a"] is None


def test_deleting_a_tier_evicts_it_and_every_org_that_was_on_it(harness: _Harness) -> None:
    _create(harness)
    harness.store.organizations.update({"org-a": "tier_1", "org-b": "tier_1"})

    response: Final = harness.client.post("/rate_limit_tier/delete", json={"tier_id": "tier_1"})

    assert response.status_code == 200, response.text
    assert set(harness.evicted) == {
        "rate_limit_tier:tier_1",
        "org_id:org-a",
        "org_id:org-a:with_budget",
        "org_id:org-b",
        "org_id:org-b:with_budget",
    }
    assert harness.client.post("/rate_limit_tier/delete", json={"tier_id": "tier_1"}).status_code == 404


def test_organization_usage_reports_each_limit_with_its_peak_including_models_on_default_limits(
    harness: _Harness,
) -> None:
    _create(harness)
    harness.store.organizations["org-a"] = "tier_1"
    harness.peaks["org-a"] = {("claude-opus", "otpm"): 2500, ("unlisted", "rpm"): 10_000}

    response: Final = harness.client.get("/rate_limit_tier/organization_usage", params={"organization_id": "org-a"})

    assert response.status_code == 200, response.text
    assert response.json()["tier"]["tier_id"] == "tier_1"
    assert response.json()["models"] == [
        {
            "model": "claude-opus",
            "uses_default_limits": False,
            "metrics": [
                {"metric": "rpm", "limit": 50, "peak_utilization_bps": 0, "peak_used": 0},
                {"metric": "itpm", "limit": 30000, "peak_utilization_bps": 0, "peak_used": 0},
                {"metric": "otpm", "limit": 8000, "peak_utilization_bps": 2500, "peak_used": 2000},
            ],
        },
        {
            "model": "unlisted",
            "uses_default_limits": True,
            "metrics": [{"metric": "rpm", "limit": 5, "peak_utilization_bps": 10_000, "peak_used": 5}],
        },
    ]


def test_organization_usage_is_empty_without_a_tier_and_respects_org_access(harness: _Harness) -> None:
    without_tier: Final = harness.client.get("/rate_limit_tier/organization_usage", params={"organization_id": "org-b"})
    assert without_tier.status_code == 200
    assert without_tier.json() == {"organization_id": "org-b", "tier": None, "models": []}

    assert (
        harness.client.get(
            "/rate_limit_tier/organization_usage", params={"organization_id": "org-forbidden"}
        ).status_code
        == 403
    )
    assert (
        harness.client.get("/rate_limit_tier/organization_usage", params={"organization_id": "no-such-org"}).status_code
        == 404
    )
