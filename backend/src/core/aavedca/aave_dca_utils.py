from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from src.configuration.config import settings
from src.core.aavedca.aave_dca_constants import (
    AAVE_DCA_NATIVE_GAS_ALERT_WORSENING_RATIO,
    AAVE_DCA_NATIVE_GAS_CRITICAL_COVERED_ORDER_COUNT,
)
from src.core.aavedca.aave_dca_structures import (
    AaveDcaAllocationDecision,
    AaveDcaNativeGasRequirement,
    AaveDcaOrderStatus,
    AaveDcaPipelineOperationStep,
    AaveDcaStrategyStatus,
)
from src.core.utils.date_utils import get_current_local_datetime
from src.integrations.aave.aave_structures import AaveEvmTransactionConfirmationFailureKind


def convert_token_amount_to_base_units(token_amount: float, token_decimals: int) -> int:
    decimal_amount: Decimal = Decimal(str(token_amount))
    scale_factor: Decimal = Decimal(10) ** token_decimals
    base_units: Decimal = decimal_amount * scale_factor
    return int(base_units)


def compute_implied_swap_price_usd(
        source_amount_base_units: int,
        target_amount_base_units: int,
        source_asset_decimals: int,
        target_asset_decimals: int,
) -> float:
    source_amount_decimal: Decimal = Decimal(source_amount_base_units) / Decimal(10) ** source_asset_decimals
    target_amount_decimal: Decimal = Decimal(target_amount_base_units) / Decimal(10) ** target_asset_decimals
    if target_amount_decimal <= Decimal(0):
        return 0.0
    return float(source_amount_decimal / target_amount_decimal)


def compute_price_deviation_percent(reference_price_usd: float, implied_price_usd: float) -> float:
    if reference_price_usd <= 0 or implied_price_usd <= 0:
        return 100.0
    return abs(implied_price_usd - reference_price_usd) / reference_price_usd * 100.0


def compute_pipeline_backoff_delay_seconds(attempt_count: int) -> int:
    exponential_delay_seconds: int = settings.AAVE_DCA_PIPELINE_BASE_BACKOFF_SECONDS * (2 ** max(attempt_count - 1, 0))
    return min(exponential_delay_seconds, settings.AAVE_DCA_PIPELINE_MAX_BACKOFF_SECONDS)


def compute_pipeline_next_attempt_at(attempt_count: int) -> datetime:
    delay_seconds: int = compute_pipeline_backoff_delay_seconds(attempt_count)
    return get_current_local_datetime() + timedelta(seconds=delay_seconds)


def resolve_pipeline_step_descriptor(order_status: AaveDcaOrderStatus) -> Optional[tuple[int, str]]:
    if order_status == AaveDcaOrderStatus.AWAITING_WITHDRAW:
        return 1, "Withdraw Aave"
    if order_status == AaveDcaOrderStatus.AWAITING_SWAP:
        return 2, "Swap LI.FI"
    if order_status == AaveDcaOrderStatus.AWAITING_SUPPLY:
        return 3, "Supply Aave"
    return None


def resolve_pipeline_operation_step(order_status: AaveDcaOrderStatus) -> Optional[AaveDcaPipelineOperationStep]:
    if order_status == AaveDcaOrderStatus.AWAITING_WITHDRAW:
        return AaveDcaPipelineOperationStep.WITHDRAW
    if order_status == AaveDcaOrderStatus.AWAITING_SWAP:
        return AaveDcaPipelineOperationStep.SWAP
    if order_status == AaveDcaOrderStatus.AWAITING_SUPPLY:
        return AaveDcaPipelineOperationStep.SUPPLY
    return None


def resolve_allocation_decision_display_title(allocation_decision: AaveDcaAllocationDecision) -> str:
    if allocation_decision == AaveDcaAllocationDecision.AGGRESSIVE_DIP_ACCUMULATION_SCALED:
        return "Accumulation Agressive 🚀"
    if allocation_decision == AaveDcaAllocationDecision.CONSERVATIVE_RETENTION_SCALED:
        return "Accumulation Prudente 🛡️"
    if allocation_decision == AaveDcaAllocationDecision.FALLBACK_NOMINAL_STRATEGY:
        return "Stratégie Nominale ⚖️"
    if allocation_decision == AaveDcaAllocationDecision.AVERAGE_PRICE_PROTECTION_HALT:
        return "Protection PRU [Halt] 🛑"
    return "Exécution Stratégique"


def format_allocation_decision_label(
        allocation_decision: AaveDcaAllocationDecision,
        allocation_multiplier: Optional[float],
) -> str:
    if allocation_multiplier is not None and allocation_multiplier != 1.0:
        return f"{allocation_decision.value} (×{allocation_multiplier:.2f})"
    return allocation_decision.value


