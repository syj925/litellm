"""
Tests for the invite-link onboarding endpoints.

Covers the security behavior of:
  GET  /onboarding/get_token   – rejects already-used links and returns only a
                                  short-lived onboarding token, not a UI session key
  POST /onboarding/claim_token – requires that onboarding token; mints the UI
                                  session key only after the password is written
"""

import hashlib
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Final
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import jwt
import pytest
import respx
from fastapi import HTTPException

import litellm
from litellm.proxy._types import InvitationClaim, ProxyException

_POLICY_NO_BREACH_CHECK = {"password_policy_check_breached_passwords": False}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _AsyncTx:
    def __init__(self, db: MagicMock):
        self.db = db

    async def __aenter__(self) -> MagicMock:
        return self.db

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _make_invite(
    *, is_accepted: bool, expired: bool = False, claimed: bool = False
) -> MagicMock:
    now = litellm.utils.get_utc_datetime()
    invite = MagicMock()
    invite.id = "invite-abc"
    invite.user_id = "user-123"
    invite.is_accepted = is_accepted
    invite.expires_at = now - timedelta(days=1) if expired else now + timedelta(days=6)
    invite.accepted_at = now if claimed else None
    invite.created_by = "default_user_id"
    return invite


def _make_user() -> MagicMock:
    user = MagicMock()
    user.user_id = "user-123"
    user.user_email = "alice@example.com"
    user.user_role = "internal_user"
    return user


def _make_prisma(invite: MagicMock, user: MagicMock | None = None) -> MagicMock:
    prisma = MagicMock()
    prisma.db.litellm_invitationlink.find_unique = AsyncMock(return_value=invite)
    prisma.db.litellm_invitationlink.update = AsyncMock()
    prisma.db.litellm_invitationlink.update_many = AsyncMock(return_value=1)
    prisma.db.litellm_usertable.find_unique = AsyncMock(return_value=user)
    prisma.db.litellm_usertable.update = AsyncMock(return_value=user)
    prisma.db.tx = MagicMock(return_value=_AsyncTx(prisma.db))
    prisma.db.litellm_organizationmembership.find_many = AsyncMock(return_value=[])
    return prisma


def _make_onboarding_token(
    *,
    invitation_link: str = "invite-abc",
    user_id: str = "user-123",
    token_type: str = "litellm_onboarding",
    master_key: str = "sk-test",
) -> str:
    return jwt.encode(
        {
            "token_type": token_type,
            "invitation_link": invitation_link,
            "user_id": user_id,
            "exp": litellm.utils.get_utc_datetime() + timedelta(minutes=15),
        },
        master_key,
        algorithm="HS256",
    )


def _make_claim_request(token: str | None = None) -> MagicMock:
    request = MagicMock()
    request.headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    request.base_url = "http://localhost:4000/"
    return request


# ---------------------------------------------------------------------------
# GET /onboarding/get_token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_token_rejects_already_used_link():
    """
    If is_accepted is True the link was already claimed.
    The endpoint must raise 401 *before* returning any user data.
    """
    from litellm.proxy.proxy_server import onboarding

    invite = _make_invite(is_accepted=True)
    prisma = _make_prisma(invite)
    request = MagicMock()

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await onboarding(invite_link="invite-abc", request=request)

    assert exc_info.value.status_code == 401
    assert "already been used" in exc_info.value.detail["error"]
    # The user table must never have been queried
    prisma.db.litellm_usertable.find_unique.assert_not_called()


@pytest.mark.asyncio
async def test_get_token_rejects_expired_link():
    """An expired link must raise 401 regardless of is_accepted."""
    from litellm.proxy.proxy_server import onboarding

    invite = _make_invite(is_accepted=False, expired=True)
    prisma = _make_prisma(invite)
    request = MagicMock()

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await onboarding(invite_link="invite-abc", request=request)

    assert exc_info.value.status_code == 401
    assert "expired" in exc_info.value.detail["error"]


