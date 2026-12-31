from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from typing import Optional
from unittest.mock import MagicMock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.core.structures.structures import BlockchainNetwork
from src.integrations.blockchain import blockchain_rpc_registry
from src.integrations.outages import provider_outage_notification_service, provider_outage_tracker
from src.integrations.outages.external_provider_structures import (
    EXTERNAL_PROVIDER_LABELS,
    EXTERNAL_PROVIDER_OUTAGE_EFFECTS,
    RPC_PROVIDER_BY_BLOCKCHAIN_NETWORK,
    ExternalProvider,
    ProviderOutage,
)
from src.integrations.outages.provider_failure_helpers import is_provider_failure, is_provider_failure_log_record
from src.integrations.outages.provider_outage_tracker import ProviderOutageTracker, observe_provider_call
from src.logging import incident_forwarding_service
from src.persistence.dao.provider_outage_dao import ProviderOutageDao
from src.persistence.models import ProviderOutageRecord

PROVIDER = ExternalProvider.ROUTESCAN


class FakeRecorder:
    def __init__(self, long_outage_count: int = 0) -> None:
        self.long_outage_count = long_outage_count
        self.open_outages: list[ProviderOutage] = []

    def load_open_outages(self) -> list[ProviderOutage]:
        return self.open_outages

    def save_outage(self, outage: ProviderOutage) -> Optional[int]:
        return 1

    def close_outage(self, outage: ProviderOutage, ended_at_epoch: float) -> int:
        return self.long_outage_count


class Scenario:
    def __init__(self) -> None:
        self.now = 1_000_000.0
        self.outages: list[float] = []
        self.recoveries: list[tuple[float, float]] = []
        self.recorder = FakeRecorder()
        self.tracker = ProviderOutageTracker(
            recorder=self.recorder,
            send_outage=lambda outage: self.outages.append(self.now),
            send_recovery=lambda outage, ended_at, count: self.recoveries.append((outage.started_at_epoch, ended_at)),
            clock=lambda: self.now,
        )

    def play(self, minute: float, succeeds: bool) -> None:
        self.now = 1_000_000.0 + minute * 60
        if succeeds:
            self.tracker.record_success(PROVIDER)
        else:
            self.tracker.record_failure(PROVIDER)


def _build_log_record(error: BaseException) -> logging.LogRecord:
    return logging.LogRecord("poseidon.test", logging.ERROR, "", 0, "Failed: %s", (error,), None)


def test_short_outage_is_silent() -> None:
    scenario = Scenario()
    for minute in range(10):
        scenario.play(minute, succeeds=False)
    for minute in range(10, 20):
        scenario.play(minute, succeeds=True)
    assert scenario.outages == []
    assert scenario.recoveries == []


def test_long_outage_sends_one_message_then_one_recovery() -> None:
    scenario = Scenario()
    for minute in range(40):
        scenario.play(minute, succeeds=False)
    for minute in range(40, 60):
        scenario.play(minute, succeeds=True)
    assert scenario.outages == [1_000_000.0 + 600]
    assert scenario.recoveries == [(1_000_000.0, 1_000_000.0 + 40 * 60)]


def test_intermittent_outage_is_reported() -> None:
    scenario = Scenario()
    for minute in range(12):
        scenario.play(minute, succeeds=minute % 3 != 0)
        scenario.play(minute + 0.5, succeeds=True)
    scenario.play(12, succeeds=False)
    assert len(scenario.outages) == 1


def test_isolated_failures_never_add_up() -> None:
    scenario = Scenario()
    for minute in range(0, 120, 6):
        scenario.play(minute, succeeds=False)
        scenario.play(minute + 5.5, succeeds=True)
    assert scenario.outages == []


def test_reported_outage_survives_a_restart() -> None:
    scenario = Scenario()
    scenario.recorder.open_outages = [
        ProviderOutage(PROVIDER, 1_000_000.0, 1_000_000.0 + 1200, 20, 0, is_reported=True, record_id=7),
    ]
    scenario.tracker.restore_open_outages()
    scenario.play(21, succeeds=False)
    scenario.play(22, succeeds=True)
    scenario.play(27, succeeds=True)
    assert scenario.outages == []
    assert scenario.recoveries == [(1_000_000.0, 1_000_000.0 + 22 * 60)]


@pytest.mark.parametrize("status_code,expected", [(400, False), (404, False), (409, True), (429, True), (500, True), (502, True)])
def test_status_classification(status_code: int, expected: bool) -> None:
    request = httpx.Request("GET", "https://example.org")
    error = httpx.HTTPStatusError("failure", request=request, response=httpx.Response(status_code, request=request))
    assert is_provider_failure(error) is expected


