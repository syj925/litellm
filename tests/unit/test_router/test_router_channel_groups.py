from collections.abc import Mapping
from typing import Final

import pytest

import litellm
from litellm import Router

_OFFICIAL_ID: Final = "official-deployment"
_BEDROCK_ID: Final = "bedrock-deployment"
_OFFICIAL_ONLY_ID: Final = "official-only-deployment"
_SONNET: Final = "claude-sonnet-5-5"


def _two_channel_router(enable_tag_filtering: bool = False, default_fallbacks: list[str] | None = None) -> Router:
    return Router(
        model_list=[
            {
                "model_name": _SONNET,
                "litellm_params": {
                    "model": f"anthropic/{_SONNET}",
                    "api_key": "sk-ant-test",
                    "mock_response": "from official",
                    "tags": ["claude-official"],
                },
                "model_info": {"id": _OFFICIAL_ID, "access_groups": ["claude-official"]},
            },
            {
                "model_name": _SONNET,
                "litellm_params": {
                    "model": f"bedrock/us.anthropic.{_SONNET}",
                    "aws_region_name": "us-east-1",
                    "mock_response": "from bedrock",
                    "tags": ["aws-bedrock"],
                },
                "model_info": {"id": _BEDROCK_ID, "access_groups": ["aws-bedrock"]},
            },
            {
                "model_name": "official-only",
                "litellm_params": {
                    "model": f"anthropic/{_SONNET}",
                    "api_key": "sk-ant-test",
                    "mock_response": "from official only",
                },
                "model_info": {"id": _OFFICIAL_ONLY_ID, "access_groups": ["claude-official"]},
            },
        ],
        enable_tag_filtering=enable_tag_filtering,
        default_fallbacks=default_fallbacks,
    )


def _grouped(group_id: str, tags: tuple[str, ...] = ()) -> dict[str, object]:  # mutable-ok: router request kwargs
    return {"metadata": {"user_api_key_channel_group": group_id, **({"tags": list(tags)} if tags else {})}}


def _deployment_id(deployment: Mapping[str, object]) -> object:
    model_info: Final = deployment["model_info"]
    assert isinstance(model_info, Mapping)
    return model_info["id"]


@pytest.mark.asyncio
async def test_a_grouped_request_is_only_ever_routed_to_its_groups_deployment() -> None:
    router: Final = _two_channel_router()

    picked: Final = {
        _deployment_id(
            await router.async_get_available_deployment(model=_SONNET, request_kwargs=_grouped("aws-bedrock"))
        )
        for _ in range(50)
    }

    assert picked == {_BEDROCK_ID}


@pytest.mark.asyncio
async def test_client_tags_naming_the_other_channel_cannot_widen_the_group() -> None:
    router: Final = _two_channel_router(enable_tag_filtering=True)

    picked: Final = {
        _deployment_id(
            await router.async_get_available_deployment(
                model=_SONNET, request_kwargs=_grouped("aws-bedrock", tags=("claude-official", "aws-bedrock"))
            )
        )
        for _ in range(20)
    }

    assert picked == {_BEDROCK_ID}
    with pytest.raises(ValueError, match="tags configuration"):
        await router.async_get_available_deployment(
            model=_SONNET, request_kwargs=_grouped("aws-bedrock", tags=("claude-official",))
        )


def test_an_ungrouped_request_keeps_every_deployment() -> None:
    _, deployments = _two_channel_router()._common_checks_available_deployment(model=_SONNET, request_kwargs={})

    assert isinstance(deployments, list)
    assert {_deployment_id(d) for d in deployments} == {_OFFICIAL_ID, _BEDROCK_ID}


def test_asking_for_another_groups_deployment_by_id_is_refused() -> None:
    router: Final = _two_channel_router()

    with pytest.raises(litellm.BadRequestError, match="not available in group aws-bedrock"):
        router._common_checks_available_deployment(model=_OFFICIAL_ID, request_kwargs=_grouped("aws-bedrock"))

    _, own = router._common_checks_available_deployment(model=_BEDROCK_ID, request_kwargs=_grouped("aws-bedrock"))
    assert isinstance(own, dict) and _deployment_id(own) == _BEDROCK_ID