@pytest.mark.asyncio
async def test_get_token_rejects_missing_link():
    """A link that does not exist in the DB must raise 401."""
    from litellm.proxy.proxy_server import onboarding

    prisma = _make_prisma(invite=None)  # type: ignore[arg-type]
    request = MagicMock()

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await onboarding(invite_link="nonexistent", request=request)

    assert exc_info.value.status_code == 401
    assert "does not exist" in exc_info.value.detail["error"]


@pytest.mark.asyncio
async def test_get_token_returns_onboarding_token_without_minting_ui_key():
    """
    A valid, unused link should return a short-lived onboarding token, but
    must not reserve the invite or mint a usable UI/API key on GET.
    """
    from litellm.proxy.proxy_server import onboarding

    invite = _make_invite(is_accepted=False)
    user = _make_user()
    prisma = _make_prisma(invite, user)
    request = MagicMock()
    request.base_url = "http://localhost:4000/"

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch("litellm.proxy.proxy_server.general_settings", {}),
        patch("litellm.proxy.proxy_server.premium_user", False),
        patch(
            "litellm.proxy.proxy_server.generate_key_helper_fn",
            new_callable=AsyncMock,
        ) as mock_generate_key,
        patch(
            "litellm.proxy.proxy_server.get_custom_url",
            return_value="http://localhost:4000/",
        ),
        patch(
            "litellm.proxy.proxy_server.get_disabled_non_admin_personal_key_creation",
            return_value=False,
        ),
        patch("litellm.proxy.proxy_server.get_server_root_path", return_value=""),
    ):
        result = await onboarding(invite_link="invite-abc", request=request)

    # Endpoint succeeded
    assert "token" in result
    assert "login_url" in result

    outer_claims = jwt.decode(result["token"], "sk-test", algorithms=["HS256"])
    onboarding_token = outer_claims["key"]
    onboarding_claims = jwt.decode(onboarding_token, "sk-test", algorithms=["HS256"])
    assert onboarding_claims["token_type"] == "litellm_onboarding"
    assert onboarding_claims["invitation_link"] == "invite-abc"
    assert onboarding_claims["user_id"] == "user-123"
    assert not onboarding_token.startswith("sk-")

    mock_generate_key.assert_not_called()
    prisma.db.litellm_invitationlink.update_many.assert_not_called()
    prisma.db.litellm_invitationlink.update.assert_not_called()


# ---------------------------------------------------------------------------
# POST /onboarding/claim_token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_claim_token_rejects_already_used_link():
    """
    If is_accepted is True, the password has already been set.
    A second claim attempt must be rejected with 401.
    """
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=True, claimed=True)
    prisma = _make_prisma(invite)
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    with patch("litellm.proxy.proxy_server.prisma_client", prisma):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=_make_claim_request())

    assert exc_info.value.status_code == 401
    assert "already been used" in exc_info.value.detail["error"]
    # Password must never have been written
    prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
async def test_claim_token_rejects_expired_link():
    """An expired link must be rejected even if is_accepted is False."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False, expired=True)
    prisma = _make_prisma(invite)
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    with patch("litellm.proxy.proxy_server.prisma_client", prisma):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=_make_claim_request())

    assert exc_info.value.status_code == 401
    assert "expired" in exc_info.value.detail["error"]


@pytest.mark.asyncio
async def test_claim_token_rejects_mismatched_user_id():
    """The user_id in the request must match the one on the invite."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite)
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="wrong-user",
        password="NewP@ssw0rd123",
    )

    with patch("litellm.proxy.proxy_server.prisma_client", prisma):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=_make_claim_request())

    assert exc_info.value.status_code == 401
    assert "does not match" in exc_info.value.detail["error"]
    assert "user-123" not in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_claim_token_rejects_missing_onboarding_token():
    """The password endpoint must require the onboarding token returned by get_token."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite)
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch("litellm.proxy.proxy_server.general_settings", {}),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=_make_claim_request())

    assert exc_info.value.status_code == 401
    assert "Missing onboarding session" in exc_info.value.detail["error"]
    prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
async def test_claim_token_rejects_wrong_onboarding_session():
    """The onboarding token must be bound to the invite and user being claimed."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite)
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )
    request = _make_claim_request(
        _make_onboarding_token(invitation_link="other-invite")
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch("litellm.proxy.proxy_server.general_settings", {}),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=request)

    assert exc_info.value.status_code == 401
    assert "Invalid onboarding session" in exc_info.value.detail["error"]
    prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
