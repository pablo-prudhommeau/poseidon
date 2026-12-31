from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from src.core.structures.structures import BlockchainNetwork


class ExternalProvider(Enum):
    BINANCE = "BINANCE"
    DEXSCREENER = "DEXSCREENER"
    FRANKFURTER = "FRANKFURTER"
    JUPITER = "JUPITER"
    LIFI = "LIFI"
    ROUTESCAN = "ROUTESCAN"
    RPC_AVALANCHE = "RPC_AVALANCHE"
    RPC_BASE = "RPC_BASE"
    RPC_BSC = "RPC_BSC"
    RPC_ROBINHOOD = "RPC_ROBINHOOD"
    RPC_SOLANA = "RPC_SOLANA"


EXTERNAL_PROVIDER_LABELS: dict[ExternalProvider, str] = {
    ExternalProvider.BINANCE: "Binance",
    ExternalProvider.DEXSCREENER: "DexScreener",
    ExternalProvider.FRANKFURTER: "Frankfurter",
    ExternalProvider.JUPITER: "Jupiter",
    ExternalProvider.LIFI: "LI.FI",
    ExternalProvider.ROUTESCAN: "Routescan",
    ExternalProvider.RPC_AVALANCHE: "Accès à la blockchain Avalanche",
    ExternalProvider.RPC_BASE: "Accès à la blockchain Base",
    ExternalProvider.RPC_BSC: "Accès à la blockchain BSC",
    ExternalProvider.RPC_ROBINHOOD: "Accès à la blockchain Robinhood",
    ExternalProvider.RPC_SOLANA: "Accès à la blockchain Solana",
}

EXTERNAL_PROVIDER_OUTAGE_EFFECTS: dict[ExternalProvider, str] = {
    ExternalProvider.BINANCE: "Les cours qui servent à l'achat périodique ne sont plus lus.",
    ExternalProvider.DEXSCREENER: "Le trading ne reçoit plus les cours de façon fiable.",
    ExternalProvider.FRANKFURTER: "La conversion entre euros et dollars n'est plus à jour.",
    ExternalProvider.JUPITER: "Les échanges sur Solana peuvent échouer.",
    ExternalProvider.LIFI: "Les échanges de jetons peuvent échouer.",
    ExternalProvider.ROUTESCAN: (
        "L'historique des mouvements sur Aave n'est plus à jour. "
        "La surveillance de l'argent placé continue."
    ),
    ExternalProvider.RPC_AVALANCHE: "L'argent placé sur Aave n'est plus surveillé de façon fiable.",
    ExternalProvider.RPC_BASE: "Le trading sur Base peut échouer.",
    ExternalProvider.RPC_BSC: "Le trading sur BSC peut échouer.",
    ExternalProvider.RPC_ROBINHOOD: "Le trading sur Robinhood peut échouer.",
    ExternalProvider.RPC_SOLANA: "Le trading sur Solana peut échouer.",
}

RPC_PROVIDER_BY_BLOCKCHAIN_NETWORK: dict[BlockchainNetwork, ExternalProvider] = {
    BlockchainNetwork.AVALANCHE: ExternalProvider.RPC_AVALANCHE,
    BlockchainNetwork.BASE: ExternalProvider.RPC_BASE,
    BlockchainNetwork.BSC: ExternalProvider.RPC_BSC,
    BlockchainNetwork.ROBINHOOD: ExternalProvider.RPC_ROBINHOOD,
    BlockchainNetwork.SOLANA: ExternalProvider.RPC_SOLANA,
}


@dataclass
class ProviderOutage:
    provider: ExternalProvider
    started_at_epoch: float
    last_failure_at_epoch: float
    failed_call_count: int = 0
    successful_call_count: int = 0
    first_success_after_failure_at_epoch: Optional[float] = None
    is_reported: bool = False
    last_persisted_at_epoch: Optional[float] = None
    record_id: Optional[int] = None
