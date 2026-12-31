from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Optional

import httpx

from src.integrations.http.http_retry_constants import (
    HTTP_RETRY_AFTER_MAXIMUM_SECONDS,
    HTTP_TOO_MANY_REQUESTS_STATUS_CODE,
    HTTP_TRANSIENT_GATEWAY_STATUS_CODES,
    HTTP_TRANSIENT_RETRY_DELAY_SECONDS,
    HTTP_TRANSIENT_TRANSPORT_ERRORS,
)
from src.integrations.outages.external_provider_structures import ExternalProvider
from src.integrations.outages.provider_outage_tracker import observe_provider_call
from src.logging.logger import get_application_logger

logger = get_application_logger(__name__)


async def send_with_single_transient_retry(
    send_request: Callable[[], Awaitable[httpx.Response]],
    request_label: str,
    provider: ExternalProvider,
) -> httpx.Response:
    with observe_provider_call(provider):
        return await _send_with_retry(send_request=send_request, request_label=request_label)


async def _send_with_retry(
    send_request: Callable[[], Awaitable[httpx.Response]],
    request_label: str,
) -> httpx.Response:
    try:
        return await _send_and_raise_for_status(send_request=send_request)
    except httpx.HTTPError as first_error:
        retry_delay_seconds: Optional[float] = resolve_transient_retry_delay_seconds(
            first_error
        )
        if retry_delay_seconds is None:
            raise
        logger.warning(
            "[HTTP][RETRY] Transient failure %s on %s, retrying once in %.1f seconds.",
            describe_http_failure(first_error),
            request_label,
            retry_delay_seconds,
        )
    await asyncio.sleep(retry_delay_seconds)
    return await _send_and_raise_for_status(send_request=send_request)


def resolve_transient_retry_delay_seconds(error: httpx.HTTPError) -> Optional[float]:
    if isinstance(error, HTTP_TRANSIENT_TRANSPORT_ERRORS):
        return HTTP_TRANSIENT_RETRY_DELAY_SECONDS
    if not isinstance(error, httpx.HTTPStatusError):
        return None
    status_code: int = error.response.status_code
    if status_code in HTTP_TRANSIENT_GATEWAY_STATUS_CODES:
        return HTTP_TRANSIENT_RETRY_DELAY_SECONDS
    if status_code != HTTP_TOO_MANY_REQUESTS_STATUS_CODE:
        return None
    retry_after_seconds: Optional[int] = parse_retry_after_seconds(
        error.response.headers.get("Retry-After")
    )
    if retry_after_seconds is None:
        return HTTP_TRANSIENT_RETRY_DELAY_SECONDS
    if retry_after_seconds > HTTP_RETRY_AFTER_MAXIMUM_SECONDS:
        return None
    return float(retry_after_seconds)


def parse_retry_after_seconds(raw_retry_after: Optional[str]) -> Optional[int]:
    if raw_retry_after is None:
        return None
    stripped_retry_after: str = raw_retry_after.strip()
    if not (stripped_retry_after.isascii() and stripped_retry_after.isdigit()):
        return None
    retry_after_seconds: int = int(stripped_retry_after)
    if retry_after_seconds < 1:
        return None
    return retry_after_seconds


def describe_http_failure(error: httpx.HTTPError) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


async def _send_and_raise_for_status(
    send_request: Callable[[], Awaitable[httpx.Response]],
) -> httpx.Response:
    response: httpx.Response = await send_request()
    response.raise_for_status()
    return response
