import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Final

import pytest

from litellm.models.rate_limit_tier import TierModelLimit
from litellm.repositories.chunked_in import IN_LIST_CHUNK_SIZE
from litellm.repositories.rate_limit_tier_repository import Keep, RateLimitTierRepository, SetTo, TierChanges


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


@dataclass
class _DailyOrganizationSpend:
    spend_per_org: float
    statement_sizes: tuple[int, ...] = ()

    async def group_by(
        self, by: Sequence[str], where: Mapping[str, Mapping[str, list[str]]], sum: Mapping[str, bool]
    ) -> list[Mapping[str, object]]:
        organization_ids: Final = where["organization_id"]["in"]
        self.statement_sizes = (*self.statement_sizes, len(organization_ids))
        return [
            {"organization_id": organization_id, "_sum": {"spend": self.spend_per_org}}
            for organization_id in organization_ids
        ]


@pytest.mark.asyncio
async def test_lifetime_spend_of_more_orgs_than_one_statement_binds_sums_every_org() -> None:
    spend_table: Final = _DailyOrganizationSpend(spend_per_org=2.5)
    repository: Final = RateLimitTierRepository(
        SimpleNamespace(db=SimpleNamespace(litellm_dailyorganizationspend=spend_table))
    )
    organization_ids: Final = tuple(f"org-{index}" for index in range(IN_LIST_CHUNK_SIZE + 1))

    spend: Final = await repository.lifetime_spend((*organization_ids, organization_ids[0]))

    assert spend == {organization_id: 2.5 for organization_id in organization_ids}
    assert max(spend_table.statement_sizes) <= IN_LIST_CHUNK_SIZE


@pytest.mark.asyncio
async def test_lifetime_spend_of_no_orgs_runs_no_query() -> None:
    spend_table: Final = _DailyOrganizationSpend(spend_per_org=1.0)
    repository: Final = RateLimitTierRepository(
        SimpleNamespace(db=SimpleNamespace(litellm_dailyorganizationspend=spend_table))
    )

    assert await repository.lifetime_spend(()) == {}
    assert spend_table.statement_sizes == ()
