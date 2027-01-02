"""Tests for development/testing-only demo accounts and login helpers."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app import create_app
from blockchain.crypto import private_key_to_address
from demo_accounts import DEMO_ACCOUNTS


def _configure_demo_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    environment: str = "testing",
    demo_accounts: str | None = "true",
) -> None:
    monkeypatch.setenv("APP_ENV", environment)
    if demo_accounts is None:
        monkeypatch.delenv("DEMO_ACCOUNTS", raising=False)
    else:
        monkeypatch.setenv("DEMO_ACCOUNTS", demo_accounts)
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / f"demo-{uuid.uuid4().hex}.db"))
    monkeypatch.setenv(
        "BLOCKCHAIN_PATH", str(tmp_path / f"demo-chain-{uuid.uuid4().hex}.json")
    )
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / f"demo-node-{uuid.uuid4().hex}"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("NETWORK_TOKEN", "demo-test-token")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    monkeypatch.setenv("ENABLE_RATE_LIMITING", "false")


def test_demo_accounts_seed_and_login_for_all_roles(monkeypatch, tmp_path):
    _configure_demo_env(monkeypatch, tmp_path)
    app = create_app()
    app.config.update(TESTING=True)
    assert app.config["DEMO_ACCOUNTS_ENABLED"] is True

    admin = DEMO_ACCOUNTS["admin"]
    admin_client = app.test_client()
    response = admin_client.post(
        "/admin/login",
        json={"username": admin["username"], "password": admin["password"]},
    )
    assert response.status_code == 200
    assert admin_client.get("/admin/portal").status_code == 200

    officer_account = DEMO_ACCOUNTS["officers"][0]
    officer_client = app.test_client()
    response = officer_client.post(
        "/officer/login",
        json={
            "username": officer_account["username"],
            "password": officer_account["password"],
        },
    )
    assert response.status_code == 200
    assert officer_client.get("/officer/dashboard").status_code == 200

    with app.app_context():
        node = app.config["NODE"]
        officer = app.config["OFFICER_MANAGER"].database.get_officer_by_username(
            officer_account["username"]
        )
        assert officer is not None
        assert officer.wallet_address in node.ledger_state().officers

    for voter_account in DEMO_ACCOUNTS["voters"]:
        voter_client = app.test_client()
        response = voter_client.post(
            "/registration/login",
            json={
                "registration_id": voter_account["registration_id"],
                "password": voter_account["password"],
                "private_key": voter_account["private_key"],
            },
        )
        assert response.status_code == 200
        session = voter_client.get("/voting/session").get_json()
        assert session["authenticated"] is True
        assert session["user"] == voter_account["registration_id"]

        with app.app_context():
            node = app.config["NODE"]
            assert (
                node.ledger_state().voters[voter_account["registration_id"]]
                == private_key_to_address(voter_account["private_key"])
            )

    login_page = app.test_client().get("/registration/login").get_data(as_text=True)
    assert "demo-accounts-data" in login_page
    assert admin["username"] in login_page
    assert admin["password"] in login_page
    assert "VOTER-DEMO-0001" in login_page
    assert DEMO_ACCOUNTS["voters"][0]["private_key"] in login_page


def test_demo_accounts_enabled_by_default_in_development(monkeypatch, tmp_path):
    _configure_demo_env(monkeypatch, tmp_path, environment="development", demo_accounts=None)
    app = create_app()
    app.config.update(TESTING=True)
    assert app.config["DEMO_ACCOUNTS_ENABLED"] is True
    admin = DEMO_ACCOUNTS["admin"]
    response = app.test_client().post(
        "/admin/login",
        json={"username": admin["username"], "password": admin["password"]},
    )
    assert response.status_code == 200


def test_demo_seeding_is_idempotent_across_restarts(monkeypatch, tmp_path):
    db_path = tmp_path / "demo-restart.db"
    chain_path = tmp_path / "demo-restart.json"
    node_dir = tmp_path / "demo-restart-node"
    _configure_demo_env(monkeypatch, tmp_path)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(chain_path))
    monkeypatch.setenv("NODE_DATA_DIR", str(node_dir))

    first_app = create_app()
    with first_app.app_context():
        node = first_app.config["NODE"]
        db = first_app.config["DATABASE_MANAGER"]
        first_snapshot = (
            len(node.chain.blocks),
            node.chain.height,
            node.chain.tip_hash,
            len(db.list_users()),
            len(db.list_officers()),
        )

    second_app = create_app()
    with second_app.app_context():
        node = second_app.config["NODE"]
        db = second_app.config["DATABASE_MANAGER"]
        second_snapshot = (
            len(node.chain.blocks),
            node.chain.height,
            node.chain.tip_hash,
            len(db.list_users()),
            len(db.list_officers()),
        )

    assert second_snapshot == first_snapshot
    assert second_snapshot[4] == len(DEMO_ACCOUNTS["officers"])
    assert second_snapshot[3] == len(DEMO_ACCOUNTS["voters"])


def test_demo_accounts_disabled_in_development_when_flag_off(monkeypatch, tmp_path):
    _configure_demo_env(monkeypatch, tmp_path, environment="development", demo_accounts="false")
    app = create_app()
    app.config.update(TESTING=True)
    assert app.config["DEMO_ACCOUNTS_ENABLED"] is False

    client = app.test_client()
    assert client.post(
        "/admin/login",
        json={
            "username": DEMO_ACCOUNTS["admin"]["username"],
            "password": DEMO_ACCOUNTS["admin"]["password"],
        },
    ).status_code == 401

    officer = DEMO_ACCOUNTS["officers"][0]
    assert client.post(
        "/officer/login",
        json={"username": officer["username"], "password": officer["password"]},
    ).status_code == 401

    voter = DEMO_ACCOUNTS["voters"][0]
    assert client.post(
        "/registration/login",
        json={
            "registration_id": voter["registration_id"],
            "password": voter["password"],
            "private_key": voter["private_key"],
        },
    ).status_code == 401

    login_page = client.get("/registration/login").get_data(as_text=True)
    assert "demo-accounts-data" not in login_page

    configured_admin = client.post(
        "/admin/login",
        json={
            "username": app.config["ADMIN_USERNAME"],
            "password": app.config["ADMIN_PASSWORD"],
        },
    )
    assert configured_admin.status_code == 200


def test_demo_accounts_never_enabled_in_production(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEMO_ACCOUNTS", "true")
    monkeypatch.setenv("FLASK_SECRET_KEY", "s" * 48)
    monkeypatch.setenv("ADMIN_PASSWORD", "AdminStrongPass1!")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "prod.db"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "prod-chain.json"))
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / "prod-node"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("NETWORK_TOKEN", "prod-test-token")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    monkeypatch.setenv("ENABLE_RATE_LIMITING", "false")

    app = create_app()
    app.config.update(TESTING=True)
    assert app.config["DEMO_ACCOUNTS_ENABLED"] is False

    client = app.test_client()
    assert client.post(
        "/admin/login",
        json={
            "username": DEMO_ACCOUNTS["admin"]["username"],
            "password": DEMO_ACCOUNTS["admin"]["password"],
        },
    ).status_code == 401

    officer = DEMO_ACCOUNTS["officers"][0]
    assert client.post(
        "/officer/login",
        json={"username": officer["username"], "password": officer["password"]},
    ).status_code == 401

    login_page = client.get("/registration/login").get_data(as_text=True)
    assert "demo-accounts-data" not in login_page
    assert DEMO_ACCOUNTS["admin"]["password"] not in login_page

    with app.app_context():
        assert app.config["DATABASE_MANAGER"].count_users() == 0
        assert app.config["DATABASE_MANAGER"].count_officers() == 0
