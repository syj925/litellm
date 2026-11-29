from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from litellm.models.channel_group import LiteLLM_ChannelGroupTable
from litellm.models.organization import LiteLLM_OrganizationTable
from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.management_endpoints.channel_group_endpoints import (
    get_cache_evictor,
    get_channel_group_repository,
    get_org_discount_reader,
    get_router_deployments,
    router,
)
from litellm.proxy.management_endpoints.organization_endpoints import router as organization_router
from litellm.repositories.channel_group_repository import (
    ChannelGroupChanges,
    ChannelGroupFields,
    DuplicateGroup,
    OrganizationNotFound,
)

_NOW: Final = datetime(2026, 11, 29, 12, 0)


def _row(group_id: str, price_ratio: float = 1.0, is_builtin: bool = False) -> LiteLLM_ChannelGroupTable:
    return LiteLLM_ChannelGroupTable(
        group_id=group_id,
        display_name=group_id,
        price_ratio=price_ratio,
        is_builtin=is_builtin,
        created_at=_NOW,
        created_by="admin",
        updated_at=_NOW,
        updated_by="admin",
    )


class _FakeStore:
    def __init__(self) -> None:
        self.groups: dict[str, LiteLLM_ChannelGroupTable] = {
            "claude-official": _row("claude-official", is_builtin=True),
            "aws-bedrock": _row("aws-bedrock", price_ratio=1.5, is_builtin=True),
        }
        self.keys_in_group: dict[str, int] = {}
        self.discounts: dict[str, float] = {"org-1": 1.0}

    async def list_all(self) -> tuple[LiteLLM_ChannelGroupTable, ...]:
        return tuple(self.groups[group_id] for group_id in sorted(self.groups))

    async def find(self, group_id: str) -> LiteLLM_ChannelGroupTable | None:
        return self.groups.get(group_id)

    async def create_group(
        self, group_id: str, fields: ChannelGroupFields, created_by: str
    ) -> LiteLLM_ChannelGroupTable | DuplicateGroup:
        if group_id in self.groups:
            return DuplicateGroup(group_id)
        created: Final = _row(group_id, price_ratio=fields.price_ratio).model_copy(
            update={"display_name": fields.display_name, "description": fields.description, "created_by": created_by}
        )
        self.groups[group_id] = created
        return created

    async def update_group(
        self, group_id: str, changes: ChannelGroupChanges, updated_by: str
    ) -> LiteLLM_ChannelGroupTable | None:
        existing: Final = self.groups.get(group_id)
        if existing is None:
            return None
        updated: Final = existing.model_copy(update={**changes.columns(), "updated_by": updated_by})
        self.groups[group_id] = updated
        return updated

    async def delete_group(self, group_id: str) -> LiteLLM_ChannelGroupTable | None:
        return self.groups.pop(group_id, None)

    async def key_count(self, group_id: str) -> int:
        return self.keys_in_group.get(group_id, 0)

    async def seed_builtins(self, actor: str) -> None:
        return None

    async def set_org_discount(
        self, organization_id: str, discount_multiplier: float, updated_by: str
    ) -> LiteLLM_OrganizationTable | OrganizationNotFound:
        if organization_id not in self.discounts:
            return OrganizationNotFound(organization_id)
        self.discounts[organization_id] = discount_multiplier
        return LiteLLM_OrganizationTable(
            organization_id=organization_id,
            budget_id="budget-1",
            created_by="admin",
            updated_by=updated_by,
            discount_multiplier=discount_multiplier,
        )


def _deployment(model_name: str, provider_model: str, *groups: str, **pricing: float) -> Mapping[str, object]:
    return {
        "model_name": model_name,
        "litellm_params": {"model": provider_model, **pricing},
        "model_info": {"id": f"{model_name}-{provider_model}", "access_groups": list(groups)},
    }


@dataclass
class _Harness:
    client: TestClient
    store: _FakeStore
    deployments: list[Mapping[str, object]]
    evicted: list[str] = field(default_factory=list)


def _resolve_auth(request: Request) -> UserAPIKeyAuth:
    role: Final = LitellmUserRoles(request.headers.get("x-user-role", LitellmUserRoles.PROXY_ADMIN.value))
    return UserAPIKeyAuth(user_id="admin", user_role=role, api_key="sk-test", org_id=request.headers.get("x-org-id"))


