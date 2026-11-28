import json
from typing import Final

from litellm.models.rate_limit_tier import TierModelLimit
from litellm.repositories.rate_limit_tier_repository import Keep, SetTo, TierChanges


def test_changes_write_only_the_named_columns() -> None:
    assert TierChanges().columns() == {}
    assert TierChanges(tier_alias=SetTo("Tier 2"), default_limits=Keep()).columns() == {"tier_alias": "Tier 2"}


def test_clearing_a_field_writes_null_instead_of_skipping_it() -> None:
    assert TierChanges(description=SetTo(None), default_limits=SetTo(None)).columns() == {
        "description": None,
        "default_limits": None,
    }


def test_limits_are_written_as_json_without_unset_metrics() -> None:
    columns: Final = TierChanges(
        model_limits=SetTo({"claude-opus": TierModelLimit(rpm=50, otpm=8000)}),
        default_limits=SetTo(TierModelLimit(itpm=1000)),
    ).columns()

    assert json.loads(str(columns["model_limits"])) == {"claude-opus": {"rpm": 50, "otpm": 8000}}
    assert json.loads(str(columns["default_limits"])) == {"itpm": 1000}


def test_the_spend_threshold_is_written_and_can_be_cleared() -> None:
    assert TierChanges(min_lifetime_spend=SetTo(250.0)).columns() == {"min_lifetime_spend": 250.0}
    assert TierChanges(min_lifetime_spend=SetTo(None)).columns() == {"min_lifetime_spend": None}
