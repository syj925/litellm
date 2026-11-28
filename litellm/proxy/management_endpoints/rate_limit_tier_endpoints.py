"""
Rate-limit tiers: named sets of per-model RPM, input-token, and output-token limits that an
admin assigns to organizations, plus each organization's peak utilization of its tier.
"""

from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from itertools import chain
from typing import Annotated, Final, Protocol, TypeAlias

from fastapi import APIRouter, Depends, HTTPException, Query, status

from litellm.constants import LITELLM_PROXY_ADMIN_NAME
from litellm.models.rate_limit_tier import LiteLLM_RateLimitTierTable, TierModelLimit
from litellm.proxy._types import CommonProxyErrors, LitellmUserRoles, UserAPIKeyAuth, user_api_key_has_admin_view
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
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
    RateLimitTierRepository,
    RateLimitTierStore,
    SetTo,
    TierChanges,
    TierFields,
)
from litellm.types.proxy.management_endpoints.rate_limit_tiers import (
    AssignRateLimitTierRequest,
    DeleteRateLimitTierRequest,
    ModelTierUsage,
    NewRateLimitTierRequest,
    OrganizationTierUsageResponse,
    TierMetricUsage,
    UpdateRateLimitTierRequest,
)

router: Final = APIRouter(prefix="/rate_limit_tier", tags=["rate limit tiers"])
Auth: TypeAlias = Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)]


class CacheEvictor(Protocol):
    def __call__(self, cache_keys: Sequence[str], /) -> Awaitable[None]: ...


class TierPeakReader(Protocol):
    def peaks(self, org_id: str, now: datetime) -> Awaitable[TierPeaks]: ...


OrgAccessCheck: TypeAlias = Callable[[str, UserAPIKeyAuth], Awaitable[None]]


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


def get_org_access_check() -> OrgAccessCheck:
    from litellm.proxy.management_endpoints.organization_endpoints import verify_org_access

    async def check(organization_id: str, user_api_key_dict: UserAPIKeyAuth) -> None:
        await verify_org_access(
            organization_id,
            user_api_key_dict,
            get_prisma_client_or_throw(CommonProxyErrors.db_not_connected_error.value),
        )

    return check


def get_clock() -> Callable[[], datetime]:
    return datetime.now


Store: TypeAlias = Annotated[RateLimitTierStore, Depends(get_rate_limit_tier_repository)]
Evictor: TypeAlias = Annotated[CacheEvictor, Depends(get_cache_evictor)]
PeakReader: TypeAlias = Annotated[TierPeakReader, Depends(get_tier_peak_reader)]
OrgAccess: TypeAlias = Annotated[OrgAccessCheck, Depends(get_org_access_check)]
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


def _tier_not_found(tier_id: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": f"No rate-limit tier {tier_id}"})


def _org_not_found(organization_id: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": f"No organization {organization_id}"})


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
    `otpm` (output tokens per minute) limits. `default_limits` apply to models the tier does not list."""
    _require_proxy_admin(user_api_key_dict)
    created: Final = await repository.create_tier(
        request.tier_id,
        TierFields(
            tier_alias=request.tier_alias,
            description=request.description,
            model_limits=request.model_limits,
            default_limits=request.default_limits,
        ),
        _actor(user_api_key_dict),
    )
    if isinstance(created, DuplicateTier):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": f"Rate-limit tier {created.tier_id} already exists; use /rate_limit_tier/update"},
        )
    return created


def _tier_changes(request: UpdateRateLimitTierRequest) -> TierChanges:
    named: Final = request.model_fields_set
    return TierChanges(
        tier_alias=SetTo(request.tier_alias) if "tier_alias" in named else Keep(),
        description=SetTo(request.description) if "description" in named else Keep(),
        model_limits=SetTo(request.model_limits or {}) if "model_limits" in named else Keep(),
        default_limits=SetTo(request.default_limits) if "default_limits" in named else Keep(),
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


def _metric_usage(metric: TierMetric, limit: int | None, peak_bps: int) -> TierMetricUsage | None:
    if limit is None:
        return None
    return TierMetricUsage(
        metric=metric,
        limit=limit,
        peak_utilization_bps=peak_bps,
        peak_used=peak_bps * limit // FULL_UTILIZATION_BPS,
    )


def _model_usage(model: str, limit: TierModelLimit, uses_default: bool, peaks: TierPeaks) -> ModelTierUsage:
    limits: Final = {"rpm": limit.rpm, "itpm": limit.itpm, "otpm": limit.otpm}
    metrics: Final = (_metric_usage(m, limits[m], peaks.get((model, m), 0)) for m in TIER_METRICS)
    return ModelTierUsage(
        model=model,
        uses_default_limits=uses_default,
        metrics=tuple(usage for usage in metrics if usage is not None),
    )


def tier_usage_rows(tier: LiteLLM_RateLimitTierTable, peaks: TierPeaks) -> tuple[ModelTierUsage, ...]:
    listed: Final = tuple(
        _model_usage(model, limit, uses_default=False, peaks=peaks) for model, limit in tier.model_limits.items()
    )
    default_limits: Final = tier.default_limits
    if default_limits is None:
        return listed
    unlisted_models: Final = sorted({model for model, _ in peaks if model not in tier.model_limits})
    return (
        *listed,
        *(_model_usage(model, default_limits, uses_default=True, peaks=peaks) for model in unlisted_models),
    )


@router.get("/organization_usage", response_model=OrganizationTierUsageResponse)
async def organization_tier_usage(
    user_api_key_dict: Auth,
    repository: Store,
    peak_reader: PeakReader,
    check_org_access: OrgAccess,
    clock: Clock,
    organization_id: Annotated[str, Query()],
) -> OrganizationTierUsageResponse:
    """An organization's tier limits per model, with the peak utilization of each limit over the last 24 hours."""
    await check_org_access(organization_id, user_api_key_dict)
    tier_id: Final = await repository.organization_tier_id(organization_id)
    if isinstance(tier_id, OrganizationNotFound):
        raise _org_not_found(organization_id)
    tier: Final = None if tier_id is None else await repository.find_by_id(tier_id)
    if tier is None:
        return OrganizationTierUsageResponse(organization_id=organization_id, tier=None, models=())
    peaks: Final = await peak_reader.peaks(organization_id, clock())
    return OrganizationTierUsageResponse(
        organization_id=organization_id, tier=tier, models=tier_usage_rows(tier, peaks)
    )
