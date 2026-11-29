"""Channel groups restrict a key to the deployments whose ``model_info.access_groups`` lists the key's group.

The group id only ever comes from ``user_api_key_channel_group``, which the proxy stamps from the authenticated key
after stripping every client-sent ``user_api_key_*`` metadata key.
"""

from collections.abc import Mapping, Sequence
from typing import Final, TypeVar

from pydantic import TypeAdapter, ValidationError

from litellm.exceptions import BadRequestError
from litellm.router_utils.deployment_pricing import str_keyed

CHANNEL_GROUP_METADATA_KEY: Final = "user_api_key_channel_group"
BILLING_MULTIPLIER_METADATA_KEY: Final = "user_api_key_billing_multiplier"

_ACCESS_GROUPS: Final = TypeAdapter(tuple[str, ...])

DeploymentT = TypeVar("DeploymentT", bound=Mapping[str, object])


def get_request_channel_group(request_kwargs: Mapping[str, object] | None) -> str | None:
    if request_kwargs is None:
        return None
    stamped: Final = (
        str_keyed(request_kwargs.get(bucket)).get(CHANNEL_GROUP_METADATA_KEY)
        for bucket in ("metadata", "litellm_metadata")
    )
    return next((group_id for group_id in stamped if isinstance(group_id, str) and group_id), None)


def deployment_access_groups(deployment: Mapping[str, object]) -> tuple[str, ...]:
    try:
        return _ACCESS_GROUPS.validate_python(str_keyed(deployment.get("model_info")).get("access_groups") or ())
    except ValidationError:
        return ()


def in_channel_group(deployment: Mapping[str, object], group_id: str) -> bool:
    return group_id in deployment_access_groups(deployment)


def single_in_channel_group(model: str, deployment: DeploymentT, group_id: str | None) -> DeploymentT:
    """``deployment`` when the request may use it, else a refusal: one deployment asked for by id or by name never
    falls back to another group's."""
    if group_id is None or in_channel_group(deployment, group_id):
        return deployment
    raise BadRequestError(message=f"model={model} is not available in group {group_id}", model=model, llm_provider="")


def pool_in_channel_group(
    model: str, deployments: Sequence[DeploymentT], group_id: str | None
) -> list[DeploymentT]:  # mutable-ok: the router's selection pool is a list every strategy reads
    """The deployments of ``deployments`` the request's group may use, refusing the request when there are none
    instead of serving it from another group."""
    if group_id is None:
        return list(deployments)
    pool: Final = [deployment for deployment in deployments if in_channel_group(deployment, group_id)]
    if not pool:
        raise BadRequestError(
            message=f"model={model} has no deployments in group {group_id}", model=model, llm_provider=""
        )
    return pool


def refuse_grouped_call_without_deployment(model: str, request_kwargs: Mapping[str, object]) -> None:
    """A call that would reach a provider with the proxy's own credentials instead of a deployment's is refused for a
    grouped request, since no deployment means no channel group."""
    group_id: Final = get_request_channel_group(request_kwargs)
    if group_id is not None:
        raise BadRequestError(
            message=f"model={model} needs a deployment in group {group_id}", model=model, llm_provider=""
        )
