from __future__ import annotations

from src.configuration.config import settings
from src.core.aavedca.aave_dca_constants import AAVE_DCA_ORDER_ALERT_GAS_UNITS, AAVE_DCA_ORDER_ESTIMATED_GAS_UNITS
from src.core.aavedca.aave_dca_notification_service import dispatch_aave_dca_native_gas_shortfall_alert
from src.core.aavedca.aave_dca_structures import AaveDcaInsufficientNativeGasError, AaveDcaNativeGasRequirement
from src.core.aavedca.aave_dca_utils import (
    compute_aave_dca_native_gas_requirement,
    is_aave_dca_native_gas_comfortably_sufficient,
    is_aave_dca_native_gas_shortfall_eased_since_alert,
    is_aave_dca_native_gas_shortfall_worse_than_alerted,
)
from src.core.structures.structures import BlockchainNetwork
from src.integrations.aave.aave_executor import AaveExecutor
from src.logging.logger import get_application_logger
from src.persistence.models import AaveDcaStrategy

logger = get_application_logger(__name__)

async def assess_aave_dca_native_gas_requirement(
        aave_executor: AaveExecutor,
        blockchain_network: BlockchainNetwork,
        order_count: int,
        gas_units_per_order: int,
) -> AaveDcaNativeGasRequirement:
    max_fee_per_gas_wei: int = await aave_executor.fetch_max_fee_per_gas_wei(blockchain_network)
    wallet_balance_avax: float = await aave_executor.fetch_native_gas_balance_avax(blockchain_network)
    native_gas_requirement: AaveDcaNativeGasRequirement = compute_aave_dca_native_gas_requirement(
        order_count=order_count,
        max_fee_per_gas_wei=max_fee_per_gas_wei,
        wallet_balance_avax=wallet_balance_avax,
        minimum_reserve_avax=settings.AAVE_DCA_MINIMUM_NATIVE_GAS_RESERVE_AVAX,
        gas_units_per_order=gas_units_per_order,
    )
    logger.debug(
        "[AAVEDCA][GASRESERVE][ASSESS] Native gas requirement — blockchain_network=%s order_count=%d max_fee_per_gas_wei=%d "
        "wallet_balance_avax=%.6f required_balance_avax=%.6f is_sufficient=%s",
        blockchain_network.value,
        order_count,
        max_fee_per_gas_wei,
        native_gas_requirement.wallet_balance_avax,
        native_gas_requirement.required_balance_avax,
        native_gas_requirement.is_sufficient,
    )
    return native_gas_requirement


async def ensure_aave_dca_native_gas_for_new_strategy(
        aave_executor: AaveExecutor,
        blockchain_network: BlockchainNetwork,
        order_count: int,
) -> None:
    native_gas_requirement: AaveDcaNativeGasRequirement = await assess_aave_dca_native_gas_requirement(
        aave_executor=aave_executor,
        blockchain_network=blockchain_network,
        order_count=order_count,
        gas_units_per_order=AAVE_DCA_ORDER_ESTIMATED_GAS_UNITS,
    )
    if not native_gas_requirement.is_sufficient:
        logger.info(
            "[AAVEDCA][GASRESERVE][GUARD] Strategy creation refused — wallet_balance_avax=%.6f required_balance_avax=%.6f "
            "missing_balance_avax=%.6f order_count=%d",
            native_gas_requirement.wallet_balance_avax,
            native_gas_requirement.required_balance_avax,
            native_gas_requirement.missing_balance_avax,
            order_count,
        )
        raise AaveDcaInsufficientNativeGasError(native_gas_requirement)

    logger.info(
        "[AAVEDCA][GASRESERVE][GUARD] Native gas sufficient for the new strategy — wallet_balance_avax=%.6f required_balance_avax=%.6f",
        native_gas_requirement.wallet_balance_avax,
        native_gas_requirement.required_balance_avax,
    )


async def alert_aave_dca_native_gas_shortfall(
        aave_executor: AaveExecutor,
        dca_strategy: AaveDcaStrategy,
        remaining_order_count: int,
) -> None:
    native_gas_requirement: AaveDcaNativeGasRequirement = await assess_aave_dca_native_gas_requirement(
        aave_executor=aave_executor,
        blockchain_network=BlockchainNetwork(dca_strategy.blockchain_network.lower()),
        order_count=remaining_order_count,
        gas_units_per_order=AAVE_DCA_ORDER_ALERT_GAS_UNITS,
    )
    if native_gas_requirement.is_sufficient:
        if is_aave_dca_native_gas_comfortably_sufficient(native_gas_requirement):
            dca_strategy.native_gas_alerted_missing_avax = None
            dca_strategy.native_gas_alerted_covered_order_count = None
        return

    if not is_aave_dca_native_gas_shortfall_worse_than_alerted(
            native_gas_requirement=native_gas_requirement,
            alerted_missing_balance_avax=dca_strategy.native_gas_alerted_missing_avax,
            alerted_covered_order_count=dca_strategy.native_gas_alerted_covered_order_count,
    ):
        if is_aave_dca_native_gas_shortfall_eased_since_alert(native_gas_requirement, dca_strategy.native_gas_alerted_missing_avax):
            _record_alerted_native_gas_shortfall(dca_strategy, native_gas_requirement)
        logger.info(
            "[AAVEDCA][GASRESERVE][ALERT] Gas shortfall already alerted and not worse — strategy_id=%s missing_balance_avax=%.6f "
            "covered_order_count=%d",
            dca_strategy.id,
            native_gas_requirement.missing_balance_avax,
            native_gas_requirement.covered_order_count,
        )
        return

    worst_case_requirement: AaveDcaNativeGasRequirement = compute_aave_dca_native_gas_requirement(
        order_count=remaining_order_count,
        max_fee_per_gas_wei=native_gas_requirement.max_fee_per_gas_wei,
        wallet_balance_avax=native_gas_requirement.wallet_balance_avax,
        minimum_reserve_avax=native_gas_requirement.minimum_reserve_avax,
        gas_units_per_order=AAVE_DCA_ORDER_ESTIMATED_GAS_UNITS,
    )
    if dispatch_aave_dca_native_gas_shortfall_alert(dca_strategy, native_gas_requirement, worst_case_requirement):
        _record_alerted_native_gas_shortfall(dca_strategy, native_gas_requirement)


def _record_alerted_native_gas_shortfall(
        dca_strategy: AaveDcaStrategy,
        native_gas_requirement: AaveDcaNativeGasRequirement,
) -> None:
    dca_strategy.native_gas_alerted_missing_avax = native_gas_requirement.missing_balance_avax
    dca_strategy.native_gas_alerted_covered_order_count = native_gas_requirement.covered_order_count
