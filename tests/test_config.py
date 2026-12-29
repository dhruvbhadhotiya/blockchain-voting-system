"""Tests for environment-based configuration and production safety checks."""
from __future__ import annotations

import os

import pytest

from config import ConfigurationError, load_settings

_STRONG_SECRET = "s" * 48


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    for name in (
        "APP_ENV",
        "FLASK_SECRET_KEY",
        "ADMIN_USERNAME",
        "ADMIN_PASSWORD",
        "SESSION_COOKIE_SECURE",
        "DATABASE_PATH",
        "BLOCKCHAIN_PATH",
    ):
        monkeypatch.delenv(name, raising=False)


def _set_production_env(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    values = {
        "APP_ENV": "production",
        "FLASK_SECRET_KEY": _STRONG_SECRET,
        "ADMIN_PASSWORD": "AdminStrongPass1!",
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def test_defaults_are_read_at_call_time(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "db.sqlite"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "chain.json"))
    settings = load_settings(env_file=None)
    assert settings.environment == "development"
    assert settings.database_path == tmp_path / "db.sqlite"
    assert settings.blockchain_path == tmp_path / "chain.json"
    assert settings.session_cookie_secure is False


def test_development_never_uses_hardcoded_secrets(monkeypatch: pytest.MonkeyPatch):
    first = load_settings(env_file=None)
    second = load_settings(env_file=None)
    assert first.secret_key and first.secret_key != "dev-secret-key"
    assert first.secret_key != second.secret_key
    assert first.admin_password not in {"adminpass", "password", ""}
    assert first.admin_password != second.admin_password
    assert not hasattr(first, "officer_password")


def test_development_honours_explicit_values(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLASK_SECRET_KEY", "explicit-dev-key")
    monkeypatch.setenv("ADMIN_PASSWORD", "explicit-admin-pw")
    settings = load_settings(env_file=None)
    assert settings.secret_key == "explicit-dev-key"
    assert settings.admin_password == "explicit-admin-pw"


def test_production_accepts_strong_config(monkeypatch: pytest.MonkeyPatch):
    _set_production_env(monkeypatch)
    settings = load_settings(env_file=None)
    assert settings.is_production is True
    assert settings.session_cookie_secure is True
    assert settings.secret_key == _STRONG_SECRET


def test_production_rejects_missing_secret(monkeypatch: pytest.MonkeyPatch):
    _set_production_env(monkeypatch)
    monkeypatch.delenv("FLASK_SECRET_KEY")
    with pytest.raises(ConfigurationError, match="FLASK_SECRET_KEY"):
        load_settings(env_file=None)


@pytest.mark.parametrize(
    "placeholder",
    ["dev-secret-key", "test-secret", "change-me", "secret", "short"],
)
def test_production_rejects_placeholder_or_short_secret(
    monkeypatch: pytest.MonkeyPatch, placeholder: str
):
    _set_production_env(monkeypatch, FLASK_SECRET_KEY=placeholder)
    with pytest.raises(ConfigurationError, match="FLASK_SECRET_KEY"):
        load_settings(env_file=None)


@pytest.mark.parametrize(
    "placeholder",
    ["adminpass", "password", "officerpass", "short"],
)
def test_production_rejects_weak_or_placeholder_admin_password(
    monkeypatch: pytest.MonkeyPatch, placeholder: str
):
    _set_production_env(monkeypatch, ADMIN_PASSWORD=placeholder)
    with pytest.raises(ConfigurationError, match="ADMIN_PASSWORD"):
        load_settings(env_file=None)


def test_production_requires_explicit_passwords(monkeypatch: pytest.MonkeyPatch):
    _set_production_env(monkeypatch)
    monkeypatch.delenv("ADMIN_PASSWORD")
    with pytest.raises(ConfigurationError, match="ADMIN_PASSWORD"):
        load_settings(env_file=None)


def test_invalid_environment_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "staging")
    with pytest.raises(ConfigurationError, match="APP_ENV"):
        load_settings(env_file=None)


def test_dotenv_loader_does_not_override_existing_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path
):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "FLASK_SECRET_KEY=from-file\nADMIN_PASSWORD=file-admin-password\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FLASK_SECRET_KEY", "from-process")
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    try:
        settings = load_settings(env_file=env_file)
        assert settings.secret_key == "from-process"
        assert settings.admin_password == "file-admin-password"
    finally:
        # The loader writes to os.environ; restore it for other tests.
        os.environ.pop("ADMIN_PASSWORD", None)
