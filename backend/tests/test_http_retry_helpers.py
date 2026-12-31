from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.integrations.dexscreener.dexscreener_client import _http_get_json
from src.integrations.http.http_retry_helpers import (
    parse_retry_after_seconds,
    send_with_single_transient_retry,
)
from src.integrations.routescan.routescan_client import RoutescanClient
from src.integrations.outages.external_provider_structures import ExternalProvider

REQUEST_URL: str = "https://api.example.test/resource"
SECRET_API_KEY: str = "secret-api-key-value"
FAKE_WALLET_ADDRESS: str = "0x1111111111111111111111111111111111111111"
SLEEP_TARGET: str = "src.integrations.http.http_retry_helpers.asyncio.sleep"


def _build_response(
    status_code: int, retry_after: Optional[str] = None
) -> httpx.Response:
    headers: dict[str, str] = (
        {} if retry_after is None else {"Retry-After": retry_after}
    )
    return httpx.Response(
        status_code=status_code,
        headers=headers,
        json={"result": []},
        request=httpx.Request("GET", f"{REQUEST_URL}?apikey={SECRET_API_KEY}"),
    )


def _read_timeout() -> httpx.ReadTimeout:
    return httpx.ReadTimeout("timed out", request=httpx.Request("GET", REQUEST_URL))


def _run_with_sleep_mock(
    outcomes: list[httpx.Response | Exception],
) -> tuple[Optional[httpx.Response], Optional[Exception], AsyncMock, AsyncMock]:
    sender_mock: AsyncMock = AsyncMock(side_effect=outcomes)
    send_request: Callable[[], Awaitable[httpx.Response]] = sender_mock
    sleep_mock: AsyncMock = AsyncMock()
    returned_response: Optional[httpx.Response] = None
    raised_error: Optional[Exception] = None
    with patch(SLEEP_TARGET, sleep_mock):
        try:
            returned_response = asyncio.run(
                send_with_single_transient_retry(
                    send_request=send_request,
                    request_label="Example resource",
                    provider=ExternalProvider.ROUTESCAN,
                ),
            )
        except httpx.HTTPError as error:
            raised_error = error
    return returned_response, raised_error, sender_mock, sleep_mock


@pytest.mark.parametrize(
    "first_failure",
    [
        _read_timeout(),
        httpx.ConnectTimeout("connect timed out"),
        httpx.ConnectError("connection refused"),
        httpx.RemoteProtocolError("server disconnected"),
        httpx.ReadError("connection reset"),
        _build_response(status_code=502),
        _build_response(status_code=503),
        _build_response(status_code=504),
    ],
)
def test_transient_failure_is_retried_once_after_one_second_without_error_log(
    first_failure: httpx.Response | Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)

    returned_response, raised_error, sender_mock, sleep_mock = _run_with_sleep_mock(
        [first_failure, _build_response(status_code=200)],
    )

    assert raised_error is None
    assert returned_response is not None and returned_response.status_code == 200
    assert sender_mock.await_count == 2
    sleep_mock.assert_awaited_once_with(1.0)
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


def test_second_transient_failure_propagates_without_third_attempt() -> None:
    returned_response, raised_error, sender_mock, sleep_mock = _run_with_sleep_mock(
        [
            _build_response(status_code=503),
            _build_response(status_code=503),
            _build_response(status_code=200),
        ],
    )

    assert returned_response is None
    assert isinstance(raised_error, httpx.HTTPStatusError)
    assert raised_error.response.status_code == 503
    assert sender_mock.await_count == 2
    sleep_mock.assert_awaited_once_with(1.0)


def test_second_read_timeout_propagates_as_read_timeout() -> None:
    _, raised_error, sender_mock, _ = _run_with_sleep_mock(
        [_read_timeout(), _read_timeout()]
    )

    assert isinstance(raised_error, httpx.ReadTimeout)
    assert sender_mock.await_count == 2


def test_rate_limit_waits_the_retry_after_seconds_written_by_the_provider() -> None:
    returned_response, _, sender_mock, sleep_mock = _run_with_sleep_mock(
        [
            _build_response(status_code=429, retry_after="7"),
            _build_response(status_code=200),
        ],
    )

    assert returned_response is not None and returned_response.status_code == 200
    assert sender_mock.await_count == 2
    sleep_mock.assert_awaited_once_with(7.0)


@pytest.mark.parametrize(
    "retry_after", [None, "soon", "0", "Wed, 21 Oct 2026 07:28:00 GMT"]
)
def test_rate_limit_without_a_readable_retry_after_waits_one_second(
    retry_after: Optional[str],
) -> None:
    returned_response, _, sender_mock, sleep_mock = _run_with_sleep_mock(
        [
            _build_response(status_code=429, retry_after=retry_after),
            _build_response(status_code=200),
        ],
    )

    assert returned_response is not None and returned_response.status_code == 200
    sleep_mock.assert_awaited_once_with(1.0)
    assert sender_mock.await_count == 2


def test_rate_limit_waits_sixty_seconds_at_most() -> None:
    _, _, sender_mock, sleep_mock = _run_with_sleep_mock(
        [
            _build_response(status_code=429, retry_after="60"),
            _build_response(status_code=200),
        ],
    )

    sleep_mock.assert_awaited_once_with(60.0)
    assert sender_mock.await_count == 2


