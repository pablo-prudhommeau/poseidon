from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from aave_dca_test_helpers import build_aave_dca_order, build_aave_dca_strategy
import pytest

from src.core.aavedca.aave_dca_funding_guard_service import compute_aave_dca_funding_requirement
from src.core.aavedca.aave_dca_order_scheduling_service import AaveDcaOrderSchedulingService
from src.core.aavedca.aave_dca_structures import AaveDcaOrderStatus, AaveDcaStrategyStatus


def _build_scheduling_service(aave_executor: MagicMock, dca_order_dao: MagicMock) -> AaveDcaOrderSchedulingService:
    return AaveDcaOrderSchedulingService(
        database_session=MagicMock(),
        dca_order_dao=dca_order_dao,
        dca_strategy_dao=MagicMock(),
        aave_executor=aave_executor,
        pipeline_service=MagicMock(),
    )


def _build_aave_executor() -> MagicMock:
    aave_executor = MagicMock()
    aave_executor.fetch_supply_apy = AsyncMock(return_value=0.03)
    aave_executor.verify_active_debt = AsyncMock(return_value=True)
    return aave_executor


def _run_scheduled_order(scheduling_service: AaveDcaOrderSchedulingService, is_paper_mode: bool, gas_alert: AsyncMock) -> None:
    dca_strategy = build_aave_dca_strategy(AaveDcaStrategyStatus.ACTIVE, "avalanche")
    dca_strategy.id = 5
    dca_order = build_aave_dca_order(5, AaveDcaOrderStatus.PENDING, None)
    with (
        patch("src.core.aavedca.aave_dca_order_scheduling_service.settings") as mock_settings,
        patch("src.core.aavedca.aave_dca_order_scheduling_service.alert_aave_dca_native_gas_shortfall", new=gas_alert),
        patch("src.core.aavedca.aave_dca_order_scheduling_service.send_alert"),
    ):
        mock_settings.AAVE_DCA_PAPER_MODE = is_paper_mode
        asyncio.run(scheduling_service.process_scheduled_dca_order(dca_order, dca_strategy))


def test_process_scheduled_dca_order_checks_the_gas_of_the_remaining_orders() -> None:
    aave_executor = _build_aave_executor()
    dca_order_dao = MagicMock()
    dca_order_dao.count_remaining_by_strategy.return_value = 12
    gas_alert = AsyncMock()

    _run_scheduled_order(_build_scheduling_service(aave_executor, dca_order_dao), is_paper_mode=False, gas_alert=gas_alert)

    dca_order_dao.count_remaining_by_strategy.assert_called_once_with(5)
    assert gas_alert.await_args.kwargs["remaining_order_count"] == 12


def test_process_scheduled_dca_order_never_checks_the_gas_in_paper_mode() -> None:
    gas_alert = AsyncMock()

    _run_scheduled_order(_build_scheduling_service(_build_aave_executor(), MagicMock()), is_paper_mode=True, gas_alert=gas_alert)

    gas_alert.assert_not_called()


def test_process_scheduled_dca_order_continues_when_the_gas_check_fails() -> None:
    aave_executor = _build_aave_executor()
    gas_alert = AsyncMock(side_effect=RuntimeError("rpc unavailable"))

    _run_scheduled_order(_build_scheduling_service(aave_executor, MagicMock()), is_paper_mode=False, gas_alert=gas_alert)

    aave_executor.verify_active_debt.assert_awaited_once()


def _run_underfunding_check(aave_supply_balance: float) -> tuple[MagicMock, MagicMock]:
    aave_executor = _build_aave_executor()
    aave_executor.verify_active_debt = AsyncMock(return_value=False)
    aave_executor.fetch_token_balance = AsyncMock(return_value=aave_supply_balance)
    pipeline_service = MagicMock()
    pipeline_service.execute_onchain_defi_routing_pipeline = AsyncMock()
    scheduling_service = AaveDcaOrderSchedulingService(
        database_session=MagicMock(),
        dca_order_dao=MagicMock(),
        dca_strategy_dao=MagicMock(),
        aave_executor=aave_executor,
        pipeline_service=pipeline_service,
    )
    dca_strategy = build_aave_dca_strategy(AaveDcaStrategyStatus.ACTIVE, "avalanche")
    dca_strategy.id = 7
    dca_strategy.total_allocated_budget = 100.0
    dca_strategy.total_deployed_amount = 88.745316
    dca_order = build_aave_dca_order(7, AaveDcaOrderStatus.PENDING, None)
    with (
        patch("src.core.aavedca.aave_dca_order_scheduling_service.settings") as mock_settings,
        patch("src.core.aavedca.aave_dca_order_scheduling_service.alert_aave_dca_native_gas_shortfall", new=AsyncMock()),
        patch(
            "src.core.aavedca.aave_dca_order_scheduling_service.fetch_exponential_moving_average_and_price",
            new=AsyncMock(side_effect=RuntimeError("allocation reached")),
        ),
    ):
        mock_settings.AAVE_DCA_PAPER_MODE = False
        try:
            asyncio.run(scheduling_service.process_scheduled_dca_order(dca_order, dca_strategy))
        except RuntimeError as allocation_reached:
            assert str(allocation_reached) == "allocation reached"
    return pipeline_service, aave_executor


def test_process_scheduled_dca_order_suspends_an_order_whose_remaining_budget_is_not_on_aave() -> None:
    pipeline_service, _ = _run_underfunding_check(aave_supply_balance=7.148172)

    suspend_order = pipeline_service.recovery_service.suspend_order
    suspend_order.assert_called_once()
    assert suspend_order.call_args.args[2] == "STRATEGY_UNDERFUNDED"
    assert suspend_order.call_args.args[3] == (
        "Aave USDC balance 7.148172 does not cover the strategy budget 11.254684 (missing 4.106512)"
    )
    pipeline_service.execute_onchain_defi_routing_pipeline.assert_not_called()


def test_process_scheduled_dca_order_evaluates_an_order_whose_remaining_budget_is_on_aave() -> None:
    pipeline_service, aave_executor = _run_underfunding_check(aave_supply_balance=11.254684)

    pipeline_service.recovery_service.suspend_order.assert_not_called()
    aave_executor.fetch_token_balance.assert_awaited_once()


@pytest.mark.parametrize(
    ("aave_supply_balance", "is_sufficient"),
    [(100.0, True), (99.9999996, True), (99.999999, False), (95.799088, False)],
)
def test_compute_aave_dca_funding_requirement_tolerates_less_than_half_a_base_unit(
    aave_supply_balance: float,
    is_sufficient: bool,
) -> None:
    funding_requirement = compute_aave_dca_funding_requirement(
        source_asset_symbol="USDC",
        source_asset_decimals=6,
        required_amount=100.0,
        aave_supply_balance=aave_supply_balance,
    )

    assert funding_requirement.is_sufficient == is_sufficient