@pytest.fixture
def harness() -> Iterator[_Harness]:
    store: Final = _FakeStore()
    app: Final = FastAPI()
    app.include_router(router)
    app.include_router(organization_router)
    built: Final = _Harness(
        client=TestClient(app),
        store=store,
        deployments=[
            _deployment("claude-sonnet-5-5", "bedrock/us.anthropic.claude-sonnet-5-5", "aws-bedrock"),
            _deployment("claude-sonnet-5-5", "anthropic/claude-sonnet-5-5", "claude-official"),
        ],
    )

    async def evict(cache_keys: Sequence[str]) -> None:
        built.evicted.extend(cache_keys)

    async def org_discount(organization_id: str) -> float | None:
        return store.discounts.get(organization_id)

    app.dependency_overrides[get_channel_group_repository] = lambda: store
    app.dependency_overrides[get_cache_evictor] = lambda: evict
    app.dependency_overrides[get_router_deployments] = lambda: lambda: tuple(built.deployments)
    app.dependency_overrides[get_org_discount_reader] = lambda: org_discount
    app.dependency_overrides[user_api_key_auth] = _resolve_auth
    with built.client:
        yield built


@pytest.mark.parametrize("role", [LitellmUserRoles.INTERNAL_USER, LitellmUserRoles.ORG_ADMIN])
def test_only_a_proxy_admin_can_change_channel_groups(harness: _Harness, role: LitellmUserRoles) -> None:
    headers: Final = {"x-user-role": role.value}

    created: Final = harness.client.post(
        "/channel_group/new", json={"group_id": "vertex", "display_name": "Vertex"}, headers=headers
    )
    updated: Final = harness.client.post(
        "/channel_group/update", json={"group_id": "aws-bedrock", "price_ratio": 0.01}, headers=headers
    )
    deleted: Final = harness.client.post("/channel_group/delete", json={"group_id": "aws-bedrock"}, headers=headers)

    assert (created.status_code, updated.status_code, deleted.status_code) == (403, 403, 403)
    assert sorted(harness.store.groups) == ["aws-bedrock", "claude-official"]
    assert harness.store.groups["aws-bedrock"].price_ratio == 1.5


def test_a_new_group_is_created_once(harness: _Harness) -> None:
    body: Final = {"group_id": "vertex", "display_name": "Vertex", "price_ratio": 1.1}

    created: Final = harness.client.post("/channel_group/new", json=body)

    assert created.status_code == 200, created.text
    assert created.json()["price_ratio"] == 1.1
    assert harness.client.post("/channel_group/new", json=body).status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"group_id": "vertex", "display_name": "Vertex", "price_ratio": 0},
        {"group_id": "vertex", "display_name": "Vertex", "price_ratio": 100.5},
        {"group_id": "Vertex Group", "display_name": "Vertex"},
        {"group_id": "vertex", "display_name": "Vertex", "is_builtin": True},
    ],
)
def test_group_ids_and_ratios_are_validated(harness: _Harness, body: dict[str, object]) -> None:
    assert harness.client.post("/channel_group/new", json=body).status_code == 422
    assert "vertex" not in harness.store.groups


def test_an_update_writes_only_the_named_fields_and_evicts_the_cached_group(harness: _Harness) -> None:
    response: Final = harness.client.post("/channel_group/update", json={"group_id": "aws-bedrock", "price_ratio": 2})

    assert response.status_code == 200, response.text
    assert response.json()["price_ratio"] == 2
    assert response.json()["display_name"] == "aws-bedrock"
    assert harness.evicted == ["channel_group:aws-bedrock"]


def test_a_built_in_group_cannot_be_deleted(harness: _Harness) -> None:
    harness.deployments.clear()

    response: Final = harness.client.post("/channel_group/delete", json={"group_id": "claude-official"})

    assert response.status_code == 400
    assert "claude-official" in harness.store.groups


@pytest.mark.parametrize(("keys", "deployment_groups"), [(1, ()), (0, ("vertex",))])
def test_a_group_a_key_or_deployment_uses_cannot_be_deleted(
    harness: _Harness, keys: int, deployment_groups: tuple[str, ...]
) -> None:
    assert (
        harness.client.post("/channel_group/new", json={"group_id": "vertex", "display_name": "V"}).status_code == 200
    )
    harness.store.keys_in_group["vertex"] = keys
    harness.deployments.append(_deployment("claude-sonnet-5-5", "vertex_ai/claude-sonnet-5-5", *deployment_groups))

    response: Final = harness.client.post("/channel_group/delete", json={"group_id": "vertex"})

    assert response.status_code == 409
    assert response.json()["detail"]["key_count"] == keys
    assert response.json()["detail"]["deployment_count"] == len(deployment_groups)
    assert "vertex" in harness.store.groups


