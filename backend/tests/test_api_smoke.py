from __future__ import annotations

from src.api.app import create_app
from src.api.http.http_api import get_health_status
from src.configuration.config import settings


class _HealthySession:
    def execute(self, statement) -> None:
        self.statement = statement


class _FailingSession:
    def execute(self, statement) -> None:
        raise RuntimeError("database unavailable")


def test_create_app_registers_api_routes() -> None:
    application = create_app()
    route_paths = {route.path for route in application.router.routes}

    assert "/api/health" in route_paths
    assert "/api/status" in route_paths
    assert "/api/trading/analytics" in route_paths
    assert "/api/trading/positions" in route_paths
    assert "/api/trading/positions/{position_id}/close" in route_paths
    assert "/ws" in route_paths


def test_health_status_reports_ok_when_database_is_reachable() -> None:
    payload = get_health_status(database_session=_HealthySession())

    assert payload.status == "ok"
    assert payload.components.database.ok is True


def test_health_status_reports_degraded_when_database_is_unreachable() -> None:
    payload = get_health_status(database_session=_FailingSession())

    assert payload.status == "degraded"
    assert payload.components.database.ok is False


def test_health_status_reports_the_release_version_of_the_image(monkeypatch) -> None:
    monkeypatch.setattr(settings, "POSEIDON_VERSION", "1.0.0")

    payload = get_health_status(database_session=_HealthySession())

    assert payload.version == "1.0.0"


def test_openapi_document_announces_the_release_version_of_the_image(monkeypatch) -> None:
    monkeypatch.setattr(settings, "POSEIDON_VERSION", "1.0.0")

    application = create_app()

    assert application.openapi()["info"]["version"] == "1.0.0"
