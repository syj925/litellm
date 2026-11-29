"""A grouped request is priced at the official Anthropic list price of its public model name, so the same usage costs
the same whichever channel (Anthropic, Bedrock, Vertex, ...) serves it. A model with no official Anthropic cost-map
entry keeps its deployment's own price."""

import re
from collections.abc import Mapping
from typing import Final, TypeAlias

from pydantic import BaseModel

import litellm
from litellm.cost_calculator import raw_cost_map_entry
from litellm.router_utils.deployment_pricing import deployment_pricing_models, str_keyed
from litellm.types.router import CustomPricingLiteLLMParams
from litellm.types.utils import DEPLOYMENT_SCOPED_PRICING_FIELDS, LlmProviders

_OFFICIAL_PROVIDER: Final = LlmProviders.ANTHROPIC.value
_PRICING_FIELDS: Final = frozenset(CustomPricingLiteLLMParams.model_fields) | DEPLOYMENT_SCOPED_PRICING_FIELDS
_VERSION_SUFFIX: Final = re.compile(r"(@.*|-v\d+(:\d+)*)$")


def _official_entry_name(name: str) -> str | None:
    bare: Final = name.removeprefix(f"{_OFFICIAL_PROVIDER}/")
    entry: Final = raw_cost_map_entry(bare)
    return bare if entry is not None and entry.get("litellm_provider") == _OFFICIAL_PROVIDER else None


def _claude_model_id(provider_model: str) -> str | None:
    last_segment: Final = provider_model.rsplit("/", 1)[-1]
    start: Final = last_segment.find("claude-")
    return None if start < 0 else _VERSION_SUFFIX.sub("", last_segment[start:])


def official_list_price_model(public_model_name: str, provider_model: str) -> str | None:
    """The official Anthropic cost-map key to bill ``public_model_name`` at, looked up by the public name first and
    then by the Claude id inside the provider's model string (``bedrock/us.anthropic.claude-x-v1:0`` names
    ``claude-x``)."""
    claude_id: Final = _claude_model_id(provider_model)
    candidates: Final = (public_model_name, *((claude_id,) if claude_id is not None else ()))
    return next((name for name in map(_official_entry_name, candidates) if name is not None), None)


def _sets_own_price(litellm_params: Mapping[str, object], model_info: Mapping[str, object]) -> bool:
    return any(litellm_params.get(field) is not None or model_info.get(field) is not None for field in _PRICING_FIELDS)


def list_price_base_model(
    public_model_name: object, litellm_params: Mapping[str, object], model_info: Mapping[str, object]
) -> str | None:
    """The ``base_model`` that prices a deployment at its public model name's official list price, or None when the
    deployment is official already, is priced by its admin (custom pricing or ``base_model``), or has no official
    entry."""
    provider_model: Final = litellm_params.get("model")
    if not isinstance(provider_model, str) or not isinstance(public_model_name, str):
        return None
    if litellm_params.get("custom_llm_provider") == _OFFICIAL_PROVIDER or provider_model.startswith(
        f"{_OFFICIAL_PROVIDER}/"
    ):
        return None
    if model_info.get("base_model") or litellm_params.get("base_model") or _sets_own_price(litellm_params, model_info):
        return None
    official: Final = official_list_price_model(public_model_name, provider_model)
    return None if official is None else f"{_OFFICIAL_PROVIDER}/{official}"


def _plain(value: object) -> Mapping[str, object]:
    return str_keyed(value.model_dump() if isinstance(value, BaseModel) else value)


def list_priced_model_info(
    model_info: object, deployment: object, litellm_params: Mapping[str, object], group_id: str | None
) -> object:
    """The ``model_info`` a request carries into cost tracking: the deployment's own for an ungrouped request, and one
    whose ``base_model`` names the official list price for a grouped one."""
    if group_id is None:
        return model_info
    view: Final = _plain(deployment)
    base_model: Final = list_price_base_model(view.get("model_name"), litellm_params, _plain(view.get("model_info")))
    return model_info if base_model is None else {**_plain(model_info), "base_model": base_model}


LIST_PRICE_FIELDS: Final = (
    "input_cost_per_token",
    "output_cost_per_token",
    "cache_read_input_token_cost",
    "cache_creation_input_token_cost",
)

ListPrices: TypeAlias = tuple[float | None, ...]


def _prices_of(entry: Mapping[str, object]) -> ListPrices:
    return tuple(
        float(value) if isinstance(value := entry.get(field), (int, float)) else None for field in LIST_PRICE_FIELDS
    )


def _cost_map_prices(model: str) -> ListPrices | None:
    try:
        info: Final = litellm.get_model_info(model=model)
    except Exception:  # noqa: BLE001  # get_model_info raises for a model the cost map does not know
        return None
    return _prices_of(str_keyed(dict(info)))


def deployment_list_prices(deployment: Mapping[str, object]) -> ListPrices | None:
    """The per-token list prices ``deployment`` is billed at, or None when nothing prices it."""
    litellm_params: Final = str_keyed(deployment.get("litellm_params"))
    model_info: Final = str_keyed(deployment.get("model_info"))
    if _sets_own_price(litellm_params, model_info):
        return _prices_of({**model_info, **{k: v for k, v in litellm_params.items() if v is not None}})
    official: Final = list_price_base_model(deployment.get("model_name"), litellm_params, model_info)
    candidates: Final = (official,) if official is not None else deployment_pricing_models(deployment)
    return next((prices for prices in map(_cost_map_prices, candidates) if prices is not None), None)