def test_deployment_name_routing_to_another_groups_deployment_is_refused() -> None:
    with pytest.raises(litellm.BadRequestError, match="no deployments in group aws-bedrock"):
        _two_channel_router()._common_checks_available_deployment(
            model=f"anthropic/{_SONNET}", specific_deployment=True, request_kwargs=_grouped("aws-bedrock")
        )


def test_a_default_fallback_into_another_group_is_refused_instead_of_served() -> None:
    router: Final = _two_channel_router(default_fallbacks=["official-only"])

    with pytest.raises(litellm.BadRequestError, match="no deployments in group aws-bedrock"):
        router._common_checks_available_deployment(model="not-a-model", request_kwargs=_grouped("aws-bedrock"))


@pytest.mark.asyncio
async def test_a_fallback_into_another_group_fails_instead_of_serving_it() -> None:
    router: Final = _two_channel_router()

    with pytest.raises(litellm.InternalServerError, match="official-only has no deployments in group aws-bedrock"):
        await router.acompletion(
            model=_SONNET,
            messages=[{"role": "user", "content": "hi"}],
            fallbacks=["official-only"],
            mock_testing_fallbacks=True,
            num_retries=0,
            metadata={"user_api_key_channel_group": "aws-bedrock"},
        )


async def _grouped_cost(router: Router, group_id: str) -> float:
    response: Final = await router.acompletion(
        model=_SONNET,
        messages=[{"role": "user", "content": "price check"}],
        metadata={"user_api_key_channel_group": group_id},
    )
    assert response._hidden_params["model_id"] == (_BEDROCK_ID if group_id == "aws-bedrock" else _OFFICIAL_ID)
    cost: Final = response._hidden_params["response_cost"]
    assert isinstance(cost, float) and cost > 0
    return cost


@pytest.mark.asyncio
async def test_the_same_usage_costs_the_official_list_price_on_every_channel() -> None:
    router: Final = _two_channel_router()

    assert await _grouped_cost(router, "aws-bedrock") == pytest.approx(await _grouped_cost(router, "claude-official"))


@pytest.mark.asyncio
async def test_a_deployment_priced_by_its_admin_keeps_its_own_price_in_a_group() -> None:
    router: Final = Router(
        model_list=[
            {
                "model_name": _SONNET,
                "litellm_params": {
                    "model": f"bedrock/us.anthropic.{_SONNET}",
                    "aws_region_name": "us-east-1",
                    "mock_response": "priced",
                    "input_cost_per_token": 1.0,
                    "output_cost_per_token": 2.0,
                },
                "model_info": {"id": _BEDROCK_ID, "access_groups": ["aws-bedrock"]},
            }
        ]
    )

    response: Final = await router.acompletion(
        model=_SONNET,
        messages=[{"role": "user", "content": "price check"}],
        metadata={"user_api_key_channel_group": "aws-bedrock"},
    )

    usage: Final = response.usage
    assert response._hidden_params["response_cost"] == pytest.approx(
        usage.prompt_tokens * 1.0 + usage.completion_tokens * 2.0
    )


async def _direct_provider_call(**kwargs: object) -> str:
    return "called the provider with the proxy's own credentials"


@pytest.mark.asyncio
async def test_a_grouped_request_never_falls_back_to_the_proxys_own_credentials() -> None:
    router: Final = _two_channel_router()

    with pytest.raises(litellm.BadRequestError, match="official-only has no deployments in group aws-bedrock"):
        await router._ageneric_api_call_with_fallbacks(
            original_function=_direct_provider_call,
            passthrough_on_no_deployment=True,
            model="official-only",
            metadata={"user_api_key_channel_group": "aws-bedrock"},
            num_retries=0,
        )
    with pytest.raises(litellm.BadRequestError, match="needs a deployment in group aws-bedrock"):
        await router._init_containers_api_endpoints(
            original_function=_direct_provider_call, metadata={"user_api_key_channel_group": "aws-bedrock"}
        )

    assert await router._init_containers_api_endpoints(original_function=_direct_provider_call) == (
        "called the provider with the proxy's own credentials"
    )
