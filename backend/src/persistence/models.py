from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from sqlalchemy import Enum as SQLAlchemyEnum, Float, Integer, String, JSON, Boolean, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.aavedca.aave_dca_structures import AaveDcaOrderStatus, AaveDcaStrategyStatus
from src.core.trading.screener.trading_screener_structures import TradingScreenerEnvelope
from src.core.trading.shadowing.trading_shadowing_structures import (
    TradingCandidateShadowingMetricEvaluation,
    TradingShadowingRegime,
)
from src.core.trading.trading_constants import TOKEN_SYMBOL_MAXIMUM_LENGTH
from src.core.trading.trading_structures import TradingCortexInferenceSnapshot
from src.core.utils.date_utils import get_current_local_datetime
from src.persistence.database_session_manager import DatabaseBaseModel
from src.persistence.database_utils import PydanticModelJsonType, PydanticModelListJsonType, ScreenerEnvelopeJsonType


class PositionPhase(Enum):
    OPEN = "OPEN"
    PARTIAL = "PARTIAL"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    STALED = "STALED"


class TradeSide(Enum):
    BUY = "BUY"
    SELL = "SELL"


class ExecutionStatus(Enum):
    PAPER = "PAPER"
    LIVE = "LIVE"


class TradingCortexModelRole(Enum):
    CHAMPION = "CHAMPION"
    CHALLENGER = "CHALLENGER"
    RETIRED = "RETIRED"


class TradingPosition(DatabaseBaseModel):
    __tablename__ = "trading_positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("trading_evaluations.id"), nullable=False)
    token_symbol: Mapped[str] = mapped_column(String(TOKEN_SYMBOL_MAXIMUM_LENGTH), index=True, nullable=False)
    blockchain_network: Mapped[str] = mapped_column(String(32), nullable=False)
    token_address: Mapped[str] = mapped_column(String(128), nullable=False)
    pair_address: Mapped[str] = mapped_column(String(128), nullable=False)
    dex_id: Mapped[str] = mapped_column(String(32), nullable=False)
    open_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    current_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    breakeven_arm_price: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss_price: Mapped[float] = mapped_column(Float, nullable=False)
    initial_stop_loss_price: Mapped[float] = mapped_column(Float, nullable=False)
    position_phase: Mapped[PositionPhase] = mapped_column(SQLAlchemyEnum(PositionPhase, name="positionphase", native_enum=False, length=50), nullable=False)
    breakeven_stop_armed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    updated_at: Mapped[datetime] = mapped_column(onupdate=get_current_local_datetime, nullable=False)
    closed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    def __repr__(self) -> str:
        return f"<TradingPosition token_symbol={self.token_symbol} token_address={self.token_address[-6:]} open_quantity={self.open_quantity} position_phase={self.position_phase}>"


class TradingTrade(DatabaseBaseModel):
    __tablename__ = "trading_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("trading_evaluations.id"), nullable=False)
    trade_side: Mapped[TradeSide] = mapped_column(SQLAlchemyEnum(TradeSide, name="tradeside", native_enum=False, length=50), index=True)
    token_symbol: Mapped[str] = mapped_column(String(TOKEN_SYMBOL_MAXIMUM_LENGTH), index=True)
    blockchain_network: Mapped[str] = mapped_column(String(32), nullable=False)
    execution_price: Mapped[float] = mapped_column(Float, nullable=False)
    execution_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    transaction_fee: Mapped[float] = mapped_column(Float, nullable=False)
    realized_profit_and_loss: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    execution_status: Mapped[ExecutionStatus] = mapped_column(SQLAlchemyEnum(ExecutionStatus, name="executionstatus", native_enum=False, length=50), nullable=False)
    token_address: Mapped[str] = mapped_column(String(128), nullable=False)
    pair_address: Mapped[str] = mapped_column(String(128), nullable=False)
    dex_id: Mapped[str] = mapped_column(String(32), nullable=False)
    transaction_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False)

    def __repr__(self) -> str:
        return f"<TradingTrade trade_side={self.trade_side} token_symbol={self.token_symbol} execution_quantity={self.execution_quantity} execution_price={self.execution_price}>"


