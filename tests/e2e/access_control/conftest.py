"""Access-control suite client fixtures; lifecycle/liveness gate/marker live in the parent conftest."""

import pytest

from access_control_client import AccessControlClient, build_client
from proxy_client import ProxyClient
from self_signup_client import SelfSignupClient
from self_signup_client import build_client as build_signup_client


@pytest.fixture(scope="session")
def client(proxy: ProxyClient) -> AccessControlClient:
    return build_client(proxy)


@pytest.fixture(scope="session")
def signup_client(proxy: ProxyClient) -> SelfSignupClient:
    return build_signup_client(proxy)
