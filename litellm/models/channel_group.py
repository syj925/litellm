"""
Channel group table model.

Canonical definition for ``litellm_channelgrouptable``: a named set of deployments, the ones whose
``model_info.access_groups`` lists ``group_id``, with the price ratio every key in the group is billed at.
"""

from datetime import datetime

from pydantic import ConfigDict

from litellm.types.llms.base import LiteLLMPydanticObjectBase


class LiteLLM_ChannelGroupTable(LiteLLMPydanticObjectBase):
    model_config = ConfigDict(protected_namespaces=(), frozen=True)

    group_id: str
    display_name: str
    description: str | None = None
    price_ratio: float = 1.0
    is_builtin: bool = False
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str