def test_rate_limit_beyond_sixty_seconds_propagates_without_waiting() -> None:
    _, raised_error, sender_mock, sleep_mock = _run_with_sleep_mock(
        [
            _build_response(status_code=429, retry_after="61"),
            _build_response(status_code=200),
        ],
    )

    assert isinstance(raised_error, httpx.HTTPStatusError)
    assert raised_error.response.status_code == 429
    assert sender_mock.await_count == 1
    sleep_mock.assert_not_awaited()


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 413, 414, 500])
def test_non_transient_status_propagates_on_first_failure(status_code: int) -> None:
    _, raised_error, sender_mock, sleep_mock = _run_with_sleep_mock(
        [_build_response(status_code=status_code), _build_response(status_code=200)],
    )

    assert isinstance(raised_error, httpx.HTTPStatusError)
    assert raised_error.response.status_code == status_code
    assert sender_mock.await_count == 1
    sleep_mock.assert_not_awaited()


def test_retry_warning_names_the_failure_without_the_request_url(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)

    _run_with_sleep_mock(
        [_build_response(status_code=502), _build_response(status_code=200)]
    )

    warning_message: str = caplog.records[0].getMessage()
    assert "HTTP 502" in warning_message
    assert "Example resource" in warning_message
    assert SECRET_API_KEY not in warning_message
    assert REQUEST_URL not in warning_message
    assert caplog.records[0].exc_info is None


@pytest.mark.parametrize(
    ("raw_retry_after", "expected_seconds"),
    [
        (None, None),
        ("", None),
        (" 5 ", 5),
        ("0", None),
        ("-3", None),
        ("1.5", None),
        ("²", None),
        ("120", 120),
    ],
)
def test_parse_retry_after_seconds_reads_only_positive_whole_seconds(
    raw_retry_after: Optional[str],
    expected_seconds: Optional[int],
) -> None:
    assert parse_retry_after_seconds(raw_retry_after) == expected_seconds


def test_routescan_request_is_retried_once_after_a_read_timeout() -> None:
    routescan_client = RoutescanClient(wallet_address=FAKE_WALLET_ADDRESS)
    http_client = AsyncMock()
    http_client.get = AsyncMock(
        side_effect=[_read_timeout(), _build_response(status_code=200)]
    )
    http_client.__aenter__.return_value = http_client
    http_client.__aexit__.return_value = None
    sleep_mock: AsyncMock = AsyncMock()

    with (
        patch(
            "src.integrations.routescan.routescan_client.httpx.AsyncClient",
            return_value=http_client,
        ),
        patch(SLEEP_TARGET, sleep_mock),
    ):
        response_payload = asyncio.run(
            routescan_client._request_json(request_parameters={"action": "txlist"})
        )

    assert response_payload == {"result": []}
    assert http_client.get.await_count == 2
    sleep_mock.assert_awaited_once_with(1.0)


def test_routescan_pagination_is_retried_once_after_a_gateway_failure() -> None:
    routescan_client = RoutescanClient(wallet_address=FAKE_WALLET_ADDRESS)
    http_client = AsyncMock()
    http_client.get = AsyncMock(
        side_effect=[_build_response(status_code=504), _build_response(status_code=200)]
    )
    http_client.__aenter__.return_value = http_client
    http_client.__aexit__.return_value = None
    sleep_mock: AsyncMock = AsyncMock()

    with (
        patch(
            "src.integrations.routescan.routescan_client.httpx.AsyncClient",
            return_value=http_client,
        ),
        patch(SLEEP_TARGET, sleep_mock),
    ):
        records = asyncio.run(routescan_client.fetch_all_token_transactions())

    assert records == []
    assert http_client.get.await_count == 2
    sleep_mock.assert_awaited_once_with(1.0)


def test_dexscreener_request_is_retried_once_after_a_read_timeout() -> None:
    http_client: MagicMock = MagicMock()
    http_client.get = AsyncMock(
        side_effect=[_read_timeout(), _build_response(status_code=200)]
    )
    sleep_mock: AsyncMock = AsyncMock()

    with patch(SLEEP_TARGET, sleep_mock):
        payload = asyncio.run(
            _http_get_json(
                http_client, "https://api.dexscreener.com/latest/dex/tokens/0xabc"
            )
        )

    assert payload == {"result": []}
    assert http_client.get.await_count == 2
    sleep_mock.assert_awaited_once_with(1.0)


def test_dexscreener_batch_rejection_still_propagates_at_once_for_the_split() -> None:
    http_client: MagicMock = MagicMock()
    http_client.get = AsyncMock(
        side_effect=[_build_response(status_code=414), _build_response(status_code=200)]
    )
    sleep_mock: AsyncMock = AsyncMock()

    with patch(SLEEP_TARGET, sleep_mock), pytest.raises(httpx.HTTPStatusError):
        asyncio.run(
            _http_get_json(
                http_client, "https://api.dexscreener.com/latest/dex/tokens/0xabc,0xdef"
            )
        )

    assert http_client.get.await_count == 1
    sleep_mock.assert_not_awaited()
