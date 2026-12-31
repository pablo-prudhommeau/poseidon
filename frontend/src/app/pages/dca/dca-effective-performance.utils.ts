import { DcaOrderPayload, DcaStrategyPayload } from '../../core/models';
import {
    resolveExecutedOrders,
    resolveObservedMarketPrice,
    resolveObservedOrders
} from './dca-strategy-path-projection/data/dca-strategy-path-projection-series-data.utils';

export interface DcaEffectivePerformance {
    marketPrice: number;
    totalBudget: number;
    deployedAmount: number;
    reserveAmount: number;
    remainingScheduleAmount: number;
    strategyValue: number;
    standardValue: number;
    lumpSumValue: number;
    strategyAverageUnitPrice: number;
    standardAverageUnitPrice: number;
    strategyEdgeVsStandard: number;
    strategyEdgeVsStandardPercentage: number;
    strategyEdgeVsLumpSum: number;
    strategyEdgeVsLumpSumPercentage: number;
    strategyReturnPercentage: number;
    purchaseCount: number;
    averagePurchaseAmount: number;
    receivedQuantity: number;
    extraQuantityVsStandard: number;
}

const AMOUNT_DUST_THRESHOLD = 1e-9;

function clearAmountDust(amount: number): number {
    return Math.abs(amount) < AMOUNT_DUST_THRESHOLD ? 0 : amount;
}

function resolveReceivedTargetAssetQuantity(executionOrder: DcaOrderPayload): number {
    const deployedAmount: number = executionOrder.executed_source_asset_amount ?? 0;
    const executionPrice: number = executionOrder.actual_execution_price ?? 0;
    return executionOrder.executed_target_asset_amount ?? (executionPrice > 0 ? deployedAmount / executionPrice : 0);
}

export function computeDcaEffectivePerformance(strategy: DcaStrategyPayload): DcaEffectivePerformance | null {
    const executionOrders: DcaOrderPayload[] = strategy.execution_orders ?? [];
    const marketPrice: number = strategy.live_market_price ?? 0;
    const nominalOrderAmount: number = strategy.amount_per_execution_order ?? 0;
    const totalBudget: number = strategy.total_allocated_budget ?? 0;

    const purchases: DcaOrderPayload[] = resolveExecutedOrders(executionOrders);
    const dueOrders: DcaOrderPayload[] = resolveObservedOrders(executionOrders);
    if (purchases.length === 0 || dueOrders.length === 0 || marketPrice <= 0 || nominalOrderAmount <= 0 || totalBudget <= 0) {
        return null;
    }

    const deployedAmount: number = purchases.reduce((total: number, order: DcaOrderPayload) => total + (order.executed_source_asset_amount ?? 0), 0);
    const receivedQuantity: number = purchases.reduce((total: number, order: DcaOrderPayload) => total + resolveReceivedTargetAssetQuantity(order), 0);
    const standardQuantity: number = dueOrders.reduce(
        (total: number, order: DcaOrderPayload) => total + nominalOrderAmount / (resolveObservedMarketPrice(order) as number),
        0
    );
    const firstObservedPrice: number = resolveObservedMarketPrice(dueOrders[0]) as number;
    if (receivedQuantity <= 0 || standardQuantity <= 0) {
        return null;
    }

    const dueScheduleAmount: number = nominalOrderAmount * dueOrders.length;
    const remainingScheduleAmount: number = clearAmountDust(totalBudget - dueScheduleAmount);
    const reserveAmount: number = clearAmountDust(dueScheduleAmount - deployedAmount);

    const strategyValue: number = receivedQuantity * marketPrice + reserveAmount + remainingScheduleAmount;
    const standardValue: number = standardQuantity * marketPrice + remainingScheduleAmount;
    const lumpSumValue: number = (totalBudget / firstObservedPrice) * marketPrice;

    return {
        marketPrice,
        totalBudget,
        deployedAmount,
        reserveAmount,
        remainingScheduleAmount,
        strategyValue,
        standardValue,
        lumpSumValue,
        strategyAverageUnitPrice: deployedAmount / receivedQuantity,
        standardAverageUnitPrice: dueScheduleAmount / standardQuantity,
        strategyEdgeVsStandard: strategyValue - standardValue,
        strategyEdgeVsStandardPercentage: ((strategyValue - standardValue) / standardValue) * 100,
        strategyEdgeVsLumpSum: strategyValue - lumpSumValue,
        strategyEdgeVsLumpSumPercentage: ((strategyValue - lumpSumValue) / lumpSumValue) * 100,
        strategyReturnPercentage: ((strategyValue - totalBudget) / totalBudget) * 100,
        purchaseCount: purchases.length,
        averagePurchaseAmount: deployedAmount / purchases.length,
        receivedQuantity,
        extraQuantityVsStandard: receivedQuantity - standardQuantity
    };
}

export function computeDcaRealizedDailyYield(strategy: DcaStrategyPayload): number | null {
    const accrualStart: number = new Date(strategy.created_at).getTime();
    const accrualEnd: number = new Date(strategy.last_yield_calculation_timestamp).getTime();
    const accrualDays: number = (accrualEnd - accrualStart) / (1000 * 60 * 60 * 24);
    return accrualDays > 0 ? strategy.realized_aave_yield_amount / accrualDays : null;
}
