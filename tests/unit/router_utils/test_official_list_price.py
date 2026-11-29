from collections.abc import Mapping
from typing import Final

import pytest

import litellm
from litellm.router_utils.official_list_price import list_price_base_model, official_list_price_model

_OFFICIAL: Final = "claude-test-official"


@pytest.fixture(autouse=True)
def _official_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(litellm.model_cost, _OFFICIAL, {"litellm_provider": "anthropic", "input_cost_per_token": 1e-6})
    monkeypatch.setitem(litellm.model_cost, "bedrock-only-name", {"litellm_provider": "bedrock"})


@pytest.mark.parametrize(
    ("public_name", "provider_model"),
    [
        (_OFFICIAL, "bedrock/us.anthropic.some-other-id"),
        ("my-alias", f"bedrock/us.anthropic.{_OFFICIAL}-v1:0"),
        ("my-alias", f"bedrock/eu.anthropic.{_OFFICIAL}"),
        ("my-alias", f"vertex_ai/{_OFFICIAL}@20260101"),
        (f"anthropic/{_OFFICIAL}", "azure_ai/whatever"),
    ],
)
def test_the_official_entry_is_found_by_public_name_or_the_claude_id(public_name: str, provider_model: str) -> None:
    assert official_list_price_model(public_name, provider_model) == _OFFICIAL


@pytest.mark.parametrize(
    ("public_name", "provider_model"),
    [("bedrock-only-name", "bedrock/amazon.nova-pro"), ("my-alias", "openai/gpt-5"), ("my-alias", "bedrock/claude-x")],
)
def test_a_model_without_an_official_entry_has_no_list_price_model(public_name: str, provider_model: str) -> None:
    assert official_list_price_model(public_name, provider_model) is None


def _bedrock_deployment(**extra_params: object) -> dict[str, object]:
    return {
        "model_name": _OFFICIAL,
        "litellm_params": {"model": "bedrock/us.anthropic.anything", **extra_params},
        "model_info": {"id": "d1"},
    }


def _list_price_base_model(deployment: Mapping[str, object]) -> str | None:
    params: Final = deployment["litellm_params"]
    info: Final = deployment["model_info"]
    assert isinstance(params, Mapping) and isinstance(info, Mapping)
    return list_price_base_model(deployment["model_name"], params, info)


def test_a_non_official_deployment_is_priced_against_the_official_entry() -> None:
    assert _list_price_base_model(_bedrock_deployment()) == f"anthropic/{_OFFICIAL}"


@pytest.mark.parametrize(
    "deployment",
    [
        _bedrock_deployment(input_cost_per_token=2e-6),
        _bedrock_deployment(base_model="bedrock/us.anthropic.anything"),
        {**_bedrock_deployment(), "model_info": {"id": "d1", "base_model": "x"}},
        {**_bedrock_deployment(), "model_info": {"id": "d1", "output_cost_per_token": 1e-5}},
        {"model_name": _OFFICIAL, "litellm_params": {"model": f"anthropic/{_OFFICIAL}"}, "model_info": {}},
    ],
)
def test_an_official_or_admin_priced_deployment_keeps_its_own_price(deployment: dict[str, object]) -> None:
    assert _list_price_base_model(deployment) is None
