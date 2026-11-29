from types import SimpleNamespace

import pytest

from litellm.proxy.management_helpers.account_organization import (
    AmbiguousOrganization,
    BindTo,
    LeaveUnbound,
    NoOrganization,
    account_origin_of,
    resolve_account_organization,
)


@pytest.mark.parametrize("account_origin", [None, "self_signup"])
def test_a_single_membership_binds_to_that_organization(account_origin: str | None):
    assert resolve_account_organization(("org-a",), account_origin) == BindTo(organization_id="org-a")


@pytest.mark.parametrize("account_origin", ["self_signup", "org_invite"])
def test_a_public_account_without_memberships_has_no_organization(account_origin: str):
    assert resolve_account_organization((), account_origin) == NoOrganization()


def test_a_legacy_user_without_memberships_stays_unbound():
    assert resolve_account_organization((), None) == LeaveUnbound()


@pytest.mark.parametrize("account_origin", [None, "self_signup"])
def test_two_memberships_are_ambiguous(account_origin: str | None):
    assert resolve_account_organization(("org-a", "org-b"), account_origin) == AmbiguousOrganization()


@pytest.mark.parametrize(
    ("user_row", "expected"),
    [
        (SimpleNamespace(metadata={"account_origin": "self_signup", "other": 1}), "self_signup"),
        ({"metadata": {"account_origin": "org_invite"}}, "org_invite"),
        (SimpleNamespace(metadata={"other": 1}), None),
        (SimpleNamespace(metadata=None), None),
        (SimpleNamespace(metadata={"account_origin": 7}), None),
        (SimpleNamespace(metadata="not a mapping"), None),
        (None, None),
    ],
)
def test_account_origin_is_read_from_the_user_rows_metadata(user_row: object, expected: str | None):
    assert account_origin_of(user_row) == expected