async def test_claim_token_rejects_invalid_bearer_token():
    """A regular API key must not be accepted as an onboarding token."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite)
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )
    request = _make_claim_request("sk-regular-key")

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch("litellm.proxy.proxy_server.general_settings", {}),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=request)

    assert exc_info.value.status_code == 401
    assert "Invalid onboarding session" in exc_info.value.detail["error"]
    prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
async def test_claim_token_rejects_concurrent_reuse_before_password_write():
    """Only the first valid claim may reserve the invitation."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite)
    prisma.db.litellm_invitationlink.update_many = AsyncMock(return_value=0)
    request = _make_claim_request(_make_onboarding_token())
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch(  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
            "litellm.proxy.proxy_server.general_settings", _POLICY_NO_BREACH_CHECK
        ),
        patch(
            "litellm.proxy.auth.login_utils.generate_key_helper_fn",
            new_callable=AsyncMock,
        ) as mock_generate_key,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=request)

    assert exc_info.value.status_code == 401
    assert "already been used" in exc_info.value.detail["error"]
    prisma.db.litellm_usertable.update.assert_not_called()
    mock_generate_key.assert_not_called()


@pytest.mark.asyncio
async def test_claim_token_sets_accepted_at_after_password_written():
    """
    A valid first-time claim must:
      1. Write the hashed password to the user table.
      2. Set accepted_at on the invitation link after the password write succeeds.
    """
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    user = _make_user()
    prisma = _make_prisma(invite, user)
    request = _make_claim_request(_make_onboarding_token())

    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    mock_token_response = {"token": "sk-generated-key", "user_id": "user-123"}

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch(  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
            "litellm.proxy.proxy_server.general_settings", _POLICY_NO_BREACH_CHECK
        ),
        patch("litellm.proxy.proxy_server.premium_user", False),
        patch(
            "litellm.proxy.auth.login_utils.generate_key_helper_fn",
            new_callable=AsyncMock,
            return_value=mock_token_response,
        ),
        patch(
            "litellm.proxy.proxy_server.get_custom_url",
            return_value="http://localhost:4000/",
        ),
        patch(
            "litellm.proxy.proxy_server.get_disabled_non_admin_personal_key_creation",
            return_value=False,
        ),
        patch("litellm.proxy.proxy_server.get_server_root_path", return_value=""),
    ):
        result = await claim_onboarding_link(data=data, request=request)

    # Password was written
    prisma.db.litellm_invitationlink.update_many.assert_called_once()
    reserve_kwargs = prisma.db.litellm_invitationlink.update_many.call_args.kwargs
    assert reserve_kwargs["where"] == {"id": "invite-abc", "is_accepted": False}
    assert reserve_kwargs["data"]["is_accepted"] is True
    prisma.db.litellm_usertable.update.assert_called_once()
    call_kwargs = prisma.db.litellm_usertable.update.call_args
    assert call_kwargs.kwargs["where"] == {"user_id": "user-123"}
    assert "password" in call_kwargs.kwargs["data"]
    # A freshly claimed, policy-screened password lifts any pending forced
    # reset and re-arms the login-time breach screen.
    assert call_kwargs.kwargs["data"]["password_reset_required"] is False
    assert call_kwargs.kwargs["data"]["last_breach_check_at"] is None

    # is_accepted was flipped to True on the invitation link
    prisma.db.litellm_invitationlink.update.assert_called_once()
    link_update_data = prisma.db.litellm_invitationlink.update.call_args.kwargs["data"]
    assert "is_accepted" not in link_update_data
    assert link_update_data["accepted_at"] is not None
    outer_claims = jwt.decode(result["token"], "sk-test", algorithms=["HS256"])
    assert outer_claims["key"] == "sk-generated-key"


