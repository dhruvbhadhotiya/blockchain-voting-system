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
        "DEMO_ACCOUNTS",
        "SESSION_COOKIE_SECURE",
        "DATABASE_PATH",
        "BLOCKCHAIN_PATH",
        "NETWORK_ID",
        "NODE_DATA_DIR",
        "PEERS",
        "NETWORK_TOKEN",
        "NODE_URL",
        "MINER_ENABLED",
        "MINING_DIFFICULTY",
        "SYNC_INTERVAL_SECONDS",
        "MINING_INTERVAL_SECONDS",
        "MEMPOOL_MAX_SIZE",
        "MEMPOOL_TTL_SECONDS",
        "MAX_TX_PER_BLOCK",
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


def test_demo_accounts_enabled_by_default_outside_production(
    monkeypatch: pytest.MonkeyPatch,
):
    assert load_settings(env_file=None).demo_accounts_enabled is True
    monkeypatch.setenv("APP_ENV", "testing")
    assert load_settings(env_file=None).demo_accounts_enabled is True
    monkeypatch.setenv("DEMO_ACCOUNTS", "false")
    assert load_settings(env_file=None).demo_accounts_enabled is False


def test_demo_accounts_never_enabled_in_production(monkeypatch: pytest.MonkeyPatch):
    _set_production_env(monkeypatch, DEMO_ACCOUNTS="true")
    assert load_settings(env_file=None).demo_accounts_enabled is False


def test_node_settings_defaults_and_ephemeral_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path
):
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "data" / "blockchain.json"))
    first = load_settings(env_file=None)
    second = load_settings(env_file=None)
    assert first.network_id == "voting-network"
    assert first.node_data_dir == tmp_path / "data"
    assert first.peers == ()
    assert first.network_token
    assert first.network_token != second.network_token
    assert first.node_url == ""
    assert first.miner_enabled is False
    assert first.mining_difficulty == 2
    assert first.sync_interval_seconds == 10.0
    assert first.mining_interval_seconds == 1.0
    assert first.mempool_max_size == 500
    assert first.mempool_ttl_seconds == 600.0
    assert first.max_tx_per_block == 200


def test_node_settings_honour_explicit_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path
):
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "legacy.json"))
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / "node-data"))
    monkeypatch.setenv("NETWORK_ID", "my-network")
    monkeypatch.setenv("NETWORK_TOKEN", "shared-secret-token")
    monkeypatch.setenv(
        "PEERS",
        "http://127.0.0.1:5001/, http://127.0.0.1:5002, http://127.0.0.1:5001",
    )
    monkeypatch.setenv("NODE_URL", "http://127.0.0.1:5000/")
    monkeypatch.setenv("MINER_ENABLED", "true")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    monkeypatch.setenv("SYNC_INTERVAL_SECONDS", "2.5")
    monkeypatch.setenv("MINING_INTERVAL_SECONDS", "0.5")
    monkeypatch.setenv("MEMPOOL_MAX_SIZE", "10")
    monkeypatch.setenv("MEMPOOL_TTL_SECONDS", "30")
    monkeypatch.setenv("MAX_TX_PER_BLOCK", "5")
    settings = load_settings(env_file=None)
    assert settings.node_data_dir == tmp_path / "node-data"
    assert settings.network_id == "my-network"
    assert settings.network_token == "shared-secret-token"
    assert settings.peers == (
        "http://127.0.0.1:5001",
        "http://127.0.0.1:5002",
    )
    assert settings.node_url == "http://127.0.0.1:5000"
    assert settings.miner_enabled is True
    assert settings.mining_difficulty == 0
    assert settings.sync_interval_seconds == 2.5
    assert settings.mining_interval_seconds == 0.5
    assert settings.mempool_max_size == 10
    assert settings.mempool_ttl_seconds == 30.0
    assert settings.max_tx_per_block == 5


@pytest.mark.parametrize(
    ("name", "value", "match"),
    [
        ("PEERS", "ftp://127.0.0.1:5001", "PEERS"),
        ("MINING_DIFFICULTY", "-1", "MINING_DIFFICULTY"),
        ("NETWORK_ID", "   ", "NETWORK_ID"),
        ("MEMPOOL_MAX_SIZE", "0", "MEMPOOL_MAX_SIZE"),
        ("MEMPOOL_TTL_SECONDS", "0", "MEMPOOL_TTL_SECONDS"),
        ("MAX_TX_PER_BLOCK", "0", "MAX_TX_PER_BLOCK"),
        ("SYNC_INTERVAL_SECONDS", "0", "SYNC_INTERVAL_SECONDS"),
        ("MINING_INTERVAL_SECONDS", "-1", "MINING_INTERVAL_SECONDS"),
        ("MINING_DIFFICULTY", "abc", "MINING_DIFFICULTY"),
    ],
)
def test_invalid_node_settings_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, match: str
):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError, match=match):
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
