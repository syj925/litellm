"""
Rate-limit tiers: named sets of per-model RPM, input-token, and output-token limits that an
admin assigns to organizations (or that organizations reach through lifetime spend), plus each
organization's own view of its limits and their peak utilization.
"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from itertools import chain
from types import MappingProxyType
from typing import Annotated, Final, Literal, Protocol, TypeAlias

from fastapi import APIRouter, Depends, HTTPException, Query, status

from litellm.constants import LITELLM_PROXY_ADMIN_NAME
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable, TierModelLimit
from litellm.proxy._types import CommonProxyErrors, LitellmUserRoles, UserAPIKeyAuth, user_api_key_has_admin_view
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.common_utils.rate_limit_tier_upgrade_job import TierUpgrade, next_tier, run_tier_auto_upgrades
from litellm.proxy.hooks.org_tier_rate_limits import (
    FULL_UTILIZATION_BPS,
    TIER_METRICS,
    TierMetric,
    TierPeaks,
    rate_limit_tier_cache_key,
)
from litellm.proxy.utils import get_prisma_client_or_throw
from litellm.repositories.rate_limit_tier_repository import (
    DuplicateTier,
    Keep,
    OrganizationNotFound,
    OrganizationTierView,
    RateLimitTierRepository,
    RateLimitTierStore,
    SetTo,
    TierChanges,
    TierFields,
)
from litellm.types.proxy.management_endpoints.rate_limit_tiers import (
    AssignRateLimitTierRequest,
    CallerOrganization,
    DeleteRateLimitTierRequest,
    ModelTierUsage,
    NewRateLimitTierRequest,
    NextTier,
    OrganizationTierUsageResponse,
    RunTierAutoUpgradesRequest,
    SetOrganizationModelLimitsRequest,
    TierMetricUsage,
    UpdateRateLimitTierRequest,
)

router: Final = APIRouter(prefix="/rate_limit_tier", tags=["rate limit tiers"])
Auth: TypeAlias = Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)]

OrgRole: TypeAlias = Literal["admin", "member"]


class CacheEvictor(Protocol):
    def __call__(self, cache_keys: Sequence[str], /) -> Awaitable[None]: ...


class TierPeakReader(Protocol):
    def peaks(self, org_id: str, now: datetime) -> Awaitable[TierPeaks]: ...


class CallerOrganizations(Protocol):
    """Which organizations the caller belongs to, and in which role."""

    def __call__(self, user_api_key_dict: UserAPIKeyAuth, /) -> Awaitable[Mapping[str, OrgRole]]: ...


def get_rate_limit_tier_repository() -> RateLimitTierStore:
    return RateLimitTierRepository(get_prisma_client_or_throw(CommonProxyErrors.db_not_connected_error.value))


def get_cache_evictor() -> CacheEvictor:
    from litellm.proxy.common_utils.auth_cache_invalidation_pubsub import evict_and_broadcast
    from litellm.proxy.proxy_server import user_api_key_cache

    async def evict(cache_keys: Sequence[str]) -> None:
        await evict_and_broadcast(cache_keys=cache_keys, user_api_key_cache=user_api_key_cache)

    return evict


class _NoPeaks:
    async def peaks(self, org_id: str, now: datetime) -> TierPeaks:
        return {}


def get_tier_peak_reader() -> TierPeakReader:
    from litellm.proxy.hooks.parallel_request_limiter_v3 import PROXY_MaxParallelRequestsHandler_v3
    from litellm.proxy.proxy_server import proxy_logging_obj

    limiter: Final = proxy_logging_obj.get_proxy_hook("parallel_request_limiter")
    return limiter.tier_peak_store if isinstance(limiter, PROXY_MaxParallelRequestsHandler_v3) else _NoPeaks()


def get_caller_organizations() -> CallerOrganizations:
    from litellm.proxy.auth.auth_checks import get_user_object
    from litellm.proxy.proxy_server import proxy_logging_obj, user_api_key_cache

    async def organizations(user_api_key_dict: UserAPIKeyAuth) -> Mapping[str, OrgRole]:
        key_org: Final[Mapping[str, OrgRole]] = (
            {user_api_key_dict.org_id: "member"} if user_api_key_dict.org_id is not None else {}
        )
        if not user_api_key_dict.user_id:
            return MappingProxyType(dict(key_org))
        user: Final = await get_user_object(
            user_id=user_api_key_dict.user_id,
            prisma_client=get_prisma_client_or_throw(CommonProxyErrors.db_not_connected_error.value),
            user_api_key_cache=user_api_key_cache,
            user_id_upsert=False,
            proxy_logging_obj=proxy_logging_obj,
        )
        memberships: Final[Mapping[str, OrgRole]] = {
            membership.organization_id: "admin"
            if membership.user_role == LitellmUserRoles.ORG_ADMIN.value
            else "member"
            for membership in (user.organization_memberships or [] if user is not None else [])
        }
        return MappingProxyType({**key_org, **memberships})

    return organizations


def get_clock() -> Callable[[], datetime]:
    return datetime.now


Store: TypeAlias = Annotated[RateLimitTierStore, Depends(get_rate_limit_tier_repository)]
Evictor: TypeAlias = Annotated[CacheEvictor, Depends(get_cache_evictor)]
PeakReader: TypeAlias = Annotated[TierPeakReader, Depends(get_tier_peak_reader)]
Memberships: TypeAlias = Annotated[CallerOrganizations, Depends(get_caller_organizations)]
Clock: TypeAlias = Annotated[Callable[[], datetime], Depends(get_clock)]


def _org_cache_keys(organization_id: str) -> tuple[str, str]:
    return (f"org_id:{organization_id}", f"org_id:{organization_id}:with_budget")


def _actor(user_api_key_dict: UserAPIKeyAuth) -> str:
    return user_api_key_dict.user_id or LITELLM_PROXY_ADMIN_NAME


def _require_proxy_admin(user_api_key_dict: UserAPIKeyAuth) -> None:
    if user_api_key_dict.user_role != LitellmUserRoles.PROXY_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Only proxy admins can change rate-limit tiers"},
        )


def _require_admin_view(user_api_key_dict: UserAPIKeyAuth) -> None:
    if not user_api_key_has_admin_view(user_api_key_dict):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Only proxy admins can list rate-limit tiers"},
        )


async def _org_role(
    organization_id: str, user_api_key_dict: UserAPIKeyAuth, memberships: CallerOrganizations
) -> OrgRole:
    if user_api_key_dict.user_role == LitellmUserRoles.PROXY_ADMIN:
        return "admin"
    role: Final = (await memberships(user_api_key_dict)).get(organization_id)
    if role is not None:
        return role
    if user_api_key_has_admin_view(user_api_key_dict):
        return "member"
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this organization")


def _tier_not_found(tier_id: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": f"No rate-limit tier {tier_id}"})


def _org_not_found(organization_id: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": f"No organization {organization_id}"})


def _bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": message})


@router.get("/list", response_model=tuple[LiteLLM_RateLimitTierTable, ...])
async def list_rate_limit_tiers(user_api_key_dict: Auth, repository: Store) -> tuple[LiteLLM_RateLimitTierTable, ...]:
    """List every rate-limit tier."""
    _require_admin_view(user_api_key_dict)
    return await repository.list_all()


@router.get("/info", response_model=LiteLLM_RateLimitTierTable)
async def rate_limit_tier_info(
    user_api_key_dict: Auth, repository: Store, tier_id: Annotated[str, Query()]
) -> LiteLLM_RateLimitTierTable:
    """Get one rate-limit tier."""
    _require_admin_view(user_api_key_dict)
    tier: Final = await repository.find_by_id(tier_id)
    if tier is None:
        raise _tier_not_found(tier_id)
    return tier


@router.post("/new", response_model=LiteLLM_RateLimitTierTable)
async def new_rate_limit_tier(
    request: NewRateLimitTierRequest, user_api_key_dict: Auth, repository: Store
) -> LiteLLM_RateLimitTierTable:
    """Create a rate-limit tier with per-model `rpm`, `itpm` (input tokens per minute, cache reads excluded) and
    `otpm` (output tokens per minute) limits. `default_limits` apply to models the tier does not list.
    With `min_lifetime_spend` set, organizations whose lifetime spend reaches it move up to this tier on their own."""
    _require_proxy_admin(user_api_key_dict)
    created: Final = await repository.create_tier(
        request.tier_id,
        TierFields(
            tier_alias=request.tier_alias,
            description=request.description,
            model_limits=request.model_limits,
            default_limits=request.default_limits,
            min_lifetime_spend=request.min_lifetime_spend,
        ),
        _actor(user_api_key_dict),
    )
    if isinstance(created, DuplicateTier):
        raise _bad_request(f"Rate-limit tier {created.tier_id} already exists; use /rate_limit_tier/update")
    return created


def _tier_changes(request: UpdateRateLimitTierRequest) -> TierChanges:
    named: Final = request.model_fields_set
    return TierChanges(
        tier_alias=SetTo(request.tier_alias) if "tier_alias" in named else Keep(),
        description=SetTo(request.description) if "description" in named else Keep(),
        model_limits=SetTo(request.model_limits or {}) if "model_limits" in named else Keep(),
        default_limits=SetTo(request.default_limits) if "default_limits" in named else Keep(),
        min_lifetime_spend=SetTo(request.min_lifetime_spend) if "min_lifetime_spend" in named else Keep(),
    )


@router.post("/update", response_model=LiteLLM_RateLimitTierTable)
async def update_rate_limit_tier(
    request: UpdateRateLimitTierRequest, user_api_key_dict: Auth, repository: Store, evict: Evictor
) -> LiteLLM_RateLimitTierTable:
    """Change a tier. Only the fields named in the request are written; `model_limits` replaces the whole map.
    Every organization on the tier gets the new limits on its next request."""
    _require_proxy_admin(user_api_key_dict)
    updated: Final = await repository.update_tier(request.tier_id, _tier_changes(request), _actor(user_api_key_dict))
    if updated is None:
        raise _tier_not_found(request.tier_id)
    await evict((rate_limit_tier_cache_key(request.tier_id),))
    return updated


@router.post("/delete", response_model=LiteLLM_RateLimitTierTable)
async def delete_rate_limit_tier(
    request: DeleteRateLimitTierRequest, user_api_key_dict: Auth, repository: Store, evict: Evictor
) -> LiteLLM_RateLimitTierTable:
    """Delete a tier. Organizations on it are left without a tier, so no tier limits apply to them."""
    _require_proxy_admin(user_api_key_dict)
    organization_ids: Final = await repository.organization_ids_on_tier(request.tier_id)
    deleted: Final = await repository.delete_tier(request.tier_id)
    if deleted is None:
        raise _tier_not_found(request.tier_id)
    org_keys: Final = tuple(chain.from_iterable(_org_cache_keys(org_id) for org_id in organization_ids))
    await evict((rate_limit_tier_cache_key(request.tier_id), *org_keys))
    return deleted


@router.post("/assign")
async def assign_rate_limit_tier(
    request: AssignRateLimitTierRequest, user_api_key_dict: Auth, repository: Store, evict: Evictor
) -> AssignRateLimitTierRequest:
    """Put an organization on a tier, or take it off its tier with `tier_id: null`."""
    _require_proxy_admin(user_api_key_dict)
    if request.tier_id is not None and await repository.find_by_id(request.tier_id) is None:
        raise _tier_not_found(request.tier_id)
    if not await repository.assign_organization(request.organization_id, request.tier_id, _actor(user_api_key_dict)):
        raise _org_not_found(request.organization_id)
    await evict(_org_cache_keys(request.organization_id))
    return request


@router.post("/run_auto_upgrades", response_model=tuple[TierUpgrade, ...])
async def run_rate_limit_tier_auto_upgrades(
    request: RunTierAutoUpgradesRequest, user_api_key_dict: Auth, repository: Store, evict: Evictor
) -> tuple[TierUpgrade, ...]:
    """Move every organization whose lifetime spend reached a higher tier onto it now, instead of on the next
    scheduled run. With `dry_run`, only report who would move."""
    _require_proxy_admin(user_api_key_dict)
    return await run_tier_auto_upgrades(repository, evict, dry_run=request.dry_run)


async def _org_tier(repository: RateLimitTierStore, organization_id: str) -> OrganizationTierView:
    view: Final = await repository.organization_tier_view(organization_id)
    if isinstance(view, OrganizationNotFound):
        raise _org_not_found(organization_id)
    return view


@router.post("/organization_limits", response_model=OrganizationTierUsageResponse)
async def set_organization_model_limits(
    request: SetOrganizationModelLimitsRequest,
    user_api_key_dict: Auth,
    repository: Store,
    evict: Evictor,
    memberships: Memberships,
    peak_reader: PeakReader,
    clock: Clock,
) -> OrganizationTierUsageResponse:
    """Lower one model's limits for an organization below its tier, or clear them with `limits: null`.
    Org admins can do this for their own organization; a limit above the tier's is refused."""
    if await _org_role(request.organization_id, user_api_key_dict, memberships) != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an organization admin can change its limits"
        )
    view: Final = await _org_tier(repository, request.organization_id)
    tier: Final = None if view.tier_id is None else await repository.find_by_id(view.tier_id)
    if tier is None:
        raise _bad_request("The organization is not on a rate-limit tier, so it has no limits to lower")
    ceiling: Final = tier.limit_for(request.model)
    if ceiling is None:
        raise _bad_request(f"The {tier.tier_alias or tier.tier_id} tier sets no limits for {request.model}")
    if request.limits is not None and request.limits.exceeds(ceiling):
        raise _bad_request(f"Limits for {request.model} can only be lowered below the tier's")
    kept: Final = {model: limit for model, limit in view.overrides.items() if model != request.model}
    has_limits: Final = request.limits is not None and request.limits.model_dump(exclude_none=True) != {}
    overrides: Final = {**kept, request.model: request.limits} if has_limits and request.limits else kept
    await repository.set_organization_overrides(request.organization_id, overrides, _actor(user_api_key_dict))
    await evict(_org_cache_keys(request.organization_id))
    return await _usage_response(
        request.organization_id, repository, peak_reader, clock(), can_edit=True, overrides=overrides
    )


