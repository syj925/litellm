"""Turn a list cost into the amount a key is charged: list cost times the channel group ratio and org discount that
auth stamped on the request. See docs/adrs/adr_002_customer_billing_multiplier_applied_at_spend_recording.md."""

from collections.abc import Mapping
from typing import Annotated, Final

from pydantic import Field, TypeAdapter, ValidationError

from litellm.router_utils.channel_group_filter import BILLING_MULTIPLIER_METADATA_KEY

_MULTIPLIER: Final[TypeAdapter[float]] = TypeAdapter(Annotated[float, Field(gt=0, allow_inf_nan=False)])


def multiplier_from_metadata(metadata: Mapping[str, object]) -> float:
    try:
        return _MULTIPLIER.validate_python(metadata.get(BILLING_MULTIPLIER_METADATA_KEY))
    except ValidationError:
        return 1.0


def billed_cost(list_cost: float, multiplier: float) -> float:
    return list_cost * multiplier
