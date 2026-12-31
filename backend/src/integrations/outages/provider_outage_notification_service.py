from __future__ import annotations

from src.configuration.config import settings
from src.core.utils.date_utils import convert_epoch_to_local_datetime
from src.integrations.outages.external_provider_structures import (
    EXTERNAL_PROVIDER_LABELS,
    EXTERNAL_PROVIDER_OUTAGE_EFFECTS,
    ProviderOutage,
)
from src.integrations.telegram.telegram_client import send_alert
from src.logging.logger import get_application_logger

logger = get_application_logger(__name__)


def send_provider_outage_alert(outage: ProviderOutage) -> None:
    provider_label = EXTERNAL_PROVIDER_LABELS[outage.provider]
    total_call_count = outage.failed_call_count + outage.successful_call_count
    body = (
        f"Depuis {_format_moment(outage.started_at_epoch)}, "
        f"{outage.failed_call_count} appels sur {total_call_count} ont échoué.\n"
        f"{EXTERNAL_PROVIDER_OUTAGE_EFFECTS[outage.provider]}\n"
        "Un message te dira quand c'est reparti."
    )
    logger.warning("[OUTAGES][ALERT] Provider outage reported — provider=%s", outage.provider.value)
    _send(title=f"{provider_label} : en panne", body=body, emoji_indicator="⏳")


def send_provider_recovery_alert(outage: ProviderOutage, ended_at_epoch: float, long_outage_count: int) -> None:
    provider_label = EXTERNAL_PROVIDER_LABELS[outage.provider]
    duration_seconds = ended_at_epoch - outage.started_at_epoch
    body = (
        f"La panne a duré {_format_duration(duration_seconds)}, "
        f"de {_format_moment(outage.started_at_epoch)} à {_format_moment(ended_at_epoch)}."
    )
    if (
            duration_seconds >= settings.PROVIDER_OUTAGE_LONG_SECONDS
            and long_outage_count >= settings.PROVIDER_OUTAGE_REPEAT_COUNT
    ):
        body += (
            f"\nC'est sa panne n° {long_outage_count} d'au moins "
            f"{_format_duration(settings.PROVIDER_OUTAGE_LONG_SECONDS)} "
            f"en {settings.PROVIDER_OUTAGE_REPEAT_WINDOW_DAYS} jours : ce fournisseur est à remettre en cause."
        )
    logger.warning(
        "[OUTAGES][ALERT] Provider recovery reported — provider=%s duration_seconds=%d long_outage_count=%d",
        outage.provider.value,
        duration_seconds,
        long_outage_count,
    )
    _send(title=f"{provider_label} : reparti", body=body, emoji_indicator="✅")


def _send(title: str, body: str, emoji_indicator: str) -> None:
    if not settings.PROVIDER_OUTAGE_NOTIFICATIONS_ENABLED:
        return
    try:
        send_alert(title=title, body=body, emoji_indicator=emoji_indicator)
    except Exception as error:
        logger.exception("[OUTAGES][ALERT] Provider outage message could not be sent: %s", error)


def _format_moment(epoch_timestamp: float) -> str:
    return convert_epoch_to_local_datetime(epoch_timestamp).strftime("%H:%M le %d/%m")


def _format_duration(duration_seconds: float) -> str:
    total_minutes = max(1, round(duration_seconds / 60))
    if total_minutes < 60:
        return f"{total_minutes} min"
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours} h" if minutes == 0 else f"{hours} h {minutes:02d}"
