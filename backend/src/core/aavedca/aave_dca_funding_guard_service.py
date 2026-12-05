from __future__ import annotations

from src.core.aavedca.aave_dca_structures import (
    AaveDcaFundingRequirement,
    AaveDcaInsufficientFundingError,
)
from src.core.structures.structures import BlockchainNetwork
from src.integrations.aave.aave_executor import AaveExecutor
from src.logging.logger import get_application_logger
from src.persistence.models import AaveDcaStrategy

logger = get_application_logger(__name__)


def compute_aave_dca_remaining_budget(dca_strategy: AaveDcaStrategy) -> float:
    return max(
        dca_strategy.total_allocated_budget - dca_strategy.total_deployed_amount, 0.0
    )


def compute_aave_dca_funding_requirement(
    source_asset_symbol: str,
    source_asset_decimals: int,
    required_amount: float,
    aave_supply_balance: float,
) -> AaveDcaFundingRequirement:
    missing_amount: float = max(required_amount - aave_supply_balance, 0.0)
    half_base_unit: float = 0.5 / float(10**source_asset_decimals)
    return AaveDcaFundingRequirement(
        source_asset_symbol=source_asset_symbol,
        required_amount=required_amount,
        aave_supply_balance=aave_supply_balance,
        missing_amount=missing_amount,
        is_sufficient=missing_amount <= half_base_unit,
    )


async def assess_aave_dca_funding_requirement(
    aave_executor: AaveExecutor,
    blockchain_network: BlockchainNetwork,
    source_asset_address: str,
    source_asset_symbol: str,
    source_asset_decimals: int,
    required_amount: float,
) -> AaveDcaFundingRequirement:
    aave_supply_balance: float = await aave_executor.fetch_token_balance(
        blockchain_network, source_asset_address
    )
    funding_requirement: AaveDcaFundingRequirement = (
        compute_aave_dca_funding_requirement(
            source_asset_symbol=source_asset_symbol,
            source_asset_decimals=source_asset_decimals,
            required_amount=required_amount,
            aave_supply_balance=aave_supply_balance,
        )
    )
    logger.debug(
        "Aave funding requirement on %s: balance=%.6f required=%.6f missing=%.6f is_sufficient=%s",
        blockchain_network.value,
        funding_requirement.aave_supply_balance,
        funding_requirement.required_amount,
        funding_requirement.missing_amount,
        funding_requirement.is_sufficient,
    )
    return funding_requirement


async def ensure_aave_dca_funding(
    aave_executor: AaveExecutor,
    blockchain_network: BlockchainNetwork,
    source_asset_address: str,
    source_asset_symbol: str,
    source_asset_decimals: int,
    required_amount: float,
) -> None:
    funding_requirement: AaveDcaFundingRequirement = (
        await assess_aave_dca_funding_requirement(
            aave_executor=aave_executor,
            blockchain_network=blockchain_network,
            source_asset_address=source_asset_address,
            source_asset_symbol=source_asset_symbol,
            source_asset_decimals=source_asset_decimals,
            required_amount=required_amount,
        )
    )
    if not funding_requirement.is_sufficient:
        logger.info("Strategy funding refused: %s", funding_requirement.describe())
        raise AaveDcaInsufficientFundingError(funding_requirement)