def _metric_usage(
    metric: TierMetric, limit: TierModelLimit, ceiling: TierModelLimit, peak_used: int
) -> TierMetricUsage | None:
    effective: Final = limit.value_of(metric)
    if effective is None:
        return None
    return TierMetricUsage(
        metric=metric,
        limit=effective,
        tier_limit=ceiling.value_of(metric),
        peak_utilization_bps=min(FULL_UTILIZATION_BPS, peak_used * FULL_UTILIZATION_BPS // effective),
        peak_used=peak_used,
    )


def _model_usage(
    model: str, ceiling: TierModelLimit, override: TierModelLimit | None, uses_default: bool, peaks: TierPeaks
) -> ModelTierUsage:
    effective: Final = ceiling.capped_by(override)
    metrics: Final = (_metric_usage(m, effective, ceiling, peaks.get((model, m), 0)) for m in TIER_METRICS)
    return ModelTierUsage(
        model=model,
        uses_default_limits=uses_default,
        metrics=tuple(usage for usage in metrics if usage is not None),
    )


def tier_usage_rows(
    tier: LiteLLM_RateLimitTierTable, peaks: TierPeaks, overrides: Mapping[str, TierModelLimit]
) -> tuple[ModelTierUsage, ...]:
    listed: Final = tuple(
        _model_usage(model, limit, overrides.get(model), uses_default=False, peaks=peaks)
        for model, limit in tier.model_limits.items()
    )
    default_limits: Final = tier.default_limits
    if default_limits is None:
        return listed
    seen: Final = frozenset(chain((model for model, _ in peaks), overrides))
    unlisted_models: Final = sorted(model for model in seen if model not in tier.model_limits)
    return (
        *listed,
        *(
            _model_usage(model, default_limits, overrides.get(model), uses_default=True, peaks=peaks)
            for model in unlisted_models
        ),
    )


async def _usage_response(
    organization_id: str,
    repository: RateLimitTierStore,
    peak_reader: TierPeakReader,
    now: datetime,
    can_edit: bool,
    overrides: Mapping[str, TierModelLimit] | None = None,
) -> OrganizationTierUsageResponse:
    view: Final = await _org_tier(repository, organization_id)
    tiers: Final = await repository.list_all()
    tier: Final = next((t for t in tiers if t.tier_id == view.tier_id), None)
    upcoming: Final = next_tier(tier, tiers)
    lifetime_spend: Final = (await repository.lifetime_spend((organization_id,))).get(organization_id, 0.0)
    models: Final = (
        ()
        if tier is None
        else tier_usage_rows(
            tier,
            await peak_reader.peaks(organization_id, now),
            view.overrides if overrides is None else overrides,
        )
    )
    return OrganizationTierUsageResponse(
        organization_id=organization_id,
        tier=tier,
        models=models,
        lifetime_spend=lifetime_spend,
        next_tier=None
        if upcoming is None or upcoming.min_lifetime_spend is None
        else NextTier(
            tier_id=upcoming.tier_id, tier_alias=upcoming.tier_alias, min_lifetime_spend=upcoming.min_lifetime_spend
        ),
        can_edit_limits=can_edit,
    )


@router.get("/organization_usage", response_model=OrganizationTierUsageResponse)
async def organization_tier_usage(
    user_api_key_dict: Auth,
    repository: Store,
    peak_reader: PeakReader,
    memberships: Memberships,
    clock: Clock,
    organization_id: Annotated[str, Query()],
) -> OrganizationTierUsageResponse:
    """An organization's tier limits per model, with the peak utilization of each limit over the last 24 hours,
    its lifetime spend, and the next tier it can reach. Any member of the organization can read it."""
    role: Final = await _org_role(organization_id, user_api_key_dict, memberships)
    return await _usage_response(organization_id, repository, peak_reader, clock(), can_edit=role == "admin")


@router.get("/my_organizations", response_model=tuple[CallerOrganization, ...])
async def my_rate_limit_organizations(
    user_api_key_dict: Auth, repository: Store, memberships: Memberships
) -> tuple[CallerOrganization, ...]:
    """The organizations the caller belongs to, for the caller's own rate-limits page."""
    roles: Final = await memberships(user_api_key_dict)
    aliases: Final = await repository.organization_aliases(tuple(roles))
    return tuple(
        CallerOrganization(
            organization_id=org_id, organization_alias=aliases.get(org_id), can_edit_limits=role == "admin"
        )
        for org_id, role in sorted(roles.items())
    )
