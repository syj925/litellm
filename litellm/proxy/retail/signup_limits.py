import hashlib
import hmac
import os
from collections.abc import Mapping
from typing import Final

import psycopg
from fastapi import Request

from litellm._logging import verbose_proxy_logger
from litellm.proxy.auth.login_throttle import TRUSTED_PROXY_RANGES_KEY, declared_proxy_ranges, source_group
from litellm.proxy.auth.network import TrustedProxyConfig, resolve_client_ip

from .store import WalletStore

TRUSTED_PROXY_RANGES_ENV: Final = "RETAIL_TRUSTED_PROXY_RANGES"
GLOBAL_HOURLY_LIMIT_ENV: Final = "RETAIL_SIGNUP_GLOBAL_HOURLY_LIMIT"
DEFAULT_GLOBAL_HOURLY_LIMIT: Final = 60
SOURCE_HOURLY_LIMIT: Final = 5
GLOBAL_BUCKET: Final = "global"

_UPSERT_ATTEMPT: Final = """INSERT INTO retail_signup_limits(source_hash,attempts) VALUES (%(bucket)s,1)
   ON CONFLICT(source_hash) DO UPDATE SET
       attempts=CASE WHEN retail_signup_limits.window_started_at < now()-interval '1 hour'
           THEN 1 ELSE LEAST(retail_signup_limits.attempts+1,%(ceiling)s) END,
       window_started_at=CASE WHEN retail_signup_limits.window_started_at < now()-interval '1 hour'
           THEN now() ELSE retail_signup_limits.window_started_at END
   RETURNING attempts"""


def trusted_proxy_ranges(general_settings: Mapping[str, object]) -> tuple[str, ...]:
    raw: Final = os.environ.get(TRUSTED_PROXY_RANGES_ENV, "").strip()
    configured: Final = {TRUSTED_PROXY_RANGES_KEY: raw} if raw else general_settings
    if configured.get(TRUSTED_PROXY_RANGES_KEY) is None:
        return ()
    declared: Final = declared_proxy_ranges(configured)
    if declared is None:
        verbose_proxy_logger.warning("Trusted proxy ranges for sign-up are invalid; X-Forwarded-For is ignored")
        return ()
    return declared


def global_hourly_limit() -> int:
    raw: Final = os.environ.get(GLOBAL_HOURLY_LIMIT_ENV, "").strip()
    if not raw:
        return DEFAULT_GLOBAL_HOURLY_LIMIT
    if raw.isdecimal() and int(raw) > 0:
        return int(raw)
    verbose_proxy_logger.warning(
        "%s must be a positive integer; using %d", GLOBAL_HOURLY_LIMIT_ENV, DEFAULT_GLOBAL_HOURLY_LIMIT
    )
    return DEFAULT_GLOBAL_HOURLY_LIMIT


def signup_source_hash(request: Request, general_settings: Mapping[str, object]) -> str:
    proxies: Final = trusted_proxy_ranges(general_settings)
    client_ip, _ = resolve_client_ip(
        request, TrustedProxyConfig(use_forwarded_for=bool(proxies), trusted_proxy_cidrs=proxies)
    )
    secret: Final = os.environ.get("RETAIL_RATE_LIMIT_SECRET") or os.environ.get("LITELLM_MASTER_KEY", "retail-signup")
    return hmac.new(secret.encode(), source_group(client_ip or "unknown").encode(), hashlib.sha256).hexdigest()


async def _count_attempt(connection: psycopg.AsyncConnection, bucket: str, ceiling: int) -> int | None:
    cursor: Final = await connection.execute(_UPSERT_ATTEMPT, {"bucket": bucket, "ceiling": ceiling + 1})
    row: Final = await cursor.fetchone()
    return row["attempts"] if row is not None and isinstance(row["attempts"], int) else None


async def consume_signup_limit(store: WalletStore, source_hash: str) -> bool:
    global_limit: Final = global_hourly_limit()
    async with store.transaction() as connection:
        source_attempts: Final = await _count_attempt(connection, source_hash, SOURCE_HOURLY_LIMIT)
        if source_attempts is None or source_attempts > SOURCE_HOURLY_LIMIT:
            return False
        site_attempts: Final = await _count_attempt(connection, GLOBAL_BUCKET, global_limit)
        return site_attempts is not None and site_attempts <= global_limit
