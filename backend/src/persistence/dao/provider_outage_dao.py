from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.persistence.models import ProviderOutageRecord


class ProviderOutageDao:
    def __init__(self, database_session: Session) -> None:
        self.database_session = database_session

    def retrieve_open_outages(self) -> list[ProviderOutageRecord]:
        database_query = (
            select(ProviderOutageRecord)
            .where(ProviderOutageRecord.ended_at.is_(None))
            .order_by(ProviderOutageRecord.started_at)
        )
        return list(self.database_session.execute(database_query).scalars().all())

    def retrieve_outages_ended_since(self, provider: str, ended_since: datetime) -> list[ProviderOutageRecord]:
        database_query = (
            select(ProviderOutageRecord)
            .where(ProviderOutageRecord.provider == provider)
            .where(ProviderOutageRecord.ended_at >= ended_since)
        )
        return list(self.database_session.execute(database_query).scalars().all())

    def save_outage(
            self,
            record_id: Optional[int],
            provider: str,
            started_at: datetime,
            last_failure_at: datetime,
            ended_at: Optional[datetime],
            failed_call_count: int,
            successful_call_count: int,
    ) -> int:
        record = self.database_session.get(ProviderOutageRecord, record_id) if record_id is not None else None
        if record is None:
            record = ProviderOutageRecord(provider=provider, started_at=started_at)
            self.database_session.add(record)
        record.last_failure_at = last_failure_at
        record.ended_at = ended_at
        record.failed_call_count = failed_call_count
        record.successful_call_count = successful_call_count
        self.database_session.flush()
        return record.id
