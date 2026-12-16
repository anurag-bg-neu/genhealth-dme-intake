"""Test isolation: no `.env`, no network, a fresh in-memory DB per test."""

import socket

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.factory import create_app

ENV_VARS = ("GEMINI_API_KEY", "GEMINI_MODEL", "JWT_SECRET", "DATABASE_URL")


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def guard(*_args, **_kwargs):
        raise RuntimeError("Tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        jwt_secret="test-secret-not-for-production-0123456789",
        database_url="sqlite://",
        gemini_api_key="",
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def register_and_login(client: TestClient, email: str, password: str = "correct-horse") -> dict:
    r = client.post("/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    r = client.post("/auth/token", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def alice(client) -> dict:
    return register_and_login(client, "alice@example.com")


@pytest.fixture
def bob(client) -> dict:
    return register_and_login(client, "bob@example.com")
