"""
Channel groups: named sets of deployments (the ones whose ``model_info.access_groups`` lists the group id) with the
price ratio a key in the group is billed at. A key in a group is only ever routed to the group's deployments.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from itertools import groupby
from typing import Annotated, Final, Protocol, TypeAlias

from fastapi import APIRouter, Depends, HTTPException, Query, status

from litellm.constants import LITELLM_PROXY_ADMIN_NAME
from litellm.models.channel_group import LiteLLM_ChannelGroupTable
from litellm.proxy._types import CommonProxyErrors, LitellmUserRoles, UserAPIKeyAuth, user_api_key_has_admin_view
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.management_helpers.channel_groups import Grouped, billing_multiplier, channel_group_cache_key
from litellm.proxy.utils import get_prisma_client_or_throw
from litellm.repositories.channel_group_repository import (
    ChannelGroupChanges,
    ChannelGroupFields,
    ChannelGroupRepository,
    ChannelGroupStore,
    DuplicateGroup,
    Keep,
    SetTo,
)
from litellm.router_utils.channel_group_filter import deployment_access_groups, in_channel_group
from litellm.router_utils.official_list_price import deployment_list_prices
from litellm.types.proxy.management_endpoints.channel_groups import (
    ChannelGroupAdminView,
    ChannelGroupCatalog,
    ChannelGroupCatalogEntry,
    DeleteChannelGroupRequest,
    NewChannelGroupRequest,
    UpdateChannelGroupRequest,
)

router: Final = APIRouter(prefix="/channel_group", tags=["channel groups"])
Auth: TypeAlias = Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)]
Deployment: TypeAlias = Mapping[str, object]


class CacheEvictor(Protocol):
    def __call__(self, cache_keys: Sequence[str], /) -> Awaitable[None]: ...


class OrgDiscountReader(Protocol):
    def __call__(self, organization_id: str, /) -> Awaitable[float | None]: ...


def get_channel_group_repository() -> ChannelGroupStore:
    return ChannelGroupRepository(get_prisma_client_or_throw(CommonProxyErrors.db_not_connected_error.value))


def get_cache_evictor() -> CacheEvictor:
    from litellm.proxy.common_utils.auth_cache_invalidation_pubsub import evict_and_broadcast
    from litellm.proxy.proxy_server import user_api_key_cache

    async def evict(cache_keys: Sequence[str]) -> None:
        await evict_and_broadcast(cache_keys=cache_keys, user_api_key_cache=user_api_key_cache)

    return evict


def get_router_deployments() -> Callable[[], Sequence[Deployment]]:
    from litellm.proxy.proxy_server import llm_router

    def deployments() -> Sequence[Deployment]:
        listed: Final = None if llm_router is None else llm_router.registry().deployments()
        return () if listed is None else tuple(listed)

    return deployments


def get_org_discount_reader() -> OrgDiscountReader:
    from litellm.proxy.auth.auth_checks import get_org_object_for_request
    from litellm.proxy.proxy_server import prisma_client, proxy_logging_obj, user_api_key_cache

    async def discount(organization_id: str) -> float | None:
        if prisma_client is None:
            return None
        org: Final = await get_org_object_for_request(
            org_id=organization_id,
            prisma_client=prisma_client,
            user_api_key_cache=user_api_key_cache,
            parent_otel_span=None,
            proxy_logging_obj=proxy_logging_obj,
        )
        return None if org is None else org.discount_multiplier

    return discount


Store: TypeAlias = Annotated[ChannelGroupStore, Depends(get_channel_group_repository)]
Evictor: TypeAlias = Annotated[CacheEvictor, Depends(get_cache_evictor)]
Deployments: TypeAlias = Annotated[Callable[[], Sequence[Deployment]], Depends(get_router_deployments)]
OrgDiscounts: TypeAlias = Annotated[OrgDiscountReader, Depends(get_org_discount_reader)]


def actor(user_api_key_dict: UserAPIKeyAuth) -> str:
    return user_api_key_dict.user_id or LITELLM_PROXY_ADMIN_NAME


def require_proxy_admin(user_api_key_dict: UserAPIKeyAuth, action: str) -> None:
    if user_api_key_dict.user_role != LitellmUserRoles.PROXY_ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"error": f"Only proxy admins can {action}"})


def _require_admin_view(user_api_key_dict: UserAPIKeyAuth) -> None:
    if not user_api_key_has_admin_view(user_api_key_dict):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail={"error": "Only proxy admins can list channel groups"}
        )


def _group_not_found(group_id: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": f"No channel group {group_id}"})


def _str_field(deployment: Deployment, field: str) -> str:
    value: Final = deployment.get(field)
    return value if isinstance(value, str) else ""


def model_names_in_group(deployments: Sequence[Deployment], group_id: str) -> tuple[str, ...]:
    return tuple(sorted({_str_field(d, "model_name") for d in deployments if in_channel_group(d, group_id)}))


def _grouped_deployments(deployments: Sequence[Deployment], group_ids: frozenset[str]) -> tuple[Deployment, ...]:
    return tuple(d for d in deployments if group_ids.intersection(deployment_access_groups(d)))


def price_mismatch_models(deployments: Sequence[Deployment], group_ids: frozenset[str]) -> frozenset[str]:
    """Model names whose deployments across all channel groups bill different per-token list prices."""
    by_name: Final = sorted(_grouped_deployments(deployments, group_ids), key=lambda d: _str_field(d, "model_name"))
    prices_by_name: Final = (
        (name, {deployment_list_prices(d) for d in named})
        for name, named in groupby(by_name, key=lambda d: _str_field(d, "model_name"))
    )
    return frozenset(name for name, prices in prices_by_name if len(prices) > 1)


async def _admin_view(
    group: LiteLLM_ChannelGroupTable,
    repository: ChannelGroupStore,
    deployments: Sequence[Deployment],
    mismatched: frozenset[str],
) -> ChannelGroupAdminView:
    model_names: Final = model_names_in_group(deployments, group.group_id)
    return ChannelGroupAdminView(
        group_id=group.group_id,
        display_name=group.display_name,
        description=group.description,
        price_ratio=group.price_ratio,
        is_builtin=group.is_builtin,
        created_at=group.created_at,
        created_by=group.created_by,
        updated_at=group.updated_at,
        updated_by=group.updated_by,
        model_names=model_names,
        deployment_count=sum(1 for d in deployments if in_channel_group(d, group.group_id)),
        key_count=await repository.key_count(group.group_id),
        price_mismatch_models=tuple(name for name in model_names if name in mismatched),
    )


@router.get("/list", response_model=tuple[ChannelGroupAdminView, ...])
async def list_channel_groups(
    user_api_key_dict: Auth, repository: Store, deployments: Deployments
) -> tuple[ChannelGroupAdminView, ...]:
    """Every channel group with the public model names and deployments in it, how many keys use it, and the model
    names whose deployments bill different list prices."""
    _require_admin_view(user_api_key_dict)
    groups: Final = await repository.list_all()
    listed: Final = deployments()
    mismatched: Final = price_mismatch_models(listed, frozenset(group.group_id for group in groups))
    return tuple([await _admin_view(group, repository, listed, mismatched) for group in groups])


@router.get("/info", response_model=ChannelGroupAdminView)
async def channel_group_info(
    user_api_key_dict: Auth, repository: Store, deployments: Deployments, group_id: Annotated[str, Query()]
) -> ChannelGroupAdminView:
    """One channel group, as `/channel_group/list` shows it."""
    _require_admin_view(user_api_key_dict)
    groups: Final = await repository.list_all()
    group: Final = next((g for g in groups if g.group_id == group_id), None)
    if group is None:
        raise _group_not_found(group_id)
    listed: Final = deployments()
    mismatched: Final = price_mismatch_models(listed, frozenset(g.group_id for g in groups))
    return await _admin_view(group, repository, listed, mismatched)


@router.post("/new", response_model=LiteLLM_ChannelGroupTable)
async def new_channel_group(
    request: NewChannelGroupRequest, user_api_key_dict: Auth, repository: Store
) -> LiteLLM_ChannelGroupTable:
    """Create a channel group. Its `group_id` is the access group a deployment lists in `model_info.access_groups`
    to join it, and every key in the group is billed at `price_ratio` times list price."""
    require_proxy_admin(user_api_key_dict, "change channel groups")
    created: Final = await repository.create_group(
        request.group_id,
        ChannelGroupFields(
            display_name=request.display_name, description=request.description, price_ratio=request.price_ratio
        ),
        actor(user_api_key_dict),
    )
    if isinstance(created, DuplicateGroup):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": f"Channel group {created.group_id} already exists; use /channel_group/update"},
        )
    return created


def _group_changes(request: UpdateChannelGroupRequest) -> ChannelGroupChanges:
    named: Final = request.model_fields_set
    return ChannelGroupChanges(
        display_name=SetTo(request.display_name)
        if "display_name" in named and request.display_name is not None
        else Keep(),
        description=SetTo(request.description) if "description" in named else Keep(),
        price_ratio=SetTo(request.price_ratio)
        if "price_ratio" in named and request.price_ratio is not None
        else Keep(),
    )


@router.post("/update", response_model=LiteLLM_ChannelGroupTable)
async def update_channel_group(
    request: UpdateChannelGroupRequest, user_api_key_dict: Auth, repository: Store, evict: Evictor
) -> LiteLLM_ChannelGroupTable:
    """Change a channel group's name, description or price ratio. Only the fields named in the request are written.
    Keys in the group are billed at a new ratio from their next request on."""
    require_proxy_admin(user_api_key_dict, "change channel groups")
    updated: Final = await repository.update_group(request.group_id, _group_changes(request), actor(user_api_key_dict))
    if updated is None:
        raise _group_not_found(request.group_id)
    await evict((channel_group_cache_key(request.group_id),))
    return updated


@router.post("/delete", response_model=LiteLLM_ChannelGroupTable)
async def delete_channel_group(
    request: DeleteChannelGroupRequest,
    user_api_key_dict: Auth,
    repository: Store,
    evict: Evictor,
    deployments: Deployments,
) -> LiteLLM_ChannelGroupTable:
    """Delete a channel group. Built-in groups can't be deleted, and neither can a group a key or deployment uses."""
    require_proxy_admin(user_api_key_dict, "change channel groups")
    group: Final = await repository.find(request.group_id)
    if group is None:
        raise _group_not_found(request.group_id)
    if group.is_builtin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": f"{group.group_id} is a built-in channel group and can't be deleted"},
        )
    key_count: Final = await repository.key_count(group.group_id)
    deployment_count: Final = sum(1 for d in deployments() if in_channel_group(d, group.group_id))
    if key_count or deployment_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": f"Channel group {group.group_id} is still used by {key_count} keys and "
                f"{deployment_count} deployments",
                "key_count": key_count,
                "deployment_count": deployment_count,
            },
        )
    deleted: Final = await repository.delete_group(group.group_id)
    if deleted is None:
        raise _group_not_found(request.group_id)
    await evict((channel_group_cache_key(group.group_id),))
    return deleted


@router.get("/catalog", response_model=ChannelGroupCatalog)
async def channel_group_catalog(
    user_api_key_dict: Auth, repository: Store, deployments: Deployments, org_discounts: OrgDiscounts
) -> ChannelGroupCatalog:
    """Every channel group a key can be created in, with the multiplier the caller's organization is billed at in
    each one (the group's price ratio times the organization's discount) and the model names it offers."""
    organization_id: Final = user_api_key_dict.org_id
    discount: Final = None if organization_id is None else await org_discounts(organization_id)
    listed: Final = deployments()
    return ChannelGroupCatalog(
        organization_id=organization_id,
        discount_multiplier=1.0 if discount is None else discount,
        groups=tuple(
            ChannelGroupCatalogEntry(
                group_id=group.group_id,
                display_name=group.display_name,
                description=group.description,
                price_ratio=group.price_ratio,
                effective_multiplier=billing_multiplier(Grouped(group), discount),
                model_names=model_names_in_group(listed, group.group_id),
            )
            for group in await repository.list_all()
        ),
    )
