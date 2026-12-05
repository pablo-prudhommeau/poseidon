from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from src.api.http.api_schemas import (
    AnalyticsResponse,
    AaveDcaOrdersResponse,
    AaveDcaStrategiesResponse,
    AaveDcaStrategyCreatePayload,
    AaveDcaStrategyCreateResponse,
    AaveDcaStrategyStatusUpdatePayload,
    AaveDcaStrategyStatusUpdateResponse,
    TradingEvaluationPayload,
    TradingPositionPayload,
    TradingPositionsResponse,
)
from src.api.serializers import (
    serialize_aave_dca_order,
    serialize_aave_dca_strategy,
    serialize_shadowing_verdict_as_trading_evaluation_payload,
    serialize_trading_evaluation,
    serialize_trading_position,
)
from src.cache.cache_invalidator import cache_invalidator
from src.cache.cache_realm import CacheRealm
from src.configuration.config import settings
from src.core.aavedca.aave_dca_funding_guard_service import compute_aave_dca_remaining_budget, ensure_aave_dca_funding
from src.core.aavedca.aave_dca_gas_reserve_service import ensure_aave_dca_native_gas_for_new_strategy
from src.core.aavedca.aave_dca_helpers import generate_comparative_snapshot, generate_linear_execution_calendar
from src.core.aavedca.aave_dca_strategy_status_service import (
    ensure_no_other_active_aave_dca_strategy,
    update_aave_dca_strategy_status,
)
from src.core.aavedca.aave_dca_structures import AaveDcaStrategyStatus, AaveDcaStrategyStatusChange
from src.core.aavedca.aave_dca_utils import is_aave_dca_strategy_status_transition_allowed
from src.core.structures.structures import BlockchainNetwork
from src.core.trading.analytics.trading_analytics_helpers import (
    build_exit_reason_by_evaluation_id,
    map_trading_evaluation,
    map_trading_shadowing_verdict,
)
from src.core.trading.analytics.trading_analytics_service import build_analytics_response
from src.core.trading.cache.trading_cache import trading_cache
from src.core.trading.trading_service import (
    compute_position_realized_profit_and_loss_usd,
    group_trades_by_evaluation_id,
)
from src.core.utils.date_utils import get_current_local_datetime
from src.integrations.aave.aave_executor import AaveExecutor
from src.logging.logger import get_application_logger
from src.persistence.dao.aave_dca_order_dao import AaveDcaOrderDao
from src.persistence.dao.aave_dca_strategy_dao import AaveDcaStrategyDao
from src.persistence.dao.trading_evaluation_dao import TradingEvaluationDao
from src.persistence.dao.trading_position_dao import TradingPositionDao
from src.persistence.dao.trading_shadowing_probe_dao import TradingShadowingProbeDao
from src.persistence.dao.trading_shadowing_verdict_dao import TradingShadowingVerdictDao
from src.persistence.dao.trading_trade_dao import TradingTradeDao
from src.persistence.models import AaveDcaStrategy, PositionPhase, TradeSide, TradingEvaluation, TradingTrade

logger = get_application_logger(__name__)

aave_executor_client = AaveExecutor()


def _resolve_last_sell_execution_price(evaluation_trades: list[TradingTrade]) -> Optional[float]:
    last_sell_execution_price: Optional[float] = None
    last_sell_created_at: Optional[datetime] = None
    for trade_record in evaluation_trades:
        if trade_record.trade_side != TradeSide.SELL:
            continue
        if trade_record.execution_price <= 0.0:
            continue
        if last_sell_created_at is None or trade_record.created_at >= last_sell_created_at:
            last_sell_created_at = trade_record.created_at
            last_sell_execution_price = trade_record.execution_price
    return last_sell_execution_price


def build_live_trading_analytics_response(
        database_session: Session,
        limit_results: int,
) -> AnalyticsResponse:
    evaluation_dao = TradingEvaluationDao(database_session)
    position_dao = TradingPositionDao(database_session)

    evaluation_rows = evaluation_dao.retrieve_recent_evaluations(limit_count=limit_results)
    total_evaluations = evaluation_dao.count_total_evaluations()
    staled_positions = position_dao.retrieve_by_phase(PositionPhase.STALED)
    staled_token_addresses: set[str] = {position.token_address for position in staled_positions}

    evaluation_ids = [evaluation_row.id for evaluation_row in evaluation_rows]
    linked_positions = position_dao.retrieve_by_evaluation_ids(evaluation_ids)
    exit_reason_by_evaluation_id = build_exit_reason_by_evaluation_id(linked_positions)

    analytics_records = [
        map_trading_evaluation(
            evaluation_row,
            exit_reason=exit_reason_by_evaluation_id.get(evaluation_row.id, ""),
        )
        for evaluation_row in evaluation_rows
    ]
    return build_analytics_response(analytics_records, total_evaluations, staled_token_addresses)