@pytest.mark.asyncio
async def test_claim_token_revokes_existing_ui_sessions():
    """A claimed invite/reset link changes the password; any UI session minted
    under the old password may be in hostile hands and must be revoked. The
    sweep runs before the fresh session key is minted, so revoke-all is safe."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    user = _make_user()
    prisma = _make_prisma(invite, user)
    request = _make_claim_request(_make_onboarding_token())

    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    mock_token_response = {"token": "sk-generated-key", "user_id": "user-123"}
    revoke_mock = AsyncMock(return_value=1)
    mint_order: list[str] = []

    async def _mint(*args, **kwargs):
        mint_order.append("mint")
        return mock_token_response

    async def _revoke(*args, **kwargs):
        mint_order.append("revoke")
        return 1

    revoke_mock.side_effect = _revoke

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch(  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
            "litellm.proxy.proxy_server.general_settings", _POLICY_NO_BREACH_CHECK
        ),
        patch("litellm.proxy.proxy_server.premium_user", False),
        patch(
            "litellm.proxy.auth.login_utils.generate_key_helper_fn",
            new_callable=AsyncMock,
            side_effect=_mint,
        ),
        patch(
            "litellm.proxy.management_endpoints.session_endpoints.revoke_ui_session_keys",
            revoke_mock,
        ),
        patch(
            "litellm.proxy.proxy_server.get_custom_url",
            return_value="http://localhost:4000/",
        ),
        patch(
            "litellm.proxy.proxy_server.get_disabled_non_admin_personal_key_creation",
            return_value=False,
        ),
        patch("litellm.proxy.proxy_server.get_server_root_path", return_value=""),
    ):
        await claim_onboarding_link(data=data, request=request)

    revoke_mock.assert_awaited_once()
    assert revoke_mock.await_args.kwargs["user_id"] == "user-123"
    # The sweep must precede the mint or it would kill the fresh session too.
    assert mint_order == ["revoke", "mint"]


@pytest.mark.asyncio
async def test_claim_token_rolls_back_invite_when_session_key_mint_fails():
    """A session key failure must not leave the invite permanently consumed."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    user = _make_user()
    prisma = _make_prisma(invite, user)
    request = _make_claim_request(_make_onboarding_token())

    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="NewP@ssw0rd123",
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch(  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
            "litellm.proxy.proxy_server.general_settings", _POLICY_NO_BREACH_CHECK
        ),
        patch(
            "litellm.proxy.auth.login_utils.generate_key_helper_fn",
            new_callable=AsyncMock,
            side_effect=Exception("key mint failed"),
        ),
    ):
        with pytest.raises(HTTPException) as exc_info:
            await claim_onboarding_link(data=data, request=request)

    assert exc_info.value.status_code == 500
    assert "Failed to create onboarding session" in exc_info.value.detail["error"]
    assert prisma.db.litellm_invitationlink.update_many.call_count == 2
    rollback_kwargs = prisma.db.litellm_invitationlink.update_many.call_args_list[
        1
    ].kwargs
    assert rollback_kwargs["where"] == {
        "id": "invite-abc",
        "is_accepted": True,
    }
    assert rollback_kwargs["data"]["accepted_at"] is None
    assert rollback_kwargs["data"]["is_accepted"] is False


def _prisma_with_memberships(user: MagicMock, *organization_ids: str) -> MagicMock:
    from types import SimpleNamespace

    prisma = _make_prisma(_make_invite(is_accepted=False), user)
    prisma.db.litellm_organizationmembership.find_many = AsyncMock(
        return_value=[SimpleNamespace(organization_id=organization_id) for organization_id in organization_ids]
    )
    return prisma


async def _claim(
    prisma: MagicMock, mock_generate_key: AsyncMock, general_settings: Mapping[str, object] = _POLICY_NO_BREACH_CHECK
) -> str:
    from litellm.proxy.proxy_server import claim_onboarding_link

    data = InvitationClaim(invitation_link="invite-abc", user_id="user-123", password="NewP@ssw0rd123")

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch(  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
            "litellm.proxy.proxy_server.general_settings", dict(general_settings)
        ),
        patch(  # test-quality-ok: the session key row is written by generate_key_helper_fn; its kwargs are the contract
            "litellm.proxy.auth.login_utils.generate_key_helper_fn", mock_generate_key
        ),
    ):
        response: Final = await claim_onboarding_link(data=data, request=_make_claim_request(_make_onboarding_token()))
    token: Final = response["token"]
    assert isinstance(token, str)
    return token


