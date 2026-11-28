import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable, TierModelLimit
from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.hooks.org_tier_rate_limits import TierPeaks
from litellm.proxy.management_endpoints.rate_limit_tier_endpoints import (
    get_cache_evictor,
    get_clock,
    get_caller_organizations,
    get_rate_limit_tier_repository,
    get_tier_peak_reader,
    router,
)
from litellm.repositories.rate_limit_tier_repository import (
    DuplicateTier,
    OrganizationNotFound,
    OrganizationTierView,
    TierChanges,
    TierFields,
)

_NOW: Final = datetime(2026, 11, 28, 12, 0)


class _FakeStore:
    def __init__(self, organizations: dict[str, str | None]) -> None:
        self.tiers: dict[str, LiteLLM_RateLimitTierTable] = {}
        self.organizations = organizations
        self.overrides: dict[str, dict[str, TierModelLimit]] = {}
        self.spend: dict[str, float] = {}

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
            min_lifetime_spend=fields.min_lifetime_spend,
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

    def _view(self, organization_id: str) -> OrganizationTierView:
        return OrganizationTierView(
            organization_id=organization_id,
            tier_id=self.organizations[organization_id],
            overrides=self.overrides.get(organization_id, {}),
        )

    async def organization_tier_view(self, organization_id: str) -> OrganizationTierView | OrganizationNotFound:
        if organization_id not in self.organizations:
            return OrganizationNotFound(organization_id)
        return self._view(organization_id)

    async def organization_tier_views(self) -> tuple[OrganizationTierView, ...]:
        return tuple(self._view(org) for org in self.organizations)

    async def set_organization_overrides(
        self, organization_id: str, overrides: Mapping[str, TierModelLimit], updated_by: str
    ) -> bool:
        self.overrides[organization_id] = dict(overrides)
        return True

    async def lifetime_spend(self, organization_ids: Sequence[str]) -> Mapping[str, float]:
        return {org: self.spend[org] for org in organization_ids if org in self.spend}

    async def organization_aliases(self, organization_ids: Sequence[str]) -> Mapping[str, str]:
        return {org: f"{org} alias" for org in organization_ids}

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
    org_roles: Final = request.headers.get("x-org-roles", "")
    return UserAPIKeyAuth(user_id="admin", user_role=role, api_key="sk-test", metadata={"org_roles": org_roles})


async def _caller_organizations(user_api_key_dict: UserAPIKeyAuth) -> Mapping[str, str]:
    pairs: Final = (entry.split(":") for entry in user_api_key_dict.metadata["org_roles"].split(",") if entry)
    return {org: role for org, role in pairs}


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
    app.dependency_overrides[get_caller_organizations] = lambda: _caller_organizations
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


def _usage(harness: _Harness, organization_id: str, **headers: str):
    return harness.client.get(
        "/rate_limit_tier/organization_usage", params={"organization_id": organization_id}, headers=headers
    )


def _set_limits(harness: _Harness, model: str, limits: dict[str, int] | None, **headers: str):
    return harness.client.post(
        "/rate_limit_tier/organization_limits",
        json={"organization_id": "org-a", "model": model, "limits": limits},
        headers=headers,
    )


_MEMBER: Final = {"x-user-role": LitellmUserRoles.INTERNAL_USER.value, "x-org-roles": "org-a:member"}
_ORG_ADMIN: Final = {"x-user-role": LitellmUserRoles.INTERNAL_USER.value, "x-org-roles": "org-a:admin"}


def test_organization_usage_reports_each_limit_with_its_peak_including_models_on_default_limits(
    harness: _Harness,
) -> None:
    _create(harness)
    harness.store.organizations["org-a"] = "tier_1"
    harness.peaks["org-a"] = {("claude-opus", "otpm"): 2000, ("unlisted", "rpm"): 5}

    response: Final = _usage(harness, "org-a")

    assert response.status_code == 200, response.text
    assert response.json()["tier"]["tier_id"] == "tier_1"
    assert response.json()["models"] == [
        {
            "model": "claude-opus",
            "uses_default_limits": False,
            "metrics": [
                {"metric": "rpm", "limit": 50, "tier_limit": 50, "peak_utilization_bps": 0, "peak_used": 0},
                {"metric": "itpm", "limit": 30000, "tier_limit": 30000, "peak_utilization_bps": 0, "peak_used": 0},
                {"metric": "otpm", "limit": 8000, "tier_limit": 8000, "peak_utilization_bps": 2500, "peak_used": 2000},
            ],
        },
        {
            "model": "unlisted",
            "uses_default_limits": True,
            "metrics": [{"metric": "rpm", "limit": 5, "tier_limit": 5, "peak_utilization_bps": 10_000, "peak_used": 5}],
        },
    ]


def test_organization_usage_shows_lifetime_spend_and_the_next_tier_on_the_spend_ladder(harness: _Harness) -> None:
    _create(harness, {**_TIER_1, "min_lifetime_spend": 0})
    _create(harness, {"tier_id": "tier_2", "tier_alias": "Tier 2", "min_lifetime_spend": 100})
    _create(harness, {"tier_id": "enterprise"})
    harness.store.organizations.update({"org-a": "tier_1", "org-b": "enterprise"})
    harness.store.spend["org-a"] = 42.5

    on_ladder: Final = _usage(harness, "org-a").json()
    manual: Final = _usage(harness, "org-b").json()

    assert on_ladder["lifetime_spend"] == 42.5
    assert on_ladder["next_tier"] == {"tier_id": "tier_2", "tier_alias": "Tier 2", "min_lifetime_spend": 100.0}
    assert manual["next_tier"] is None


