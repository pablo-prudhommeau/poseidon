from __future__ import annotations

import logging
from typing import Final, Optional

import aiohttp
import httpx
import requests

from src.integrations.blockchain.blockchain_exceptions import BlockchainRpcUnavailableError

_PROVIDER_FAILURE_ATTRIBUTE: Final[str] = "_poseidon_provider_failure"
_PROVIDER_FAILURE_STATUS_CODES: Final[frozenset[int]] = frozenset({408, 409, 425, 429})
_JSON_RPC_ERROR_REASON: Final[str] = "JSON_RPC_ERROR"
_PROVIDER_TRANSPORT_ERRORS: Final[tuple[type[BaseException], ...]] = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
    httpx.ProxyError,
    requests.ConnectionError,
    requests.Timeout,
    aiohttp.ClientConnectionError,
    aiohttp.ClientPayloadError,
    ConnectionError,
    TimeoutError,
)


def is_provider_failure(error: BaseException) -> bool:
    if isinstance(error, httpx.HTTPStatusError):
        return _is_provider_failure_status(error.response.status_code)
    if isinstance(error, requests.HTTPError):
        return error.response is not None and _is_provider_failure_status(error.response.status_code)
    if isinstance(error, aiohttp.ClientResponseError):
        return _is_provider_failure_status(error.status)
    if isinstance(error, BlockchainRpcUnavailableError):
        return str(getattr(error.failure_reason, "value", error.failure_reason)) != _JSON_RPC_ERROR_REASON
    return isinstance(error, _PROVIDER_TRANSPORT_ERRORS)


def mark_provider_failure(error: BaseException) -> None:
    setattr(error, _PROVIDER_FAILURE_ATTRIBUTE, True)


def is_marked_provider_failure(error: Optional[BaseException]) -> bool:
    visited_error_identifiers: set[int] = set()
    current_error = error
    while current_error is not None and id(current_error) not in visited_error_identifiers:
        if getattr(current_error, _PROVIDER_FAILURE_ATTRIBUTE, False):
            return True
        visited_error_identifiers.add(id(current_error))
        current_error = current_error.__cause__
    return False


def is_provider_failure_log_record(log_record: logging.LogRecord) -> bool:
    if log_record.exc_info and is_marked_provider_failure(log_record.exc_info[1]):
        return True
    if not isinstance(log_record.args, tuple):
        return False
    return any(
        isinstance(argument, BaseException) and is_marked_provider_failure(argument)
        for argument in log_record.args
    )


def _is_provider_failure_status(status_code: int) -> bool:
    return status_code >= 500 or status_code in _PROVIDER_FAILURE_STATUS_CODES