@pytest.mark.asyncio
async def test_claimed_session_is_a_bounded_password_session_bound_to_the_org():
    from litellm.proxy.auth.login_utils import PASSWORD_SESSION_METADATA

    mock_generate_key = AsyncMock(return_value={"token": "sk-generated-key"})

    token = await _claim(_prisma_with_memberships(_make_user(), "org-1"), mock_generate_key)

    key_kwargs = mock_generate_key.call_args.kwargs
    assert key_kwargs["metadata"] == dict(PASSWORD_SESSION_METADATA)
    assert key_kwargs["organization_id"] == "org-1"
    claims = jwt.decode(token, "sk-test", algorithms=["HS256"])
    assert claims["key"] == "sk-generated-key"
    assert claims["exp"] > litellm.utils.get_utc_datetime().timestamp()


@pytest.mark.asyncio
async def test_claim_by_a_public_account_without_memberships_is_refused_and_released():
    user = _make_user()
    user.metadata = {"account_origin": "org_invite"}
    prisma = _prisma_with_memberships(user)
    mock_generate_key = AsyncMock(return_value={"token": "sk-generated-key"})

    with pytest.raises(HTTPException) as exc_info:
        await _claim(prisma, mock_generate_key)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == {
        "error": "Your account is not part of an organization. Ask an organization admin to invite you."
    }
    mock_generate_key.assert_not_called()
    release = prisma.db.litellm_invitationlink.update_many.call_args_list[-1].kwargs
    assert release["where"] == {"id": "invite-abc", "is_accepted": True}
    assert release["data"]["is_accepted"] is False


def _prisma_for_invite_from(*, inviter_role: str, target_password: str | None) -> MagicMock:
    from types import SimpleNamespace

    invite = _make_invite(is_accepted=False)
    invite.created_by = "inviter-1"
    target = _make_user()
    target.password = target_password
    target.sso_user_id = None
    target.teams = []
    target.organization_memberships = [SimpleNamespace(organization_id="org-1")]
    users = {"inviter-1": SimpleNamespace(user_id="inviter-1", user_role=inviter_role), "user-123": target}
    memberships = (
        SimpleNamespace(user_id="inviter-1", organization_id="org-1", user_role="org_admin"),
        SimpleNamespace(user_id="user-123", organization_id="org-1", user_role="internal_user"),
    )

    def find_user(where: Mapping[str, str], include: object = None) -> SimpleNamespace | MagicMock | None:
        return users.get(where["user_id"])

    def find_memberships(where: Mapping[str, str]) -> list[SimpleNamespace]:
        return [m for m in memberships if all(getattr(m, k) == v for k, v in where.items())]

    prisma = _make_prisma(invite, target)
    prisma.db.litellm_usertable.find_unique = AsyncMock(side_effect=find_user)
    prisma.db.litellm_organizationmembership.find_many = AsyncMock(side_effect=find_memberships)
    prisma.db.litellm_teamtable.find_many = AsyncMock(return_value=[])
    return prisma


@pytest.mark.asyncio
async def test_claim_of_an_org_admin_invite_for_an_account_that_has_a_password_is_refused() -> None:
    prisma = _prisma_for_invite_from(inviter_role="internal_user", target_password="scrypt:old-hash")
    mock_generate_key = AsyncMock(return_value={"token": "sk-generated-key"})

    with pytest.raises(HTTPException) as exc_info:
        await _claim(prisma, mock_generate_key)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == {"error": "This invitation link is no longer valid."}
    prisma.db.litellm_usertable.update.assert_not_called()
    prisma.db.litellm_invitationlink.update_many.assert_not_called()
    mock_generate_key.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("inviter_role", "target_password"),
    [("internal_user", None), ("proxy_admin", "scrypt:old-hash")],
    ids=["org-admin-invites-fresh-teammate", "proxy-admin-resets-a-password"],
)
async def test_claim_of_a_still_permitted_invite_sets_the_password(
    inviter_role: str, target_password: str | None
) -> None:
    prisma = _prisma_for_invite_from(inviter_role=inviter_role, target_password=target_password)

    token = await _claim(prisma, AsyncMock(return_value={"token": "sk-generated-key"}))

    assert jwt.decode(token, "sk-test", algorithms=["HS256"])["key"] == "sk-generated-key"
    prisma.db.litellm_usertable.update.assert_called_once()


