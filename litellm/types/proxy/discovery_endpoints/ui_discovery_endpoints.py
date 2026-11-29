from pydantic import ConfigDict, Field

from litellm.types.llms.base import LiteLLMBaseModel
from litellm.types.proxy.control_plane_endpoints import WorkerRegistryEntry


class UiPasswordPolicy(LiteLLMBaseModel):
    model_config = ConfigDict(frozen=True)

    min_length: int
    require_uppercase: bool
    require_lowercase: bool
    require_numbers: bool
    require_special_characters: bool


class UiDiscoveryEndpoints(LiteLLMBaseModel):
    server_root_path: str
    proxy_base_url: str | None
    gateway_base_url: str | None = None
    auto_redirect_to_sso: bool
    admin_ui_disabled: bool
    sso_configured: bool
    hide_default_credentials_hint: bool = False
    is_control_plane: bool = False
    mcp_stdio_enabled: bool = False
    use_si_terminology: bool = False
    claude_code_marketplace_auth_required: bool = False
    self_signup_enabled: bool = False
    password_policy: UiPasswordPolicy | None = None
    workers: list[WorkerRegistryEntry] = Field(default=[])
