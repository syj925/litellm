import pytest

from litellm.proxy._types import ConfigGeneralSettings
from litellm.types.proxy.management_endpoints.signup import SelfSignupOff, SelfSignupOn

_LEFTOVER_SIGNUP_KEYS = {"tier_id": "free", "models": ["gpt-mini"], "max_budget": 1}


@pytest.mark.parametrize("enabled", [False, "false", "False"])
def test_turning_signup_off_keeps_the_rest_of_its_settings_valid(enabled: object) -> None:
    settings = ConfigGeneralSettings.model_validate({"self_signup": {"enabled": enabled, **_LEFTOVER_SIGNUP_KEYS}})

    assert settings.self_signup == SelfSignupOff()


@pytest.mark.parametrize("self_signup", [{}, _LEFTOVER_SIGNUP_KEYS], ids=["empty-block", "leftover-keys"])
def test_a_signup_block_without_an_enabled_flag_leaves_signup_off(self_signup: dict[str, object]) -> None:
    settings = ConfigGeneralSettings.model_validate({"self_signup": self_signup})

    assert settings.self_signup == SelfSignupOff()


@pytest.mark.parametrize("enabled", [True, "true", " TRUE "])
def test_an_env_substituted_true_turns_signup_on(enabled: object) -> None:
    settings = ConfigGeneralSettings.model_validate({"self_signup": {"enabled": enabled, **_LEFTOVER_SIGNUP_KEYS}})

    assert isinstance(settings.self_signup, SelfSignupOn)
    assert settings.self_signup.tier_id == "free"
