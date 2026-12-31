"""Behaviour of secret masking in the logs, the Telegram messages and the startup errors of Poseidon.

Part of the Poseidon backend tests. Uses fake secrets only; replaces the Telegram
HTTP call and writes the log file in a temporary directory.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

import src.logging.incident_forwarding_service as incident_forwarding_service
from src.configuration.config import settings
from src.core.aavedca.aave_dca_configuration_service import (
    _validate_evm_wallet_derivation as validate_dca_wallet_derivation,
)
from src.core.aavedca.aave_dca_structures import AaveDcaConfigurationError
from src.core.aavesentinel.aave_sentinel_configuration_service import (
    _validate_evm_wallet_derivation as validate_sentinel_wallet_derivation,
)
from src.core.aavesentinel.aave_sentinel_structures import (
    AaveSentinelConfigurationError,
)
from src.core.structures.structures import BlockchainNetwork
from src.core.trading.trading_configuration_service import (
    _validate_evm_wallet_derivation as validate_trading_wallet_derivation,
)
from src.core.trading.trading_structures import TradingConfigurationError
from src.integrations.telegram.telegram_client import (
    edit_message_text,
    send_html_message,
)
from src.logging.application_exception_hooks import _sys_unhandled_exception_hook
from src.logging.incident_logging_handler import IncidentLoggingHandler
from src.logging.logger import PoseidonColorFormatter
from src.logging.secret_masking import SECRET_MARK, mask_secrets

FAKE_ROUTESCAN_KEY = "rs_fake0123456789abcdef"
FAKE_RPC_KEY = "fakeRpcKey0123456789abcdef"
FAKE_BOT_TOKEN = "123456789:FakeBotToken0123456789"
FAKE_INVALID_MNEMONIC = (
    "fakeword alpha beta gamma delta eps zeta eta theta iota kappa lambda"
)
TRANSACTION_HASH = "0x" + "ab12" * 16


@pytest.fixture(autouse=True)
def fake_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ROUTESCAN_API_KEY", FAKE_ROUTESCAN_KEY)
    monkeypatch.setattr(
        settings,
        "RPC_PREMIUM_URL_AVALANCHE",
        f"https://avax.example.net/v2/{FAKE_RPC_KEY}",
    )
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", FAKE_BOT_TOKEN)
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "chat")
    monkeypatch.setattr(settings, "LOGGING_INCIDENT_FORWARDING_ENABLED", True)
    monkeypatch.setattr(
        incident_forwarding_service, "_last_incident_sent_at_by_fingerprint", {}
    )
    monkeypatch.setattr(
        incident_forwarding_service, "_incident_window_started_at_monotonic", None
    )
    monkeypatch.setattr(incident_forwarding_service, "_incidents_sent_in_window", 0)
    monkeypatch.setattr(incident_forwarding_service, "_suppressed_incident_count", 0)


@pytest.fixture
def telegram_post() -> Iterator[MagicMock]:
    with patch("src.integrations.telegram.telegram_client.requests.post") as post_mock:
        post_mock.return_value.ok = True
        post_mock.return_value.json.return_value = {
            "ok": True,
            "result": {"message_id": 1},
        }
        yield post_mock


def _raise_routescan_failure() -> None:
    request = httpx.Request(
        "GET",
        "https://api.routescan.io/api",
        params={"action": "txlist", "apikey": FAKE_ROUTESCAN_KEY, "page": 1},
    )
    httpx.Response(status_code=403, request=request).raise_for_status()


def test_failed_request_masks_the_key_in_the_alert_and_in_the_log_file(
    tmp_path: Path,
    telegram_post: MagicMock,
) -> None:
    log_file_path = tmp_path / "poseidon.log"
    file_handler = logging.FileHandler(log_file_path, encoding="utf-8")
    file_handler.setFormatter(PoseidonColorFormatter(enable_color=False))
    test_logger = logging.Logger("poseidon.test_secret_masking")
    test_logger.addHandler(file_handler)
    test_logger.addHandler(IncidentLoggingHandler())

    try:
        _raise_routescan_failure()
    except httpx.HTTPStatusError as failure:
        test_logger.exception("Monitoring loop failed: %s", failure)
    file_handler.close()

    telegram_post.assert_called_once()
    alert_text = telegram_post.call_args.kwargs["json"]["text"]
    log_text = log_file_path.read_text(encoding="utf-8")
    for output_text in (alert_text, log_text):
        assert "Traceback" in output_text
        assert FAKE_ROUTESCAN_KEY not in output_text
        assert f"apikey={SECRET_MARK}" in output_text
        assert "action=txlist" in output_text


def test_key_across_the_truncation_limit_leaves_no_fragment_in_the_alert(
    monkeypatch: pytest.MonkeyPatch,
    telegram_post: MagicMock,
) -> None:
    monkeypatch.setattr(settings, "LOGGING_INCIDENT_MAX_BODY_CHARACTERS", 60)

    incident_forwarding_service.forward_incident_to_telegram(
        title="Truncated",
        body=f"{'x' * 40}{FAKE_RPC_KEY}{'y' * 40}",
    )

    assert FAKE_RPC_KEY[:6] not in telegram_post.call_args.kwargs["json"]["text"]


def test_direct_telegram_messages_are_masked(telegram_post: MagicMock) -> None:
    send_html_message(f"Failure on {FAKE_RPC_KEY}")
    edit_message_text(message_id=1, text=f"Failure on {FAKE_RPC_KEY}")

    sent_texts = [call.kwargs["json"]["text"] for call in telegram_post.call_args_list]
    assert sent_texts == [f"Failure on {SECRET_MARK}"] * 2


def test_unhandled_exception_is_masked_on_stderr(
    capsys: pytest.CaptureFixture[str],
    telegram_post: MagicMock,
) -> None:
    try:
        _raise_routescan_failure()
    except httpx.HTTPStatusError:
        exception_type, exception_value, exception_traceback = sys.exc_info()
        assert exception_type is not None and exception_value is not None
        _sys_unhandled_exception_hook(
            exception_type, exception_value, exception_traceback
        )

    stderr_text = capsys.readouterr().err
    assert "HTTPStatusError" in stderr_text
    assert FAKE_ROUTESCAN_KEY not in stderr_text


@pytest.mark.parametrize(
    ("text", "expected_text"),
    [
        (
            f"rpc_url=https://avax.example.net/v2/{FAKE_RPC_KEY}",
            f"rpc_url=https://avax.example.net/v2/{SECRET_MARK}",
        ),
        (
            f"with url: /v2/{FAKE_RPC_KEY} (refused)",
            f"with url: /v2/{SECRET_MARK} (refused)",
        ),
        (
            f"with url: /bot{FAKE_BOT_TOKEN}/sendMessage",
            f"with url: /bot{SECRET_MARK}/sendMessage",
        ),
        (
            "https://rpc.example/?api-key=unknown-key&page=2",
            f"https://rpc.example/?api-key={SECRET_MARK}&page=2",
        ),
        (f"apikey={SECRET_MARK}", f"apikey={SECRET_MARK}"),
        (f"?apikey={SECRET_MARK}&page=2", f"?apikey={SECRET_MARK}&page=2"),
        (f"token=0x1111 transaction_signature={TRANSACTION_HASH}",) * 2,
    ],
)
def test_mask_replaces_secrets_and_keeps_the_rest(
    text: str, expected_text: str
) -> None:
    assert mask_secrets(text) == expected_text


def _validate_trading_wallet(
    wallet_mnemonic: str, wallet_derivation_index: int
) -> None:
    validate_trading_wallet_derivation(
        wallet_mnemonic=wallet_mnemonic,
        wallet_derivation_index=wallet_derivation_index,
        blockchain_network=BlockchainNetwork.BSC,
    )


@pytest.mark.parametrize(
    "validate_wallet",
    [
        validate_dca_wallet_derivation,
        validate_sentinel_wallet_derivation,
        _validate_trading_wallet,
    ],
)
def test_invalid_mnemonic_is_absent_from_the_startup_error(
    validate_wallet: Callable[[str, int], None],
) -> None:
    configuration_errors = (
        AaveDcaConfigurationError,
        AaveSentinelConfigurationError,
        TradingConfigurationError,
    )
    with pytest.raises(
        configuration_errors, match="is invalid for EVM wallet derivation"
    ) as raised:
        validate_wallet(FAKE_INVALID_MNEMONIC, 0)

    assert "fakeword" not in str(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
