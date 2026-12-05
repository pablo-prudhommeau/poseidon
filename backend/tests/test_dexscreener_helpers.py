from __future__ import annotations

from typing import Dict

from src.core.trading.trading_constants import TOKEN_SYMBOL_MAXIMUM_LENGTH
from src.integrations.dexscreener.dexscreener_constants import JSON
from src.integrations.dexscreener.dexscreener_helpers import map_pair_payload_to_token_information
from src.persistence.models import TradingEvaluation, TradingPosition, TradingShadowingProbe, TradingTrade

TOKEN_ADDRESS: str = "0xAE2Df3c1749daEE721c1BFcbbFDde5D61ae7cb99"
PAIR_ADDRESS: str = "0x708aEf3736C15FCc1c0b3606C5b9a33fe8656784"
QUOTE_TOKEN_ADDRESS: str = "0x0000000000000000000000000000000000000001"


def _build_pair_payload(base_symbol: str, base_name: str, quote_symbol: str) -> Dict[str, JSON]:
    return {
        "chainId": "robinhood",
        "dexId": "uniswap",
        "pairAddress": PAIR_ADDRESS,
        "baseToken": {"address": TOKEN_ADDRESS, "name": base_name, "symbol": base_symbol},
        "quoteToken": {"address": QUOTE_TOKEN_ADDRESS, "name": "USD Coin", "symbol": quote_symbol},
    }


def test_map_pair_payload_keeps_a_base_symbol_at_the_maximum_length() -> None:
    token_information = map_pair_payload_to_token_information(
        _build_pair_payload("A" * TOKEN_SYMBOL_MAXIMUM_LENGTH, "Ordinary name", "USDC")
    )

    assert token_information is not None
    assert token_information.base_token.symbol == "A" * TOKEN_SYMBOL_MAXIMUM_LENGTH


def test_map_pair_payload_drops_a_base_symbol_above_the_maximum_length() -> None:
    token_information = map_pair_payload_to_token_information(
        _build_pair_payload("A" * (TOKEN_SYMBOL_MAXIMUM_LENGTH + 1), "Ordinary name", "USDC")
    )

    assert token_information is None


def test_map_pair_payload_drops_a_base_symbol_that_exceeds_the_maximum_once_uppercased() -> None:
    token_information = map_pair_payload_to_token_information(_build_pair_payload("ß" * 13, "Ordinary name", "USDC"))

    assert token_information is None


def test_map_pair_payload_drops_a_base_symbol_of_thousands_of_characters() -> None:
    token_information = map_pair_payload_to_token_information(_build_pair_payload("BTC$" * 1500, "Ordinary name", "USDC"))

    assert token_information is None


def test_map_pair_payload_keeps_a_long_base_token_name() -> None:
    token_information = map_pair_payload_to_token_information(_build_pair_payload("BONK", "N" * 400, "USDC"))

    assert token_information is not None
    assert token_information.base_token.name == "N" * 400


def test_map_pair_payload_keeps_a_long_quote_token_symbol() -> None:
    token_information = map_pair_payload_to_token_information(
        _build_pair_payload("BONK", "Bonk", "Q" * (TOKEN_SYMBOL_MAXIMUM_LENGTH * 10))
    )

    assert token_information is not None
    assert token_information.base_token.symbol == "BONK"


def test_token_symbol_columns_share_the_maximum_length() -> None:
    token_symbol_columns = [
        TradingPosition.__table__.c.token_symbol,
        TradingTrade.__table__.c.token_symbol,
        TradingEvaluation.__table__.c.token_symbol,
        TradingShadowingProbe.__table__.c.token_symbol,
    ]

    assert [column.type.length for column in token_symbol_columns] == [TOKEN_SYMBOL_MAXIMUM_LENGTH] * 4
