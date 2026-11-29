from typing import Final

import pytest

from litellm.router_utils.channel_group_filter import get_request_channel_group, in_channel_group

_IN_TWO_GROUPS: Final = {"model_name": "m", "model_info": {"access_groups": ["claude-official", "aws-bedrock"]}}


@pytest.mark.parametrize("group_id", ["claude-official", "aws-bedrock"])
def test_a_deployment_in_two_groups_serves_both(group_id: str) -> None:
    assert in_channel_group(_IN_TWO_GROUPS, group_id)


@pytest.mark.parametrize(
    "deployment",
    [
        {"model_info": {"access_groups": ["claude-official"]}},
        {"model_info": {}},
        {"model_info": {"access_groups": "aws-bedrock"}},
        {},
    ],
)
def test_a_deployment_not_listing_the_group_is_outside_it(deployment: dict[str, object]) -> None:
    assert not in_channel_group(deployment, "aws-bedrock")


@pytest.mark.parametrize("bucket", ["metadata", "litellm_metadata"])
def test_the_group_is_read_from_either_metadata_bucket(bucket: str) -> None:
    assert get_request_channel_group({bucket: {"user_api_key_channel_group": "aws-bedrock"}}) == "aws-bedrock"


@pytest.mark.parametrize(
    "request_kwargs",
    [None, {}, {"metadata": {"user_api_key_channel_group": ""}}, {"channel_group": "aws-bedrock"}, {"tags": ["x"]}],
)
def test_a_request_without_a_stamped_group_has_none(request_kwargs: dict[str, object] | None) -> None:
    assert get_request_channel_group(request_kwargs) is None
