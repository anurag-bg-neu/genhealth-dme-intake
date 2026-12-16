import socket

import pytest

from app.config import Settings


def test_empty_jwt_secret_gets_random_value():
    a = Settings(_env_file=None, jwt_secret="")
    b = Settings(_env_file=None, jwt_secret="")
    assert len(a.jwt_secret) >= 32
    assert a.jwt_secret != b.jwt_secret


def test_settings_ignore_env_file_when_disabled(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("JWT_SECRET=from-dotenv\nGEMINI_API_KEY=leaked\n")
    monkeypatch.chdir(tmp_path)
    s = Settings(_env_file=None)
    assert s.jwt_secret != "from-dotenv"
    assert s.gemini_api_key == ""


def test_settings_read_env_vars(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "some-model")
    assert Settings(_env_file=None).gemini_model == "some-model"


def test_network_is_blocked():
    with pytest.raises(RuntimeError):
        socket.create_connection(("example.com", 443))


def test_empty_gemini_model_in_env_file_uses_default(tmp_path):
    env_file = tmp_path / "template.env"
    env_file.write_text("GEMINI_API_KEY=k\nGEMINI_MODEL=\nJWT_SECRET=\n")
    s = Settings(_env_file=env_file)
    assert s.gemini_model == "gemini-3.1-flash-lite"
    assert s.gemini_api_key == "k"


def test_empty_gemini_model_env_var_uses_default(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "")
    assert Settings(_env_file=None).gemini_model == "gemini-3.1-flash-lite"