@pytest.mark.asyncio
async def test_claim_of_a_link_an_invite_email_issued_in_the_invitees_name_sets_the_password() -> None:
    prisma = _prisma_for_invite_from(inviter_role="internal_user", target_password=None)
    invite = prisma.db.litellm_invitationlink.find_unique.return_value
    invite.created_by = invite.user_id

    token = await _claim(prisma, AsyncMock(return_value={"token": "sk-generated-key"}))

    assert jwt.decode(token, "sk-test", algorithms=["HS256"])["key"] == "sk-generated-key"
    prisma.db.litellm_usertable.update.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("inviter_role", "allowed"),
    [("internal_user", False), ("proxy_admin", True)],
    ids=["org-admin-invite", "proxy-admin-invite"],
)
async def test_claim_while_jwt_sign_in_is_on_only_honours_proxy_admin_invites(inviter_role: str, allowed: bool) -> None:
    prisma = _prisma_for_invite_from(inviter_role=inviter_role, target_password=None)
    claim = _claim(
        prisma,
        AsyncMock(return_value={"token": "sk-generated-key"}),
        {**_POLICY_NO_BREACH_CHECK, "enable_jwt_auth": True},
    )

    if allowed:
        await claim
        prisma.db.litellm_usertable.update.assert_called_once()
    else:
        with pytest.raises(HTTPException) as exc_info:
            await claim
        assert exc_info.value.status_code == 401
        prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
async def test_claim_of_a_link_issued_in_the_invitees_name_after_they_set_a_password_is_refused() -> None:
    prisma = _prisma_for_invite_from(inviter_role="internal_user", target_password="scrypt:old-hash")
    invite = prisma.db.litellm_invitationlink.find_unique.return_value
    invite.created_by = invite.user_id
    mock_generate_key = AsyncMock(return_value={"token": "sk-generated-key"})

    with pytest.raises(HTTPException) as exc_info:
        await _claim(prisma, mock_generate_key)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == {"error": "This invitation link is no longer valid."}
    prisma.db.litellm_usertable.update.assert_not_called()
    mock_generate_key.assert_not_called()


_NOON: Final = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def _invite_expired_an_hour_ago_today() -> MagicMock:
    invite = _make_invite(is_accepted=False)
    invite.expires_at = _NOON - timedelta(hours=1)
    return invite


@pytest.mark.asyncio
async def test_get_token_refuses_a_link_that_expired_earlier_the_same_day() -> None:
    from litellm.proxy.proxy_server import onboarding

    prisma = _make_prisma(_invite_expired_an_hour_ago_today(), _make_user())

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),
        patch("litellm.utils.get_utc_datetime", return_value=_NOON),
        pytest.raises(HTTPException) as exc_info,
    ):
        await onboarding(invite_link="invite-abc", request=MagicMock())

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == {"error": "Invitation link has expired."}


@pytest.mark.asyncio
async def test_claim_token_refuses_a_link_that_expired_earlier_the_same_day() -> None:
    from litellm.proxy.proxy_server import claim_onboarding_link

    prisma = _make_prisma(_invite_expired_an_hour_ago_today(), _make_user())
    data = InvitationClaim(invitation_link="invite-abc", user_id="user-123", password="NewP@ssw0rd123")

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),
        patch("litellm.utils.get_utc_datetime", return_value=_NOON),
        pytest.raises(HTTPException) as exc_info,
    ):
        await claim_onboarding_link(data=data, request=_make_claim_request(_make_onboarding_token()))

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == {"error": "Invitation link has expired."}
    prisma.db.litellm_usertable.update.assert_not_called()