class TradingPortfolioSnapshot(DatabaseBaseModel):
    __tablename__ = "trading_portfolio_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    total_equity_value: Mapped[float] = mapped_column(Float, nullable=False)
    deployable_cash_usd: Mapped[float] = mapped_column(Float, nullable=False)
    holdings_mark_to_market_usd: Mapped[float] = mapped_column(Float, nullable=False)
    wallet_auxiliary_assets_usd: Mapped[float] = mapped_column(Float, nullable=False)
    total_gas_refill_locked_stablecoin_usd: Mapped[float] = mapped_column(Float, nullable=False)
    sizing_capital_usd: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False, index=True)

    def __repr__(self) -> str:
        return (
            f"<TradingPortfolioSnapshot total_equity_value={self.total_equity_value} "
            f"deployable_cash_usd={self.deployable_cash_usd} "
            f"holdings_mark_to_market_usd={self.holdings_mark_to_market_usd} "
            f"wallet_auxiliary_assets_usd={self.wallet_auxiliary_assets_usd} "
            f"total_gas_refill_locked_stablecoin_usd={self.total_gas_refill_locked_stablecoin_usd} "
            f"sizing_capital_usd={self.sizing_capital_usd}>"
        )


class TradingEvaluation(DatabaseBaseModel):
    __tablename__ = "trading_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_symbol: Mapped[str] = mapped_column(String(TOKEN_SYMBOL_MAXIMUM_LENGTH), index=True, nullable=False)
    blockchain_network: Mapped[str] = mapped_column(String(32), nullable=False)
    token_address: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    pair_address: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    price_usd: Mapped[float] = mapped_column(Float, nullable=False)
    price_native: Mapped[float] = mapped_column(Float, nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(nullable=False)
    candidate_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    ai_adjusted_quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    ai_probability_take_profit_before_stop_loss: Mapped[float] = mapped_column(Float, nullable=False)
    ai_quality_score_delta: Mapped[float] = mapped_column(Float, nullable=False)
    token_age_hours: Mapped[float] = mapped_column(Float, nullable=False)
    volume_m5_usd: Mapped[float] = mapped_column(Float, nullable=False)
    volume_h1_usd: Mapped[float] = mapped_column(Float, nullable=False)
    volume_h6_usd: Mapped[float] = mapped_column(Float, nullable=False)
    volume_h24_usd: Mapped[float] = mapped_column(Float, nullable=False)
    liquidity_usd: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_m5: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_h1: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_h6: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_h24: Mapped[float] = mapped_column(Float, nullable=False)
    transaction_count_m5: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count_h1: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count_h6: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count_h24: Mapped[int] = mapped_column(Integer, nullable=False)
    buy_to_sell_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    market_cap_usd: Mapped[float] = mapped_column(Float, nullable=False)
    fully_diluted_valuation_usd: Mapped[float] = mapped_column(Float, nullable=False)
    promotion_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    execution_decision: Mapped[str] = mapped_column(String(16), nullable=False)
    sizing_multiplier: Mapped[float] = mapped_column(Float, nullable=False)
    order_notional_value_usd: Mapped[float] = mapped_column(Float, nullable=False)
    free_cash_before_execution_usd: Mapped[float] = mapped_column(Float, nullable=False)
    free_cash_after_execution_usd: Mapped[float] = mapped_column(Float, nullable=False)
    cortex_inference_summary: Mapped[Optional[TradingCortexInferenceSnapshot]] = mapped_column(
        PydanticModelJsonType(TradingCortexInferenceSnapshot),
        nullable=True,
    )
    shadowing_regime: Mapped[Optional[TradingShadowingRegime]] = mapped_column(
        PydanticModelJsonType(TradingShadowingRegime),
        nullable=True,
    )
    shadowing_metrics: Mapped[Optional[list[TradingCandidateShadowingMetricEvaluation]]] = mapped_column(
        PydanticModelListJsonType(TradingCandidateShadowingMetricEvaluation),
        nullable=True,
    )
    screener_envelope: Mapped[TradingScreenerEnvelope] = mapped_column(ScreenerEnvelopeJsonType(), nullable=False)
    raw_configuration_settings: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    outcomes: Mapped[list[TradingOutcome]] = relationship("TradingOutcome", back_populates="evaluation", cascade="all, delete-orphan")


class TradingShadowingProbe(DatabaseBaseModel):
    __tablename__ = "trading_shadowing_probes"
    __table_args__ = (
        Index("ix_trading_shadowing_probes_token_address_probed_at", "token_address", "probed_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_symbol: Mapped[str] = mapped_column(String(TOKEN_SYMBOL_MAXIMUM_LENGTH), index=True, nullable=False)
    blockchain_network: Mapped[str] = mapped_column(String(32), nullable=False)
    token_address: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    pair_address: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    dex_id: Mapped[str] = mapped_column(String(32), nullable=False)
    entry_price_usd: Mapped[float] = mapped_column(Float, nullable=False)
    candidate_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False)
    token_age_hours: Mapped[float] = mapped_column(Float, nullable=False)
    volume_m5_usd: Mapped[float] = mapped_column(Float, nullable=False)
    volume_h1_usd: Mapped[float] = mapped_column(Float, nullable=False)
    volume_h6_usd: Mapped[float] = mapped_column(Float, nullable=False)
    volume_h24_usd: Mapped[float] = mapped_column(Float, nullable=False)
    liquidity_usd: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_m5: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_h1: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_h6: Mapped[float] = mapped_column(Float, nullable=False)
    price_change_percentage_h24: Mapped[float] = mapped_column(Float, nullable=False)
    transaction_count_m5: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count_h1: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count_h6: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_count_h24: Mapped[int] = mapped_column(Integer, nullable=False)
    buy_to_sell_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    market_cap_usd: Mapped[float] = mapped_column(Float, nullable=False)
    fully_diluted_valuation_usd: Mapped[float] = mapped_column(Float, nullable=False)
    promotion_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    order_notional_value_usd: Mapped[float] = mapped_column(Float, nullable=False)
    cortex_inference_summary: Mapped[Optional[TradingCortexInferenceSnapshot]] = mapped_column(
        PydanticModelJsonType(TradingCortexInferenceSnapshot),
        nullable=True,
    )
    shadowing_regime: Mapped[Optional[TradingShadowingRegime]] = mapped_column(
        PydanticModelJsonType(TradingShadowingRegime),
        nullable=True,
    )
    shadowing_metrics: Mapped[Optional[list[TradingCandidateShadowingMetricEvaluation]]] = mapped_column(
        PydanticModelListJsonType(TradingCandidateShadowingMetricEvaluation),
        nullable=True,
    )
    probed_at: Mapped[datetime] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = mapped_column(nullable=False)
    verdict: Mapped[TradingShadowingVerdict] = relationship(
        "TradingShadowingVerdict",
        back_populates="probe",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<TradingShadowingProbe token_symbol={self.token_symbol} token_address={self.token_address[-6:]} entry_price_usd={self.entry_price_usd}>"


class TradingShadowingVerdict(DatabaseBaseModel):
    __tablename__ = "trading_shadowing_verdicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    probe_id: Mapped[int] = mapped_column(ForeignKey("trading_shadowing_probes.id"), nullable=False, unique=True, index=True)
    take_profit_tier_1_price: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit_tier_2_price: Mapped[float] = mapped_column(Float, nullable=False)
    stop_loss_price: Mapped[float] = mapped_column(Float, nullable=False)
    take_profit_tier_1_hit_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    take_profit_tier_2_hit_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    stop_loss_hit_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    post_take_profit_tier_1_breakeven_touched_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    post_take_profit_tier_1_lowest_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    transient_slippage_first_deferred_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    stale_cause: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    realized_pnl_percentage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    realized_pnl_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    holding_duration_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_profitable: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(default=get_current_local_datetime, nullable=False, index=True)
    probe: Mapped[TradingShadowingProbe] = relationship("TradingShadowingProbe", back_populates="verdict")

    def __repr__(self) -> str:
        return f"<TradingShadowingVerdict probe_id={self.probe_id} exit_reason={self.exit_reason} is_profitable={self.is_profitable}>"


class TradingOutcome(DatabaseBaseModel):
    __tablename__ = "trading_outcomes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("trading_evaluations.id"), nullable=False, index=True)
    trade_id: Mapped[int] = mapped_column(ForeignKey("trading_trades.id"), nullable=False)
    realized_profit_and_loss_percentage: Mapped[float] = mapped_column(Float, nullable=False)
    realized_profit_and_loss_usd: Mapped[float] = mapped_column(Float, nullable=False)
    holding_duration_minutes: Mapped[float] = mapped_column(Float, nullable=False)
    is_profitable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    trade: Mapped[TradingTrade] = relationship("TradingTrade")
    evaluation: Mapped[TradingEvaluation] = relationship("TradingEvaluation", back_populates="outcomes")

    def __repr__(self) -> str:
        return f"<TradingOutcome evaluation_id={self.evaluation_id} is_profitable={self.is_profitable}>"


class AaveDcaStrategy(DatabaseBaseModel):
    __tablename__ = "aave_dca_strategies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    blockchain_network: Mapped[str] = mapped_column(String(32), nullable=False)
    source_asset_symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    source_asset_address: Mapped[str] = mapped_column(String(128), nullable=False)
    source_asset_decimals: Mapped[int] = mapped_column(Integer, nullable=False)
    target_asset_symbol: Mapped[str] = mapped_column(String(24), nullable=False)
    target_asset_address: Mapped[str] = mapped_column(String(128), nullable=False)
    target_asset_decimals: Mapped[int] = mapped_column(Integer, nullable=False)
    binance_trading_pair: Mapped[str] = mapped_column(String(24), nullable=False)
    total_allocated_budget: Mapped[float] = mapped_column(Float, nullable=False)
    total_planned_executions: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_per_execution_order: Mapped[float] = mapped_column(Float, nullable=False)
    slippage_tolerance: Mapped[float] = mapped_column(Float, nullable=False)
    average_unit_price_elasticity_factor: Mapped[float] = mapped_column(Float, nullable=False)
    current_cycle_index: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_all_time_high_price: Mapped[float] = mapped_column(Float, nullable=False)
    previous_bull_market_amplitude_percentage: Mapped[float] = mapped_column(Float, nullable=False)
    curve_flattening_factor: Mapped[float] = mapped_column(Float, nullable=False)
    bear_market_bottom_multiplier: Mapped[float] = mapped_column(Float, nullable=False)
    minimum_bull_market_multiplier: Mapped[float] = mapped_column(Float, nullable=False)
    aave_estimated_annual_percentage_yield: Mapped[float] = mapped_column(Float, nullable=False)
    realized_aave_yield_amount: Mapped[float] = mapped_column(Float, nullable=False)
    last_yield_calculation_timestamp: Mapped[datetime] = mapped_column(nullable=False)
    strategy_start_date: Mapped[datetime] = mapped_column(nullable=False)
    strategy_end_date: Mapped[datetime] = mapped_column(nullable=False)
    strategy_status: Mapped[AaveDcaStrategyStatus] = mapped_column(SQLAlchemyEnum(AaveDcaStrategyStatus, name="dcastrategystatus", native_enum=False, length=50), nullable=False)
    bypass_security_approval: Mapped[bool] = mapped_column(Boolean, nullable=False)
    available_dry_powder: Mapped[float] = mapped_column(Float, nullable=False)
    total_deployed_amount: Mapped[float] = mapped_column(Float, nullable=False)
    average_purchase_price: Mapped[float] = mapped_column(Float, nullable=False)
    historical_backtest_payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    native_gas_alerted_missing_avax: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    native_gas_alerted_covered_order_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False)
    updated_at: Mapped[datetime] = mapped_column(nullable=False)
    execution_orders: Mapped[list[AaveDcaOrder]] = relationship("AaveDcaOrder", back_populates="parent_strategy", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<AaveDcaStrategy identifier={self.id} blockchain_network={self.blockchain_network} routing={self.source_asset_symbol}->{self.target_asset_symbol}>"


class AaveDcaOrder(DatabaseBaseModel):
    __tablename__ = "aave_dca_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("aave_dca_strategies.id"), nullable=False)
    planned_execution_date: Mapped[datetime] = mapped_column(nullable=False)
    planned_source_asset_amount: Mapped[float] = mapped_column(Float, nullable=False)
    executed_source_asset_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    executed_target_asset_amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    order_status: Mapped[AaveDcaOrderStatus] = mapped_column(SQLAlchemyEnum(AaveDcaOrderStatus, name="dcaorderstatus", native_enum=False, length=50), nullable=False)
    actual_execution_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    executed_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    allocation_decision: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    allocation_multiplier: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    dry_powder_delta: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    reference_market_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    pipeline_operations: Mapped[Optional[dict[str, object]]] = mapped_column(JSON, nullable=True)
    pipeline_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    suspension_reason: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    telegram_message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    parent_strategy: Mapped[AaveDcaStrategy] = relationship("AaveDcaStrategy", back_populates="execution_orders")


class TradingCortexModelManifest(DatabaseBaseModel):
    __tablename__ = "trading_cortex_model_manifests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False, index=True, unique=True)
    feature_set_version: Mapped[str] = mapped_column(String(64), nullable=False)
    training_record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    validation_record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    training_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    dataset_window_start_at: Mapped[datetime] = mapped_column(nullable=False)
    dataset_window_end_at: Mapped[datetime] = mapped_column(nullable=False)
    success_probability_log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    success_probability_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    toxicity_probability_log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    toxicity_probability_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    expected_profit_and_loss_root_mean_squared_error: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_holding_time_root_mean_squared_error: Mapped[float] = mapped_column(Float, nullable=False)
    fragility_probability_log_loss: Mapped[float] = mapped_column(Float, nullable=False)
    fragility_probability_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    success_probability_model_path: Mapped[str] = mapped_column(String(512), nullable=False)
    toxicity_probability_model_path: Mapped[str] = mapped_column(String(512), nullable=False)
    expected_profit_and_loss_model_path: Mapped[str] = mapped_column(String(512), nullable=False)
    predicted_holding_time_minutes_model_path: Mapped[str] = mapped_column(String(512), nullable=False)
    fragility_probability_model_path: Mapped[str] = mapped_column(String(512), nullable=False)
    ordered_feature_names: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    training_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    model_role: Mapped[TradingCortexModelRole] = mapped_column(SQLAlchemyEnum(TradingCortexModelRole, name="tradingcortexmodelrole", native_enum=False, length=32), nullable=False,index=True)
    promoted_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False)

    def __repr__(self) -> str:
        return f"<TradingCortexModelManifest version={self.model_version} role={self.model_role} active={self.is_active}>"

class ProviderOutageRecord(DatabaseBaseModel):
    __tablename__ = "provider_outages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    last_failure_at: Mapped[datetime] = mapped_column(nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    failed_call_count: Mapped[int] = mapped_column(Integer, nullable=False)
    successful_call_count: Mapped[int] = mapped_column(Integer, nullable=False)