def build_shadow_trading_analytics_response(
        database_session: Session,
        limit_results: int,
) -> AnalyticsResponse:
    verdict_dao = TradingShadowingVerdictDao(database_session)
    probe_dao = TradingShadowingProbeDao(database_session)

    resolved_verdicts = verdict_dao.retrieve_recent_resolved(limit_count=limit_results)
    total_evaluations = probe_dao.count_total_probes()
    analytics_records = [map_trading_shadowing_verdict(verdict) for verdict in resolved_verdicts]
    return build_analytics_response(analytics_records, total_evaluations, set())


def build_trading_evaluation_payload_for_evaluation_id(
        evaluation_id: int,
        database_session: Session,
) -> Optional[TradingEvaluationPayload]:
    evaluation_dao = TradingEvaluationDao(database_session)
    evaluation = evaluation_dao.retrieve_by_id(evaluation_id)
    if evaluation is None:
        return None

    evaluation_payload = serialize_trading_evaluation(evaluation)
    linked_position = resolve_linked_position_payload_for_evaluation(evaluation_id, database_session)
    if linked_position is not None:
        return evaluation_payload.model_copy(update={"linked_position": linked_position})
    return evaluation_payload


def build_shadow_evaluation_payloads_for_pair(
        pair_address: str,
        database_session: Session,
        limit_count: int = 100,
) -> List[TradingEvaluationPayload]:
    verdict_dao = TradingShadowingVerdictDao(database_session)
    resolved_verdicts = verdict_dao.retrieve_resolved_for_pair(pair_address, limit_count=limit_count)
    return [
        serialize_shadowing_verdict_as_trading_evaluation_payload(verdict)
        for verdict in resolved_verdicts
    ]


def build_open_positions_response(database_session: Session) -> TradingPositionsResponse:
    trading_state = trading_cache.get_trading_state()
    cached_positions = trading_state.positions

    if cached_positions is not None:
        return TradingPositionsResponse(positions=cached_positions)

    position_dao = TradingPositionDao(database_session)
    evaluation_dao = TradingEvaluationDao(database_session)
    trade_dao = TradingTradeDao(database_session)
    open_positions = position_dao.retrieve_open_positions()
    evaluation_ids = [position.evaluation_id for position in open_positions]
    linked_evaluations = evaluation_dao.retrieve_by_evaluation_ids(evaluation_ids)
    evaluations_by_id: dict[int, TradingEvaluation] = {
        linked_evaluation.id: linked_evaluation for linked_evaluation in linked_evaluations
    }
    trades_by_evaluation_id = group_trades_by_evaluation_id(trade_dao.retrieve_by_evaluation_ids(evaluation_ids))
    serialized_positions: List[TradingPositionPayload] = []
    for position in open_positions:
        linked_evaluation = evaluations_by_id[position.evaluation_id]
        realized_profit_and_loss_usd = compute_position_realized_profit_and_loss_usd(
            trades_by_evaluation_id.get(position.evaluation_id, []),
        )
        serialized_positions.append(
            serialize_trading_position(
                position,
                last_price=position.entry_price,
                evaluation_order_notional_value_usd=linked_evaluation.order_notional_value_usd,
                realized_profit_and_loss_usd=realized_profit_and_loss_usd,
            )
        )
    return TradingPositionsResponse(positions=serialized_positions)


def resolve_linked_position_payload_for_evaluation(
        evaluation_id: int,
        database_session: Session,
) -> Optional[TradingPositionPayload]:
    trading_state = trading_cache.get_trading_state()
    cached_positions = trading_state.positions
    if cached_positions is not None:
        for cached_position in cached_positions:
            if cached_position.evaluation_id == evaluation_id:
                return cached_position

    position_dao = TradingPositionDao(database_session)
    position_record = position_dao.retrieve_latest_by_evaluation_id(evaluation_id)
    if position_record is None:
        return None

    last_price_candidate: Optional[float] = None
    if trading_state.position_prices is not None:
        for position_price_entry in trading_state.position_prices:
            if position_price_entry.position_id == position_record.id:
                last_price_candidate = position_price_entry.last_price
                break

    evaluation_dao = TradingEvaluationDao(database_session)
    evaluations_by_id: dict[int, TradingEvaluation] = {
        linked_evaluation.id: linked_evaluation
        for linked_evaluation in evaluation_dao.retrieve_by_evaluation_ids([position_record.evaluation_id])
    }
    linked_evaluation = evaluations_by_id[position_record.evaluation_id]

    trade_dao = TradingTradeDao(database_session)
    evaluation_trades = trade_dao.retrieve_by_evaluation_id(position_record.evaluation_id)
    realized_profit_and_loss_usd = compute_position_realized_profit_and_loss_usd(evaluation_trades)

    if last_price_candidate is None and position_record.position_phase in (PositionPhase.CLOSED, PositionPhase.CLOSING):
        last_price_candidate = _resolve_last_sell_execution_price(evaluation_trades)

    return serialize_trading_position(
        position_record,
        last_price=last_price_candidate,
        evaluation_order_notional_value_usd=linked_evaluation.order_notional_value_usd,
        realized_profit_and_loss_usd=realized_profit_and_loss_usd,
    )


