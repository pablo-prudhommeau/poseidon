from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from aave_dca_test_helpers import USDC_ADDRESS
from src.core.aavedca.aave_dca_pipeline_preflight_service import AaveDcaPipelinePreflightService
from src.core.aavedca.aave_dca_structures import (
    AaveDcaBlockingPipelineError,
    AaveDcaOrderStatus,
    AaveDcaPipelinePreflightFailureReason,
    AaveDcaPipelinePreflightResult,
    AaveDcaTransientPipelineError,
)
from src.core.structures.structures import BlockchainNetwork


def _build_aave_executor(aave_supply_balance: float) -> MagicMock:
    aave_executor = MagicMock()
    aave_executor.fetch_native_gas_balance_avax = AsyncMock(return_value=1.0)
    aave_executor.fetch_token_balance = AsyncMock(return_value=aave_supply_balance)
    return aave_executor


def test_run_live_pipeline_preflight_checks_refuses_a_withdrawal_above_the_aave_balance() -> None:
    aave_executor = _build_aave_executor(aave_supply_balance=10.0)
    preflight_service = AaveDcaPipelinePreflightService(aave_executor)

    preflight_result: AaveDcaPipelinePreflightResult = asyncio.run(
        preflight_service.run_live_pipeline_preflight_checks(
            blockchain=BlockchainNetwork.AVALANCHE,
            order_status=AaveDcaOrderStatus.AWAITING_WITHDRAW,
            source_asset_address=USDC_ADDRESS,
            source_asset_decimals=6,
            required_execution_amount_base_units=50_000_000,
            minimum_native_gas_reserve_avax=0.05,
            has_pending_broadcast=False,
        )
    )

    assert preflight_result.failure_reason == AaveDcaPipelinePreflightFailureReason.INSUFFICIENT_AAVE_SUPPLY_BALANCE


def test_run_live_pipeline_preflight_checks_skips_balances_while_a_broadcast_is_pending() -> None:
    aave_executor = _build_aave_executor(aave_supply_balance=10.0)
    preflight_service = AaveDcaPipelinePreflightService(aave_executor)

    preflight_result: AaveDcaPipelinePreflightResult = asyncio.run(
        preflight_service.run_live_pipeline_preflight_checks(
            blockchain=BlockchainNetwork.AVALANCHE,
            order_status=AaveDcaOrderStatus.AWAITING_WITHDRAW,
            source_asset_address=USDC_ADDRESS,
            source_asset_decimals=6,
            required_execution_amount_base_units=50_000_000,
            minimum_native_gas_reserve_avax=0.05,
            has_pending_broadcast=True,
        )
    )

    assert preflight_result.is_successful
    aave_executor.fetch_token_balance.assert_not_called()


def _run_preflight_for_amount(aave_supply_balance: float, required_execution_amount_base_units: int) -> None:
    preflight_service = AaveDcaPipelinePreflightService(_build_aave_executor(aave_supply_balance=aave_supply_balance))
    dca_order = MagicMock(id=1056)
    dca_strategy = MagicMock(source_asset_address=USDC_ADDRESS, source_asset_decimals=6, source_asset_symbol="USDC")
    asyncio.run(
        preflight_service.run_live_pipeline_preflight(
            dca_order=dca_order,
            dca_strategy=dca_strategy,
            blockchain=BlockchainNetwork.AVALANCHE,
            amount_in_base_units=required_execution_amount_base_units,
            order_status=AaveDcaOrderStatus.AWAITING_WITHDRAW,
            has_pending_broadcast=False,
        )
    )


def test_run_live_pipeline_preflight_raises_a_retryable_error_naming_the_aave_shortfall() -> None:
    with pytest.raises(AaveDcaTransientPipelineError) as raised_error:
        _run_preflight_for_amount(aave_supply_balance=7.148172, required_execution_amount_base_units=11_254_684)

    assert raised_error.value.reason == "INSUFFICIENT_AAVE_SUPPLY_BALANCE"
    assert str(raised_error.value) == "Aave USDC balance 7.148172 is below the order amount 11.254684 (missing 4.106512)"


def test_run_live_pipeline_preflight_blocks_a_non_positive_amount_with_its_detail() -> None:
    with pytest.raises(AaveDcaBlockingPipelineError) as raised_error:
        _run_preflight_for_amount(aave_supply_balance=7.148172, required_execution_amount_base_units=0)

    assert raised_error.value.reason == "INVALID_EXECUTION_AMOUNT"
    assert str(raised_error.value) == "Order amount 0 base units is not positive"