# ---------------------------------------------------------------------------
# POST /onboarding/claim_token - password policy
# ---------------------------------------------------------------------------


def _hibp_url_for(password: str) -> str:
    sha1 = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    return f"https://api.pwnedpasswords.com/range/{sha1[:5]}"


def _hibp_suffix_for(password: str) -> str:
    return hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()[5:]


@pytest.mark.asyncio
async def test_claim_token_rejects_short_password_before_consuming_invite():
    """Default policy requires 12 characters; the invite must stay claimable."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite, _make_user())
    request = _make_claim_request(_make_onboarding_token())
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password="Sh0rt!pw",
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),  # test-quality-ok: same as above
        patch("litellm.proxy.proxy_server.general_settings", {}),  # test-quality-ok: same as above
    ):
        with pytest.raises(ProxyException) as exc_info:
            await claim_onboarding_link(data=data, request=request)

    assert exc_info.value.code == "400"
    assert "at least 12 characters" in exc_info.value.message
    prisma.db.litellm_invitationlink.update_many.assert_not_called()
    prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
@respx.mock
async def test_claim_token_rejects_breached_password_before_consuming_invite(httpx_transport):
    """A password found in the HIBP corpus must be rejected and never stored."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    password = "P@ssword123456"
    respx.get(_hibp_url_for(password)).mock(
        return_value=httpx.Response(200, text=f"{_hibp_suffix_for(password)}:1387")
    )

    invite = _make_invite(is_accepted=False)
    prisma = _make_prisma(invite, _make_user())
    request = _make_claim_request(_make_onboarding_token())
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password=password,
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),  # test-quality-ok: same as above
        patch("litellm.proxy.proxy_server.general_settings", {}),  # test-quality-ok: same as above
    ):
        with pytest.raises(ProxyException) as exc_info:
            await claim_onboarding_link(data=data, request=request)

    assert exc_info.value.code == "400"
    assert "data breaches" in exc_info.value.message
    prisma.db.litellm_invitationlink.update_many.assert_not_called()
    prisma.db.litellm_usertable.update.assert_not_called()


@pytest.mark.asyncio
@respx.mock
async def test_claim_token_fails_open_when_hibp_unreachable(httpx_transport):
    """An HIBP outage must never block onboarding: the claim proceeds."""
    from litellm.proxy.proxy_server import claim_onboarding_link

    password = "NewP@ssw0rd-2026"
    respx.get(_hibp_url_for(password)).mock(side_effect=httpx.ConnectError("no route to host"))

    invite = _make_invite(is_accepted=False)
    user = _make_user()
    prisma = _make_prisma(invite, user)
    request = _make_claim_request(_make_onboarding_token())
    data = InvitationClaim(
        invitation_link="invite-abc",
        user_id="user-123",
        password=password,
    )

    with (
        patch("litellm.proxy.proxy_server.prisma_client", prisma),  # test-quality-ok: claim_onboarding_link reads proxy_server module globals; no injection seam
        patch("litellm.proxy.proxy_server.master_key", "sk-test"),  # test-quality-ok: same as above
        patch("litellm.proxy.proxy_server.general_settings", {}),  # test-quality-ok: same as above
        patch("litellm.proxy.proxy_server.premium_user", False),  # test-quality-ok: same as above
        patch(  # test-quality-ok: same as above
            "litellm.proxy.auth.login_utils.generate_key_helper_fn",
            new_callable=AsyncMock,
            return_value={"token": "sk-generated-key", "user_id": "user-123"},
        ),
        patch(  # test-quality-ok: same as above
            "litellm.proxy.proxy_server.get_custom_url",
            return_value="http://localhost:4000/",
        ),
        patch(  # test-quality-ok: same as above
            "litellm.proxy.proxy_server.get_disabled_non_admin_personal_key_creation",
            return_value=False,
        ),
        patch("litellm.proxy.proxy_server.get_server_root_path", return_value=""),  # test-quality-ok: same as above
    ):
        result = await claim_onboarding_link(data=data, request=request)

    assert "token" in result
    prisma.db.litellm_usertable.update.assert_called_once()