def compute_dca_amount_per_execution_order(strategy_payload: AaveDcaStrategyCreatePayload) -> float:
    if strategy_payload.total_planned_executions <= 0:
        return 0.0
    return strategy_payload.total_allocated_budget / strategy_payload.total_planned_executions


def build_dca_strategy_entity(
        strategy_payload: AaveDcaStrategyCreatePayload,
        historical_backtest_payload: dict,
        current_local_time: datetime,
) -> AaveDcaStrategy:
    return AaveDcaStrategy(
        blockchain_network=strategy_payload.blockchain_network.value,
        source_asset_symbol=strategy_payload.source_asset_symbol,
        source_asset_address=strategy_payload.source_asset_address,
        source_asset_decimals=strategy_payload.source_asset_decimals,
        target_asset_symbol=strategy_payload.target_asset_symbol,
        target_asset_address=strategy_payload.target_asset_address,
        target_asset_decimals=strategy_payload.target_asset_decimals,
        binance_trading_pair=strategy_payload.binance_trading_pair,
        total_allocated_budget=strategy_payload.total_allocated_budget,
        total_planned_executions=strategy_payload.total_planned_executions,
        amount_per_execution_order=compute_dca_amount_per_execution_order(strategy_payload),
        slippage_tolerance=strategy_payload.slippage_tolerance,
        average_unit_price_elasticity_factor=strategy_payload.average_unit_price_elasticity_factor,
        current_cycle_index=strategy_payload.current_cycle_index,
        previous_all_time_high_price=strategy_payload.previous_all_time_high_price,
        previous_bull_market_amplitude_percentage=strategy_payload.previous_bull_market_amplitude_percentage,
        curve_flattening_factor=strategy_payload.curve_flattening_factor,
        bear_market_bottom_multiplier=strategy_payload.bear_market_bottom_multiplier,
        minimum_bull_market_multiplier=strategy_payload.minimum_bull_market_multiplier,
        aave_estimated_annual_percentage_yield=strategy_payload.aave_estimated_annual_percentage_yield,
        strategy_start_date=strategy_payload.strategy_start_date,
        strategy_end_date=strategy_payload.strategy_end_date,
        strategy_status=AaveDcaStrategyStatus.ACTIVE.value,
        bypass_security_approval=strategy_payload.bypass_security_approval,
        available_dry_powder=0.0,
        total_deployed_amount=0.0,
        average_purchase_price=0.0,
        realized_aave_yield_amount=0.0,
        last_yield_calculation_timestamp=current_local_time,
        historical_backtest_payload=historical_backtest_payload,
        created_at=current_local_time,
        updated_at=current_local_time,
    )


async def create_aave_dca_strategy_from_payload(
        database_session: Session,
        strategy_payload: AaveDcaStrategyCreatePayload,
) -> AaveDcaStrategyCreateResponse:
    dca_strategy_dao = AaveDcaStrategyDao(database_session)
    dca_order_dao = AaveDcaOrderDao(database_session)

    ensure_no_other_active_aave_dca_strategy(
        strategy_dao=dca_strategy_dao,
        blockchain_network=strategy_payload.blockchain_network,
        excluded_strategy_id=None,
    )
    if not settings.AAVE_DCA_PAPER_MODE:
        await ensure_aave_dca_native_gas_for_new_strategy(
            aave_executor=aave_executor_client,
            blockchain_network=strategy_payload.blockchain_network,
            order_count=strategy_payload.total_planned_executions,
        )
        await ensure_aave_dca_funding(
            aave_executor=aave_executor_client,
            blockchain_network=strategy_payload.blockchain_network,
            source_asset_address=strategy_payload.source_asset_address,
            source_asset_symbol=strategy_payload.source_asset_symbol,
            source_asset_decimals=strategy_payload.source_asset_decimals,
            required_amount=strategy_payload.total_allocated_budget,
        )

    backtest_comparative_snapshot = await generate_comparative_snapshot(
        symbol=strategy_payload.binance_trading_pair,
        start_date=strategy_payload.bear_market_start_date,
        end_date=strategy_payload.bear_market_end_date,
        total_budget=strategy_payload.total_allocated_budget,
        total_execution_cycles=strategy_payload.total_planned_executions,
        price_elasticity_aggressiveness=strategy_payload.average_unit_price_elasticity_factor,
    )

    current_local_time = get_current_local_datetime()
    new_dca_strategy = build_dca_strategy_entity(
        strategy_payload,
        backtest_comparative_snapshot.model_dump(mode="json"),
        current_local_time,
    )

    saved_dca_strategy = dca_strategy_dao.save(new_dca_strategy)
    scheduled_orders = generate_linear_execution_calendar(saved_dca_strategy)
    dca_order_dao.bulk_save(scheduled_orders)

    cache_invalidator.mark_dirty(CacheRealm.AAVE_DCA_STRATEGIES)

    return AaveDcaStrategyCreateResponse(
        message="Strategy successfully created",
        strategy_id=saved_dca_strategy.id,
        orders_count=len(scheduled_orders),
    )