def test_organization_usage_is_readable_by_members_only_and_marks_who_can_edit(harness: _Harness) -> None:
    without_tier: Final = _usage(harness, "org-b")
    assert without_tier.status_code == 200
    assert without_tier.json()["tier"] is None and without_tier.json()["models"] == []

    assert _usage(harness, "org-a", **_MEMBER).json()["can_edit_limits"] is False
    assert _usage(harness, "org-a", **_ORG_ADMIN).json()["can_edit_limits"] is True
    assert _usage(harness, "org-a").json()["can_edit_limits"] is True
    assert _usage(harness, "org-b", **_MEMBER).status_code == 403
    assert _usage(harness, "no-such-org").status_code == 404


def test_an_org_admin_lowers_a_models_limits_within_the_tier_and_the_usage_reflects_it(harness: _Harness) -> None:
    _create(harness)
    harness.store.organizations["org-a"] = "tier_1"

    harness.peaks["org-a"] = {("claude-opus", "rpm"): 21}

    lowered: Final = _set_limits(harness, "claude-opus", {"rpm": 10}, **_ORG_ADMIN)

    assert lowered.status_code == 200, lowered.text
    opus_rpm: Final = lowered.json()["models"][0]["metrics"][0]
    assert (opus_rpm["limit"], opus_rpm["tier_limit"]) == (10, 50)
    assert (opus_rpm["peak_used"], opus_rpm["peak_utilization_bps"]) == (21, 10_000)
    assert harness.store.overrides["org-a"] == {"claude-opus": TierModelLimit(rpm=10)}
    assert harness.evicted == ["org_id:org-a", "org_id:org-a:with_budget"]

    assert _set_limits(harness, "claude-opus", None, **_ORG_ADMIN).status_code == 200
    assert harness.store.overrides["org-a"] == {}


@pytest.mark.parametrize(
    ("model", "limits", "headers", "status"),
    [
        ("claude-opus", {"rpm": 51}, _ORG_ADMIN, 400),
        ("claude-opus", {"rpm": 10}, _MEMBER, 403),
        ("claude-opus", {"rpm": 10}, {"x-user-role": LitellmUserRoles.INTERNAL_USER.value}, 403),
    ],
)
def test_org_limits_cannot_be_raised_or_changed_by_a_plain_member(
    harness: _Harness, model: str, limits: dict[str, int], headers: dict[str, str], status: int
) -> None:
    _create(harness)
    harness.store.organizations["org-a"] = "tier_1"

    assert _set_limits(harness, model, limits, **headers).status_code == status
    assert harness.store.overrides.get("org-a", {}) == {}


def test_org_limits_need_a_tier_that_covers_the_model(harness: _Harness) -> None:
    _create(harness, {"tier_id": "tier_x", "model_limits": {"claude-opus": {"rpm": 5}}})

    assert _set_limits(harness, "claude-opus", {"rpm": 1}).status_code == 400
    harness.store.organizations["org-a"] = "tier_x"
    assert _set_limits(harness, "other-model", {"rpm": 1}).status_code == 400


def test_my_organizations_lists_the_callers_orgs_with_who_can_edit(harness: _Harness) -> None:
    response: Final = harness.client.get(
        "/rate_limit_tier/my_organizations",
        headers={"x-user-role": LitellmUserRoles.INTERNAL_USER.value, "x-org-roles": "org-b:member,org-a:admin"},
    )

    assert response.json() == [
        {"organization_id": "org-a", "organization_alias": "org-a alias", "can_edit_limits": True},
        {"organization_id": "org-b", "organization_alias": "org-b alias", "can_edit_limits": False},
    ]


def test_running_auto_upgrades_by_hand_is_admin_only_and_moves_qualifying_orgs(harness: _Harness) -> None:
    _create(harness, {"tier_id": "tier_1", "min_lifetime_spend": 0})
    _create(harness, {"tier_id": "tier_2", "min_lifetime_spend": 100})
    harness.store.organizations["org-a"] = "tier_1"
    harness.store.spend["org-a"] = 150

    assert harness.client.post("/rate_limit_tier/run_auto_upgrades", json={}, headers=_ORG_ADMIN).status_code == 403
    preview: Final = harness.client.post("/rate_limit_tier/run_auto_upgrades", json={"dry_run": True}).json()
    assert {"organization_id": "org-a", "from_tier_id": "tier_1", "to_tier_id": "tier_2"} in preview
    assert harness.store.organizations["org-a"] == "tier_1"

    upgrades: Final = harness.client.post("/rate_limit_tier/run_auto_upgrades", json={}).json()

    assert {"organization_id": "org-a", "from_tier_id": "tier_1", "to_tier_id": "tier_2"} in upgrades
    assert harness.store.organizations["org-a"] == "tier_2"
