from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from src.core.aavesentinel.aave_sentinel_service import AaveSentinelService

MODULE = "src.core.aavesentinel.aave_sentinel_service"


def _run_sentinel(poll_mock: AsyncMock, cycle_count: int) -> tuple[MagicMock, AsyncMock]:
    snapshot = SimpleNamespace(health_factor=2.0)
    notification_service = MagicMock()
    notification_service.register_bot_commands = AsyncMock()
    notification_service.close = AsyncMock()
    sentinel_service = AaveSentinelService()
    evaluation_count = 0

    async def evaluate(position_snapshot: object) -> None:
        nonlocal evaluation_count
        evaluation_count += 1
        if evaluation_count == cycle_count:
            sentinel_service.is_running = False

    notification_service.evaluate_risk_and_notify = AsyncMock(side_effect=evaluate)
    build_mock = AsyncMock(return_value=snapshot)

    async def run() -> None:
        with (
            patch(f"{MODULE}.settings") as settings_mock,
            patch(f"{MODULE}.AaveSentinelNotificationService", return_value=notification_service),
            patch(
                f"{MODULE}.resolve_aave_sentinel_state_for_display",
                AsyncMock(return_value=SimpleNamespace(position_snapshot=snapshot)),
            ),
            patch(f"{MODULE}.build_aave_sentinel_position_payload", build_mock),
            patch(f"{MODULE}.aave_sentinel_state_cache"),
            patch(f"{MODULE}.cache_invalidator"),
            patch(f"{MODULE}.poll_transaction_fingerprint_and_invalidate_capital_flow_if_changed", poll_mock),
        ):
            settings_mock.AAVE_SENTINEL_ENABLED = True
            settings_mock.AAVE_SENTINEL_REPORTING_INTERVAL_SECONDS = -1
            settings_mock.TELEGRAM_POLL_INTERVAL_SECONDS = 0.01
            await asyncio.wait_for(sentinel_service.start(), timeout=5)
            await sentinel_service.stop()

    asyncio.run(run())
    return notification_service.evaluate_risk_and_notify, build_mock


def test_position_is_checked_every_cycle_while_routescan_fails() -> None:
    poll_mock = AsyncMock(side_effect=httpx.ReadTimeout("routescan down"))
    evaluate_mock, build_mock = _run_sentinel(poll_mock, cycle_count=3)
    assert evaluate_mock.await_count == 3
    assert build_mock.await_count == 3
    assert poll_mock.await_count >= 2


def test_position_is_checked_while_routescan_hangs() -> None:
    async def hang() -> bool:
        await asyncio.sleep(60)
        return False

    poll_mock = AsyncMock(side_effect=hang)
    evaluate_mock, _ = _run_sentinel(poll_mock, cycle_count=3)
    assert evaluate_mock.await_count == 3
    assert poll_mock.await_count == 1
