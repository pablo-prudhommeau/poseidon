from __future__ import annotations

from datetime import timedelta
from typing import Optional

from src.configuration.config import settings
from src.core.utils.date_utils import convert_epoch_to_local_datetime
from src.integrations.outages.external_provider_structures import ExternalProvider, ProviderOutage
from src.logging.logger import get_application_logger

logger = get_application_logger(__name__)


class ProviderOutageRecordService:
    def load_open_outages(self) -> list[ProviderOutage]:
        from src.persistence.dao.provider_outage_dao import ProviderOutageDao
        from src.persistence.database_session_manager import get_database_session

        try:
            with get_database_session() as database_session:
                return [
                    ProviderOutage(
                        provider=ExternalProvider(record.provider),
                        started_at_epoch=record.started_at.timestamp(),
                        last_failure_at_epoch=record.last_failure_at.timestamp(),
                        failed_call_count=record.failed_call_count,
                        successful_call_count=record.successful_call_count,
                        is_reported=True,
                        record_id=record.id,
                    )
                    for record in ProviderOutageDao(database_session).retrieve_open_outages()
                ]
        except Exception as error:
            logger.exception("[OUTAGES][RECORD] Open provider outages could not be loaded: %s", error)
            return []

    def save_outage(self, outage: ProviderOutage) -> Optional[int]:
        from src.persistence.dao.provider_outage_dao import ProviderOutageDao
        from src.persistence.database_session_manager import get_database_session

        try:
            with get_database_session() as database_session:
                return ProviderOutageDao(database_session).save_outage(
                    record_id=outage.record_id,
                    provider=outage.provider.value,
                    started_at=convert_epoch_to_local_datetime(outage.started_at_epoch),
                    last_failure_at=convert_epoch_to_local_datetime(outage.last_failure_at_epoch),
                    ended_at=None,
                    failed_call_count=outage.failed_call_count,
                    successful_call_count=outage.successful_call_count,
                )
        except Exception as error:
            logger.exception("[OUTAGES][RECORD] Provider outage could not be saved: %s", error)
            return outage.record_id

    def close_outage(self, outage: ProviderOutage, ended_at_epoch: float) -> int:
        from src.persistence.dao.provider_outage_dao import ProviderOutageDao
        from src.persistence.database_session_manager import get_database_session

        ended_at = convert_epoch_to_local_datetime(ended_at_epoch)
        try:
            with get_database_session() as database_session:
                provider_outage_dao = ProviderOutageDao(database_session)
                provider_outage_dao.save_outage(
                    record_id=outage.record_id,
                    provider=outage.provider.value,
                    started_at=convert_epoch_to_local_datetime(outage.started_at_epoch),
                    last_failure_at=convert_epoch_to_local_datetime(outage.last_failure_at_epoch),
                    ended_at=ended_at,
                    failed_call_count=outage.failed_call_count,
                    successful_call_count=outage.successful_call_count,
                )
                ended_outages = provider_outage_dao.retrieve_outages_ended_since(
                    provider=outage.provider.value,
                    ended_since=ended_at - timedelta(days=settings.PROVIDER_OUTAGE_REPEAT_WINDOW_DAYS),
                )
                return sum(
                    (record.ended_at - record.started_at).total_seconds() >= settings.PROVIDER_OUTAGE_LONG_SECONDS
                    for record in ended_outages
                )
        except Exception as error:
            logger.exception("[OUTAGES][RECORD] Provider outage could not be closed: %s", error)
            return 0