def test_an_unused_custom_group_is_deleted_and_evicted(harness: _Harness) -> None:
    assert (
        harness.client.post("/channel_group/new", json={"group_id": "vertex", "display_name": "V"}).status_code == 200
    )

    response: Final = harness.client.post("/channel_group/delete", json={"group_id": "vertex"})

    assert response.status_code == 200, response.text
    assert "vertex" not in harness.store.groups
    assert harness.evicted == ["channel_group:vertex"]


def test_the_list_counts_deployments_and_keys_and_flags_price_mismatches(harness: _Harness) -> None:
    harness.store.keys_in_group["aws-bedrock"] = 3
    harness.deployments.append(
        _deployment("my-model", "bedrock/amazon.nova-pro-v1:0", "aws-bedrock", input_cost_per_token=1e-6)
    )
    harness.deployments.append(
        _deployment("my-model", "openai/gpt-6.1-sol", "claude-official", input_cost_per_token=2e-6)
    )

    listed: Final = {group["group_id"]: group for group in harness.client.get("/channel_group/list").json()}

    bedrock: Final = listed["aws-bedrock"]
    assert bedrock["model_names"] == ["claude-sonnet-5-5", "my-model"]
    assert bedrock["deployment_count"] == 2
    assert bedrock["key_count"] == 3
    assert bedrock["price_mismatch_models"] == ["my-model"]


def test_the_list_is_for_admin_viewers_only(harness: _Harness) -> None:
    response: Final = harness.client.get(
        "/channel_group/list", headers={"x-user-role": LitellmUserRoles.INTERNAL_USER.value}
    )

    assert response.status_code == 403


def test_the_catalog_shows_each_group_at_the_callers_org_discount(harness: _Harness) -> None:
    harness.store.discounts["org-1"] = 0.8

    catalog: Final = harness.client.get(
        "/channel_group/catalog", headers={"x-user-role": LitellmUserRoles.INTERNAL_USER.value, "x-org-id": "org-1"}
    ).json()

    assert catalog["organization_id"] == "org-1"
    assert catalog["discount_multiplier"] == 0.8
    groups: Final = {group["group_id"]: group for group in catalog["groups"]}
    assert groups["aws-bedrock"]["effective_multiplier"] == pytest.approx(1.5 * 0.8)
    assert groups["claude-official"]["effective_multiplier"] == pytest.approx(0.8)
    assert groups["aws-bedrock"]["model_names"] == ["claude-sonnet-5-5"]


def test_a_caller_outside_any_org_sees_the_plain_ratios(harness: _Harness) -> None:
    catalog: Final = harness.client.get(
        "/channel_group/catalog", headers={"x-user-role": LitellmUserRoles.INTERNAL_USER.value}
    ).json()

    assert catalog["discount_multiplier"] == 1.0
    assert {group["group_id"]: group["effective_multiplier"] for group in catalog["groups"]} == {
        "aws-bedrock": 1.5,
        "claude-official": 1.0,
    }


@pytest.mark.parametrize("role", [LitellmUserRoles.ORG_ADMIN, LitellmUserRoles.INTERNAL_USER])
def test_only_a_proxy_admin_can_set_an_org_discount(harness: _Harness, role: LitellmUserRoles) -> None:
    response: Final = harness.client.post(
        "/organization/discount",
        json={"organization_id": "org-1", "discount_multiplier": 0.1},
        headers={"x-user-role": role.value, "x-org-id": "org-1"},
    )

    assert response.status_code == 403
    assert harness.store.discounts["org-1"] == 1.0


def test_a_proxy_admin_sets_an_org_discount_and_evicts_the_cached_org(harness: _Harness) -> None:
    response: Final = harness.client.post(
        "/organization/discount", json={"organization_id": "org-1", "discount_multiplier": 0.9}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"organization_id": "org-1", "discount_multiplier": 0.9}
    assert harness.store.discounts["org-1"] == 0.9
    assert harness.evicted == ["org_id:org-1", "org_id:org-1:with_budget"]


@pytest.mark.parametrize(
    ("body", "status_code"),
    [
        ({"organization_id": "org-1", "discount_multiplier": 0}, 422),
        ({"organization_id": "org-1", "discount_multiplier": 10.5}, 422),
        ({"organization_id": "no-such-org", "discount_multiplier": 0.9}, 404),
    ],
)
def test_an_org_discount_is_bounded_and_needs_an_org(
    harness: _Harness, body: dict[str, object], status_code: int
) -> None:
    assert harness.client.post("/organization/discount", json=body).status_code == status_code
    assert harness.store.discounts == {"org-1": 1.0}
