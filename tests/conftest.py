"""Pytest fixtures for isolated in-memory ZoneSense application testing."""

from __future__ import annotations

import pytest

from zonesense.app import create_app


@pytest.fixture()
def app(tmp_path):
    db_file = tmp_path / "test_zonesense.db"
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "DATABASE_URL": f"sqlite:///{db_file.as_posix()}",
            "SENSOR_GATEWAY_KEY": "test-gateway-key",
            "ENABLE_SIMULATOR": False,
            "SEED_INITIAL_DATA": True,
        }
    )
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def login_as(client, username: str, password: str) -> str:
    res = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert res.status_code == 200
    return res.get_json()["token"]
