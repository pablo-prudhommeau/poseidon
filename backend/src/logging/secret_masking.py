"""Masking of secrets in every text Poseidon logs or sends to Telegram.

Part of Poseidon, logging layer. Replaces the configured access keys and wallet
mnemonics, and any key passed as a URL query parameter, with a fixed mark. Reads
the application settings; writes nothing.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Final, Optional
from urllib.parse import parse_qsl, urlsplit

SECRET_MARK: Final[str] = "[masked]"

_MINIMUM_SECRET_LENGTH: Final[int] = 8
_MINIMUM_URL_PATH_SECRET_LENGTH: Final[int] = 16

_SECRET_QUERY_PARAMETER_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"((?:[?&]|&amp;)(?:api[-_]?key|access[-_]?token|token|key|secret|password)=)[^&\s'\"<>]+",
    re.IGNORECASE,
)


def mask_secrets(text: str) -> str:
    # The settings module imports modules that create loggers, hence the local import.
    from src.configuration.config import settings

    configured_secret_pattern = _build_configured_secret_pattern(
        plain_secrets=(
            settings.ROUTESCAN_API_KEY,
            settings.LIFI_API_KEY,
            settings.OPENAI_API_KEY,
            settings.TELEGRAM_BOT_TOKEN,
            settings.TRADING_WALLET_MNEMONIC,
            settings.AAVE_DCA_WALLET_MNEMONIC,
            settings.AAVE_SENTINEL_WALLET_MNEMONIC,
        ),
        secret_urls=(
            settings.RPC_PREMIUM_URL_AVALANCHE,
            settings.RPC_PREMIUM_URL_BASE,
            settings.RPC_PREMIUM_URL_BSC,
            settings.RPC_PREMIUM_URL_ETHEREUM,
            settings.RPC_PREMIUM_URL_ROBINHOOD,
            settings.RPC_PREMIUM_URL_SOLANA,
        ),
    )
    masked_text = text
    if configured_secret_pattern is not None:
        masked_text = configured_secret_pattern.sub(SECRET_MARK, masked_text)
    return _SECRET_QUERY_PARAMETER_PATTERN.sub(rf"\g<1>{SECRET_MARK}", masked_text)


@lru_cache(maxsize=1)
def _build_configured_secret_pattern(
    plain_secrets: tuple[str, ...],
    secret_urls: tuple[str, ...],
) -> Optional[re.Pattern[str]]:
    secrets: set[str] = {
        plain_secret.strip()
        for plain_secret in plain_secrets
        if len(plain_secret.strip()) >= _MINIMUM_SECRET_LENGTH
    }
    for secret_url in secret_urls:
        secrets.update(_extract_url_secrets(secret_url.strip()))
    if not secrets:
        return None
    longest_first_secrets = sorted(secrets, key=len, reverse=True)
    return re.compile("|".join(re.escape(secret) for secret in longest_first_secrets))


def _extract_url_secrets(url: str) -> set[str]:
    url_parts = urlsplit(url)
    url_secrets: set[str] = {
        path_segment
        for path_segment in url_parts.path.split("/")
        if len(path_segment) >= _MINIMUM_URL_PATH_SECRET_LENGTH
    }
    candidate_secrets: list[str] = [value for _, value in parse_qsl(url_parts.query)]
    if url_parts.password is not None:
        candidate_secrets.append(url_parts.password)
    url_secrets.update(
        candidate_secret
        for candidate_secret in candidate_secrets
        if len(candidate_secret) >= _MINIMUM_SECRET_LENGTH
    )
    return url_secrets
