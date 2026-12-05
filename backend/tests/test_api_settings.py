import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.overview_config import OverviewSettings
from app.main import create_app
from app.models import AppSetting
from app.services.app_settings import effective_settings


@pytest.fixture
def app(tmp_path):
    return create_app(
        Settings.from_root(tmp_path),
        start_background_worker=False,
        overview_settings=OverviewSettings(backend="off"),
    )


def test_saving_a_complete_configuration_enables_the_feature(app):
    with TestClient(app) as client:
        response = client.put(
            "/api/overview/config",
            json={
                "api_base": "https://api.example.com/v1",
                "api_key": "sk-secret-9876",
                "model": "some-model",
                "reasoning_effort": "low",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is True
    assert payload["backend"] == "api"
    assert payload["source"] == "ui"
    assert payload["provider_label"] == "api.example.com"


def test_the_key_is_never_returned(app):
    with TestClient(app) as client:
        client.put(
            "/api/overview/config",
            json={"api_base": "https://api.example.com", "api_key": "sk-secret-9876", "model": "m"},
        )
        payload = client.get("/api/overview/config").json()

    assert "sk-secret-9876" not in str(payload)
    assert payload["api_key_set"] is True
    assert payload["api_key_hint"] == "…9876"


def test_saving_without_a_key_keeps_the_stored_one(app):
    with TestClient(app) as client:
        client.put(
            "/api/overview/config",
            json={"api_base": "https://api.example.com", "api_key": "sk-secret-9876", "model": "m"},
        )
        payload = client.put(
            "/api/overview/config",
            json={"api_base": "https://api.example.com", "api_key": "", "model": "m2"},
        ).json()

    assert payload["api_key_set"] is True
    assert payload["model"] == "m2"
    assert payload["enabled"] is True


def test_partial_configuration_stays_disabled(app):
    with TestClient(app) as client:
        payload = client.put(
            "/api/overview/config",
            json={"api_base": "https://api.example.com", "model": "m"},
        ).json()

    assert payload["enabled"] is False
    assert payload["backend"] == "off"
    assert "PAPERTRANS_OVERVIEW_API_KEY" in payload["missing"]


def test_clearing_the_key_disables_the_feature(app):
    with TestClient(app) as client:
        client.put(
            "/api/overview/config",
            json={"api_base": "https://api.example.com", "api_key": "sk-secret-9876", "model": "m"},
        )
        payload = client.put("/api/overview/config", json={"clear_api_key": True}).json()

    assert payload["enabled"] is False
    assert payload["api_key_set"] is False


def test_environment_values_apply_when_nothing_is_saved(tmp_path):
    env = OverviewSettings(
        backend="api",
        api_base="https://env.example.com",
        api_key="sk-env",
        model="env-model",
    )
    app = create_app(
        Settings.from_root(tmp_path),
        start_background_worker=False,
        overview_settings=env,
    )
    with TestClient(app) as client:
        payload = client.get("/api/overview/config").json()

    assert payload["enabled"] is True
    assert payload["source"] == "env"
    assert payload["api_base"] == "https://env.example.com"


def test_a_saved_field_overrides_only_that_field(tmp_path):
    env = OverviewSettings(
        backend="api",
        api_base="https://env.example.com",
        api_key="sk-env",
        model="env-model",
    )
    app = create_app(
        Settings.from_root(tmp_path),
        start_background_worker=False,
        overview_settings=env,
    )
    with TestClient(app) as client:
        payload = client.put("/api/overview/config", json={"model": "ui-model"}).json()

    assert payload["model"] == "ui-model"
    # The base and key still come from the environment.
    assert payload["api_base"] == "https://env.example.com"
    assert payload["api_key_hint"] == "…-env"
    assert payload["enabled"] is True


def test_test_endpoint_reports_a_bad_key_without_raising(app):
    with TestClient(app) as client:
        response = client.post(
            "/api/overview/config/test",
            json={"api_base": "http://127.0.0.1:9/v1", "api_key": "sk-x", "model": "m"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["latency_ms"] >= 0
    assert payload["message"]


def test_test_endpoint_requires_all_three_fields(app):
    with TestClient(app) as client:
        payload = client.post("/api/overview/config/test", json={}).json()

    assert payload["ok"] is False
    assert "都要有值" in payload["message"]


def test_overview_service_reads_the_saved_configuration(app):
    with TestClient(app) as client:
        client.put(
            "/api/overview/config",
            json={"api_base": "https://api.example.com/v1/", "api_key": "k", "model": "m"},
        )

    with app.state.session_factory() as session:
        saved = effective_settings(session, OverviewSettings(backend="off"))
        assert saved.api_base == "https://api.example.com/v1"
        assert saved.enabled is True
        assert session.get(AppSetting, "api_key").value == "k"