def build_aave_dca_pipeline_step_failure_message(
        pipeline_step_label: str,
        onchain_revert_reason: Optional[str],
        confirmation_failure_kind: Optional[AaveEvmTransactionConfirmationFailureKind],
) -> str:
    if confirmation_failure_kind == AaveEvmTransactionConfirmationFailureKind.CONFIRMATION_TIMEOUT:
        return f"{pipeline_step_label} transaction confirmation timed out"
    if confirmation_failure_kind == AaveEvmTransactionConfirmationFailureKind.REPLACED_OR_DROPPED:
        return f"{pipeline_step_label} transaction was replaced or dropped before confirmation"
    if onchain_revert_reason is not None and onchain_revert_reason.strip():
        return f"{pipeline_step_label} transaction reverted on-chain: {onchain_revert_reason.strip()}"
    return f"{pipeline_step_label} transaction not confirmed"


def resolve_closest_market_timestamp(market_timestamps: list[int], target_timestamp: int) -> int:
    return min(market_timestamps, key=lambda current_timestamp: abs(current_timestamp - target_timestamp))


def compute_aave_dca_native_gas_requirement(
        order_count: int,
        max_fee_per_gas_wei: int,
        wallet_balance_avax: float,
        minimum_reserve_avax: float,
        gas_units_per_order: int,
) -> AaveDcaNativeGasRequirement:
    order_gas_cost_avax: float = gas_units_per_order * max_fee_per_gas_wei / (10 ** 18)
    estimated_gas_cost_avax: float = order_count * order_gas_cost_avax
    required_balance_avax: float = estimated_gas_cost_avax + minimum_reserve_avax
    is_sufficient: bool = wallet_balance_avax >= required_balance_avax
    covered_order_count: int = order_count
    if not is_sufficient and order_gas_cost_avax > 0:
        spendable_balance_avax: float = max(wallet_balance_avax - minimum_reserve_avax, 0.0)
        covered_order_count = min(int(spendable_balance_avax / order_gas_cost_avax), order_count)
    return AaveDcaNativeGasRequirement(
        order_count=order_count,
        gas_units_per_order=gas_units_per_order,
        max_fee_per_gas_wei=max_fee_per_gas_wei,
        estimated_gas_cost_avax=estimated_gas_cost_avax,
        minimum_reserve_avax=minimum_reserve_avax,
        required_balance_avax=required_balance_avax,
        wallet_balance_avax=wallet_balance_avax,
        missing_balance_avax=max(required_balance_avax - wallet_balance_avax, 0.0),
        covered_order_count=covered_order_count,
        is_sufficient=is_sufficient,
    )


def is_aave_dca_native_gas_critical(native_gas_requirement: AaveDcaNativeGasRequirement) -> bool:
    return (
            not native_gas_requirement.is_sufficient
            and native_gas_requirement.covered_order_count < AAVE_DCA_NATIVE_GAS_CRITICAL_COVERED_ORDER_COUNT
    )


def is_aave_dca_native_gas_shortfall_worse_than_alerted(
        native_gas_requirement: AaveDcaNativeGasRequirement,
        alerted_missing_balance_avax: Optional[float],
        alerted_covered_order_count: Optional[int],
) -> bool:
    if alerted_missing_balance_avax is None or alerted_covered_order_count is None:
        return True
    missing_balance_increase_avax: float = native_gas_requirement.missing_balance_avax - alerted_missing_balance_avax
    if missing_balance_increase_avax >= AAVE_DCA_NATIVE_GAS_ALERT_WORSENING_RATIO * native_gas_requirement.required_balance_avax:
        return True
    return (
            is_aave_dca_native_gas_critical(native_gas_requirement)
            and native_gas_requirement.covered_order_count < alerted_covered_order_count
    )


def is_aave_dca_native_gas_shortfall_eased_since_alert(
        native_gas_requirement: AaveDcaNativeGasRequirement,
        alerted_missing_balance_avax: float,
) -> bool:
    missing_balance_decrease_avax: float = alerted_missing_balance_avax - native_gas_requirement.missing_balance_avax
    return missing_balance_decrease_avax >= AAVE_DCA_NATIVE_GAS_ALERT_WORSENING_RATIO * native_gas_requirement.required_balance_avax


def is_aave_dca_native_gas_comfortably_sufficient(native_gas_requirement: AaveDcaNativeGasRequirement) -> bool:
    comfortable_balance_avax: float = native_gas_requirement.required_balance_avax * (1 + AAVE_DCA_NATIVE_GAS_ALERT_WORSENING_RATIO)
    return native_gas_requirement.wallet_balance_avax >= comfortable_balance_avax


def is_aave_dca_strategy_status_transition_allowed(
        current_status: AaveDcaStrategyStatus,
        requested_status: AaveDcaStrategyStatus,
) -> bool:
    if current_status in (AaveDcaStrategyStatus.COMPLETED, AaveDcaStrategyStatus.CANCELLED):
        return False
    return requested_status != current_status
