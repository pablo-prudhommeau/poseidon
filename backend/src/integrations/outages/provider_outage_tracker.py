from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from typing import Callable, Generator, Optional, Protocol

from src.configuration.config import settings
from src.integrations.outages.external_provider_structures import ExternalProvider, ProviderOutage
from src.integrations.outages.provider_failure_helpers import is_provider_failure, mark_provider_failure
from src.integrations.outages.provider_outage_notification_service import (
    send_provider_outage_alert,
    send_provider_recovery_alert,
)
from src.integrations.outages.provider_outage_record_service import ProviderOutageRecordService
from src.logging.logger import get_application_logger

logger = get_application_logger(__name__)

PROVIDER_OUTAGE_PERSISTENCE_INTERVAL_SECONDS: float = 60.0


class ProviderOutageRecorder(Protocol):
    def load_open_outages(self) -> list[ProviderOutage]: ...

    def save_outage(self, outage: ProviderOutage) -> Optional[int]: ...

    def close_outage(self, outage: ProviderOutage, ended_at_epoch: float) -> int: ...


class ProviderOutageTracker:
    def __init__(
            self,
            recorder: ProviderOutageRecorder,
            send_outage: Callable[[ProviderOutage], None] = send_provider_outage_alert,
            send_recovery: Callable[[ProviderOutage, float, int], None] = send_provider_recovery_alert,
            clock: Callable[[], float] = time.time,
    ) -> None:
        self._recorder = recorder
        self._send_outage = send_outage
        self._send_recovery = send_recovery
        self._clock = clock
        self._state_lock = threading.Lock()
        self._effect_lock = threading.RLock()
        self._open_outages: dict[ExternalProvider, ProviderOutage] = {}

    def restore_open_outages(self) -> None:
        restored_outages = self._recorder.load_open_outages()
        with self._state_lock:
            for outage in restored_outages:
                self._open_outages[outage.provider] = outage
        if restored_outages:
            logger.info("[OUTAGES][TRACKER] Restored %d open provider outages", len(restored_outages))

    def record_failure(self, provider: ExternalProvider) -> None:
        current_epoch = self._clock()
        should_report = False
        with self._state_lock:
            outage = self._open_outages.get(provider)
            if outage is None:
                outage = ProviderOutage(
                    provider=provider,
                    started_at_epoch=current_epoch,
                    last_failure_at_epoch=current_epoch,
                )
                self._open_outages[provider] = outage
            outage.failed_call_count += 1
            outage.last_failure_at_epoch = current_epoch
            outage.first_success_after_failure_at_epoch = None
            if (
                    not outage.is_reported
                    and current_epoch - outage.started_at_epoch >= settings.PROVIDER_OUTAGE_GRACE_SECONDS
            ):
                outage.is_reported = True
                should_report = True
            should_persist = outage.is_reported and (
                    outage.last_persisted_at_epoch is None
                    or current_epoch - outage.last_persisted_at_epoch >= PROVIDER_OUTAGE_PERSISTENCE_INTERVAL_SECONDS
            )
            if should_persist:
                outage.last_persisted_at_epoch = current_epoch
            outage_snapshot = replace(outage)
        if should_persist:
            with self._effect_lock:
                outage_snapshot.record_id = outage.record_id
                outage.record_id = self._recorder.save_outage(outage_snapshot)
                if should_report:
                    self._send_outage(outage_snapshot)

    def record_success(self, provider: ExternalProvider) -> None:
        if provider not in self._open_outages:
            return
        current_epoch = self._clock()
        with self._state_lock:
            outage = self._open_outages.get(provider)
            if outage is None:
                return
            outage.successful_call_count += 1
            if outage.first_success_after_failure_at_epoch is None:
                outage.first_success_after_failure_at_epoch = current_epoch
            if current_epoch - outage.last_failure_at_epoch < settings.PROVIDER_OUTAGE_RECOVERY_SECONDS:
                return
            del self._open_outages[provider]
        if not outage.is_reported:
            return
        ended_at_epoch = outage.first_success_after_failure_at_epoch
        with self._effect_lock:
            long_outage_count = self._recorder.close_outage(outage, ended_at_epoch)
            self._send_recovery(outage, ended_at_epoch, long_outage_count)


provider_outage_tracker = ProviderOutageTracker(recorder=ProviderOutageRecordService())


@contextmanager
def observe_provider_call(provider: ExternalProvider) -> Generator[None, None, None]:
    try:
        yield
    except Exception as error:
        report_provider_failure(provider, error)
        raise
    provider_outage_tracker.record_success(provider)


def report_provider_failure(provider: ExternalProvider, error: Exception) -> None:
    if not is_provider_failure(error):
        return
    mark_provider_failure(error)
    provider_outage_tracker.record_failure(provider)