async def ensure_aave_dca_funding_before_activation(
        database_session: Session,
        strategy_uid: int,
        requested_status: AaveDcaStrategyStatus,
) -> None:
    if requested_status != AaveDcaStrategyStatus.ACTIVE or settings.AAVE_DCA_PAPER_MODE:
        return
    dca_strategy_dao = AaveDcaStrategyDao(database_session)
    dca_strategy: Optional[AaveDcaStrategy] = dca_strategy_dao.retrieve_by_id(strategy_uid)
    if dca_strategy is None:
        return
    previous_status = AaveDcaStrategyStatus(dca_strategy.strategy_status)
    if previous_status == requested_status or not is_aave_dca_strategy_status_transition_allowed(previous_status, requested_status):
        return
    blockchain_network = BlockchainNetwork(dca_strategy.blockchain_network.lower())
    ensure_no_other_active_aave_dca_strategy(
        strategy_dao=dca_strategy_dao,
        blockchain_network=blockchain_network,
        excluded_strategy_id=strategy_uid,
    )
    await ensure_aave_dca_funding(
        aave_executor=aave_executor_client,
        blockchain_network=blockchain_network,
        source_asset_address=dca_strategy.source_asset_address,
        source_asset_symbol=dca_strategy.source_asset_symbol,
        source_asset_decimals=dca_strategy.source_asset_decimals,
        required_amount=compute_aave_dca_remaining_budget(dca_strategy),
    )


async def update_aave_dca_strategy_status_from_payload(
        database_session: Session,
        strategy_uid: int,
        status_payload: AaveDcaStrategyStatusUpdatePayload,
) -> AaveDcaStrategyStatusUpdateResponse:
    await ensure_aave_dca_funding_before_activation(database_session, strategy_uid, status_payload.strategy_status)
    strategy_status_change: AaveDcaStrategyStatusChange = update_aave_dca_strategy_status(
        database_session=database_session,
        strategy_id=strategy_uid,
        requested_status=status_payload.strategy_status,
    )
    cache_invalidator.mark_dirty(CacheRealm.AAVE_DCA_STRATEGIES)

    message: str = f"Strategy status changed to {strategy_status_change.status.value}"
    if strategy_status_change.suspended_in_flight_order_count > 0:
        message = (
            f"{message}, {strategy_status_change.suspended_in_flight_order_count} suspended order(s) "
            f"stopped mid-execution: their funds may be in the wallet"
        )
    return AaveDcaStrategyStatusUpdateResponse(
        message=message,
        strategy_id=strategy_status_change.strategy_id,
        previous_strategy_status=strategy_status_change.previous_status,
        strategy_status=strategy_status_change.status,
        suspended_in_flight_order_count=strategy_status_change.suspended_in_flight_order_count,
    )


async def build_aave_dca_strategies_response(database_session: Session) -> AaveDcaStrategiesResponse:
    dca_strategy_dao = AaveDcaStrategyDao(database_session)
    registered_strategies = dca_strategy_dao.retrieve_all()
    strategy_payloads = []
    for registered_strategy in registered_strategies:
        live_metrics = await aave_executor_client.get_live_metrics(
            chain=BlockchainNetwork(registered_strategy.blockchain_network.lower()),
            asset_in_address=registered_strategy.source_asset_address,
            asset_out_address=registered_strategy.target_asset_address,
        )
        strategy_payloads.append(serialize_aave_dca_strategy(registered_strategy, live_metrics))
    return AaveDcaStrategiesResponse(strategies=strategy_payloads)


def build_aave_dca_orders_response(database_session: Session, strategy_uid: int) -> AaveDcaOrdersResponse:
    dca_order_dao = AaveDcaOrderDao(database_session)
    strategy_orders = dca_order_dao.retrieve_by_strategy(strategy_uid)
    serialized_orders = [serialize_aave_dca_order(execution_order) for execution_order in strategy_orders]
    return AaveDcaOrdersResponse(orders=serialized_orders)
