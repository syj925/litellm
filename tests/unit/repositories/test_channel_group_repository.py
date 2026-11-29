from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import Final

import pytest

from litellm.repositories.channel_group_repository import (
    BUILTIN_CHANNEL_GROUPS,
    ChannelGroupChanges,
    ChannelGroupRepository,
    Keep,
    SetTo,
)


class _GroupTable:
    """Keeps rows by primary key and, like Postgres, refuses a duplicate unless the insert skips duplicates."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, object]] = {}

    async def create_many(self, data: Sequence[Mapping[str, object]], *, skip_duplicates: bool | None = None) -> int:
        fresh: Final = [row for row in data if row["group_id"] not in self.rows]
        if len(fresh) != len(data) and not skip_duplicates:
            raise ValueError("Unique constraint failed on the fields: (`group_id`)")
        self.rows.update({str(row["group_id"]): dict(row) for row in fresh})
        return len(fresh)


@pytest.mark.asyncio
async def test_seeding_twice_keeps_one_row_per_builtin_and_an_admins_edited_ratio() -> None:
    table: Final = _GroupTable()
    repository: Final = ChannelGroupRepository(SimpleNamespace(db=SimpleNamespace(litellm_channelgrouptable=table)))

    await repository.seed_builtins("admin")
    table.rows["aws-bedrock"]["price_ratio"] = 1.5
    await repository.seed_builtins("admin")

    assert sorted(table.rows) == sorted(builtin.group_id for builtin in BUILTIN_CHANNEL_GROUPS)
    assert table.rows["aws-bedrock"]["price_ratio"] == 1.5
    assert all(row["is_builtin"] is True for row in table.rows.values())
    assert table.rows["claude-official"]["display_name"] == "Claude 官转"


def test_changes_write_only_the_named_columns() -> None:
    assert ChannelGroupChanges().columns() == {}
    assert ChannelGroupChanges(price_ratio=SetTo(1.2), display_name=Keep()).columns() == {"price_ratio": 1.2}
    assert ChannelGroupChanges(description=SetTo(None)).columns() == {"description": None}