def test_only_observed_provider_failures_are_kept_from_telegram() -> None:
    with patch.object(provider_outage_tracker, "provider_outage_tracker") as tracker_mock:
        with pytest.raises(httpx.ReadTimeout) as observed_failure:
            with observe_provider_call(PROVIDER):
                raise httpx.ReadTimeout("slow")
        with pytest.raises(KeyError) as code_error:
            with observe_provider_call(PROVIDER):
                raise KeyError("result")
    tracker_mock.record_failure.assert_called_once_with(PROVIDER)
    tracker_mock.record_success.assert_not_called()
    wrapped_failure = RuntimeError("wrapped")
    wrapped_failure.__cause__ = observed_failure.value
    error_raised_while_handling = AttributeError("bug")
    error_raised_while_handling.__context__ = observed_failure.value
    assert is_provider_failure_log_record(_build_log_record(observed_failure.value))
    assert is_provider_failure_log_record(_build_log_record(wrapped_failure))
    assert not is_provider_failure_log_record(_build_log_record(httpx.ReadTimeout("not observed")))
    assert not is_provider_failure_log_record(_build_log_record(code_error.value))
    assert not is_provider_failure_log_record(_build_log_record(error_raised_while_handling))


@patch("src.logging.incident_forwarding_service.forward_incident_to_telegram")
def test_forwarding_drops_provider_failure_and_keeps_code_error(forward_mock: MagicMock) -> None:
    with patch.object(provider_outage_tracker, "provider_outage_tracker"):
        try:
            with observe_provider_call(PROVIDER):
                raise httpx.ConnectError("down")
        except httpx.ConnectError:
            provider_record = logging.LogRecord("poseidon.test", logging.ERROR, "", 0, "Failed", (), sys.exc_info())
    incident_forwarding_service.forward_log_record_to_telegram(provider_record)
    forward_mock.assert_not_called()
    incident_forwarding_service.forward_log_record_to_telegram(_build_log_record(KeyError("bug")))
    forward_mock.assert_called_once()


def test_transaction_broadcast_failures_are_not_observed() -> None:
    with patch.object(provider_outage_tracker, "provider_outage_tracker") as tracker_mock:
        with pytest.raises(ConnectionError) as broadcast_failure:
            with blockchain_rpc_registry._observe_rpc_request(BlockchainNetwork.AVALANCHE, "eth_sendRawTransaction"):
                raise ConnectionError("down")
    tracker_mock.record_failure.assert_not_called()
    assert not is_provider_failure_log_record(_build_log_record(broadcast_failure.value))


def test_recovery_message_names_a_repeated_long_outage() -> None:
    outage = ProviderOutage(ExternalProvider.DEXSCREENER, 1_000_000.0, 1_003_000.0, 30, 2, is_reported=True)
    with patch.object(provider_outage_notification_service, "send_alert") as send_alert_mock:
        provider_outage_notification_service.send_provider_recovery_alert(outage, 1_003_600.0, 1)
        provider_outage_notification_service.send_provider_recovery_alert(outage, 1_003_600.0, 2)
        provider_outage_notification_service.send_provider_recovery_alert(outage, 1_001_200.0, 2)
    bodies = [call.kwargs["body"] for call in send_alert_mock.call_args_list]
    assert "remettre en cause" not in bodies[0]
    assert "panne n° 2 d'au moins 1 h en 30 jours" in bodies[1]
    assert "remettre en cause" not in bodies[2]


def test_messages_can_be_switched_off() -> None:
    outage = ProviderOutage(PROVIDER, 1_000_000.0, 1_000_600.0, 11, 0, is_reported=True)
    with (
        patch.object(provider_outage_notification_service, "send_alert") as send_alert_mock,
        patch.object(provider_outage_notification_service, "settings") as settings_mock,
    ):
        settings_mock.PROVIDER_OUTAGE_NOTIFICATIONS_ENABLED = False
        provider_outage_notification_service.send_provider_outage_alert(outage)
    send_alert_mock.assert_not_called()


def test_every_provider_has_its_words() -> None:
    assert set(EXTERNAL_PROVIDER_LABELS) == set(ExternalProvider)
    assert set(EXTERNAL_PROVIDER_OUTAGE_EFFECTS) == set(ExternalProvider)
    assert set(RPC_PROVIDER_BY_BLOCKCHAIN_NETWORK) == set(blockchain_rpc_registry.FREE_RPC_ENDPOINTS)


def test_outage_record_is_saved_updated_and_closed() -> None:
    database_engine = create_engine("sqlite://")
    ProviderOutageRecord.__table__.create(database_engine)
    started_at = datetime(2026, 12, 9, 20, 17, tzinfo=timezone.utc)
    ended_at = datetime(2026, 12, 9, 21, 20, tzinfo=timezone.utc)
    with Session(database_engine) as database_session:
        outage_dao = ProviderOutageDao(database_session)
        record_id = outage_dao.save_outage(None, "DEXSCREENER", started_at, started_at, None, 10, 0)
        assert [record.id for record in outage_dao.retrieve_open_outages()] == [record_id]
        assert outage_dao.save_outage(record_id, "DEXSCREENER", started_at, ended_at, ended_at, 90, 4) == record_id
        assert outage_dao.retrieve_open_outages() == []
        assert len(outage_dao.retrieve_outages_ended_since("DEXSCREENER", started_at)) == 1
        assert outage_dao.retrieve_outages_ended_since("ROUTESCAN", started_at) == []
