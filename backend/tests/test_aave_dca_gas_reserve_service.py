from __future__ import annotations

import asyncio
from typing import Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aave_dca_test_helpers import build_aave_dca_strategy

from src.core.aavedca.aave_dca_gas_reserve_service import (
    alert_aave_dca_native_gas_shortfall,
    ensure_aave_dca_native_gas_for_new_strategy,
)
from src.core.aavedca.aave_dca_structures import AaveDcaInsufficientNativeGasError, AaveDcaStrategyStatus
from src.core.structures.structures import BlockchainNetwork
from src.persistence.models import AaveDcaStrategy


def _build_aave_executor(wallet_balance_avax: float) -> MagicMock:
    aave_executor = MagicMock()
    aave_executor.fetch_max_fee_per_gas_wei = AsyncMock(return_value=15_000_000_000)
    aave_executor.fetch_native_gas_balance_avax = AsyncMock(return_value=wallet_balance_avax)
    return aave_executor


def test_ensure_aave_dca_native_gas_for_new_strategy_refuses_a_wallet_short_of_gas() -> None:
    with pytest.raises(AaveDcaInsufficientNativeGasError) as raised_error:
        asyncio.run(ensure_aave_dca_native_gas_for_new_strategy(_build_aave_executor(0.5), BlockchainNetwork.AVALANCHE, 20))

    assert raised_error.value.native_gas_requirement.missing_balance_avax == pytest.approx(0.132)


def test_ensure_aave_dca_native_gas_for_new_strategy_accepts_a_wallet_covering_the_gas() -> None:
    asyncio.run(ensure_aave_dca_native_gas_for_new_strategy(_build_aave_executor(1.0), BlockchainNetwork.AVALANCHE, 20))


def _run_gas_check(
        dca_strategy: AaveDcaStrategy,
        wallet_balance_avax: float,
        remaining_order_count: int,
        max_fee_per_gas_gwei: float,
        sent_message_identifier: Optional[int] = 1,
) -> Optional[str]:
    aave_executor: MagicMock = _build_aave_executor(wallet_balance_avax)
    aave_executor.fetch_max_fee_per_gas_wei = AsyncMock(return_value=int(max_fee_per_gas_gwei * 10 ** 9))
    with patch(
            "src.core.aavedca.aave_dca_notification_service.send_alert",
            return_value=sent_message_identifier,
    ) as mock_send_alert:
        asyncio.run(alert_aave_dca_native_gas_shortfall(aave_executor, dca_strategy, remaining_order_count))
    if mock_send_alert.call_count == 0:
        return None
    return f"{mock_send_alert.call_args.kwargs['title']}\n{mock_send_alert.call_args.kwargs['body']}"


@pytest.fixture
def dca_strategy() -> AaveDcaStrategy:
    return build_aave_dca_strategy(AaveDcaStrategyStatus.ACTIVE, "avalanche")


def test_alert_uses_the_intermediate_need_and_shows_the_worst_case(dca_strategy: AaveDcaStrategy) -> None:
    alert_text: Optional[str] = _run_gas_check(dca_strategy, 1.4248, 41, 40.78)

    assert alert_text is not None
    assert "AVAX à prévoir pour la suite de la stratégie" in alert_text
    assert "Ordres couverts, marge comprise: 24 sur 41" in alert_text
    assert "À ajouter: 0.9660 AVAX (1.8688 pour couvrir le pire des cas)" in alert_text


def test_alert_is_not_repeated_for_the_december_situation(dca_strategy: AaveDcaStrategy) -> None:
    assert _run_gas_check(dca_strategy, 1.4248, 41, 40.78) is not None
    assert _run_gas_check(dca_strategy, 1.4248, 40, 40.0) is None


def test_alert_stays_silent_between_the_intermediate_need_and_the_worst_case(dca_strategy: AaveDcaStrategy) -> None:
    assert _run_gas_check(dca_strategy, 2.5, 41, 40.0) is None


def test_alert_is_repeated_when_the_gas_price_rises_again(dca_strategy: AaveDcaStrategy) -> None:
    assert _run_gas_check(dca_strategy, 1.4248, 41, 40.0) is not None
    assert _run_gas_check(dca_strategy, 1.4248, 41, 41.0) is None
    assert _run_gas_check(dca_strategy, 1.4248, 41, 60.0) is not None


def test_alert_is_repeated_for_each_order_lost_when_gas_is_almost_gone(dca_strategy: AaveDcaStrategy) -> None:
    order_cost_avax: float = 1_400_000 * 40e-9
    assert _run_gas_check(dca_strategy, 0.05 + 5.5 * order_cost_avax, 20, 40.0) is not None
    critical_alert_text: Optional[str] = _run_gas_check(dca_strategy, 0.05 + 4.5 * order_cost_avax, 19, 40.0)
    assert critical_alert_text is not None
    assert "AVAX bientôt épuisé" in critical_alert_text
    assert _run_gas_check(dca_strategy, 0.05 + 4.5 * order_cost_avax, 18, 40.0) is None
    assert _run_gas_check(dca_strategy, 0.05 + 3.5 * order_cost_avax, 17, 40.0) is not None


def test_alert_returns_after_a_partial_top_up_is_consumed(dca_strategy: AaveDcaStrategy) -> None:
    order_cost_avax: float = 1_400_000 * 40e-9
    assert _run_gas_check(dca_strategy, 0.05 + 2.5 * order_cost_avax, 20, 40.0) is not None
    assert _run_gas_check(dca_strategy, 0.05 + 8.5 * order_cost_avax, 20, 40.0) is None
    assert _run_gas_check(dca_strategy, 0.05 + 4.5 * order_cost_avax, 14, 40.0) is not None


def test_alert_state_is_cleared_once_the_wallet_is_topped_up(dca_strategy: AaveDcaStrategy) -> None:
    assert _run_gas_check(dca_strategy, 1.4248, 41, 40.0) is not None
    assert _run_gas_check(dca_strategy, 3.4248, 40, 40.0) is None
    assert dca_strategy.native_gas_alerted_missing_avax is None
    assert dca_strategy.native_gas_alerted_covered_order_count is None
    assert _run_gas_check(dca_strategy, 3.4248, 40, 80.0) is not None


def test_alert_is_sent_again_when_telegram_did_not_accept_it(dca_strategy: AaveDcaStrategy) -> None:
    assert _run_gas_check(dca_strategy, 1.4248, 41, 40.0, sent_message_identifier=None) is not None
    assert dca_strategy.native_gas_alerted_missing_avax is None
    assert _run_gas_check(dca_strategy, 1.4248, 41, 40.0) is not None


def test_creation_guard_keeps_the_worst_case_estimate() -> None:
    aave_executor: MagicMock = _build_aave_executor(2.5)
    aave_executor.fetch_max_fee_per_gas_wei = AsyncMock(return_value=40_000_000_000)
    with pytest.raises(AaveDcaInsufficientNativeGasError):
        asyncio.run(ensure_aave_dca_native_gas_for_new_strategy(aave_executor, BlockchainNetwork.AVALANCHE, 41))
