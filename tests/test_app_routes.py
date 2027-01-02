"""Integration tests for Flask app routes (Phase 3)."""
from __future__ import annotations

import itertools
import os
import uuid
from string import ascii_uppercase
from datetime import date
from pathlib import Path
from typing import Any, Dict

import pytest

from app import create_app

_counter = itertools.count(1)


def _registration_payload() -> Dict[str, Any]:
    idx = next(_counter)
    unique_int = uuid.uuid4().int
    aadhaar = f"{unique_int:012d}"[-12:]
    letter_seed = ''.join(ch for ch in uuid.uuid4().hex.upper() if ch in ascii_uppercase)
    if len(letter_seed) < 3:
        letter_seed += "ABC"
    epic_prefix = letter_seed[:3]
    epic_digits = f"{unique_int % 10_000_000:07d}"
    epic = f"{epic_prefix}{epic_digits}"[:10]
    mobile = f"9{unique_int:09d}"[:10]
    return {
        "full_name": f"Test User {idx}",
        "aadhaar_number": aadhaar,
        "epic_number": epic,
        "date_of_birth": date(1990, 1, 1).isoformat(),
        "address": "123 Example Street",
        "mobile_number": mobile,
        "email": f"user{uuid.uuid4().hex}@example.com",
        "password": "StrongPass123",
    }


@pytest.fixture()
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: os.PathLike[str]):
    tmp_dir = Path(tmp_path)
    db_path = tmp_dir / f"test_{uuid.uuid4().hex}.db"
    blockchain_path = tmp_dir / f"chain_{uuid.uuid4().hex}.json"

    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DEMO_ACCOUNTS", "false")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(blockchain_path))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_dir / "backups"))
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    app = create_app()
    app.config.update(TESTING=True)
    yield app


@pytest.fixture()
def client(app):  # type: ignore[override]
    return app.test_client()


def _register_user(client) -> Dict[str, Any]:
    payload = _registration_payload()
    response = client.post("/registration/register", json=payload)
    assert response.status_code == 201
    credentials = response.get_json()
    assert credentials
    credentials.update(payload)
    return credentials


def _create_officer(
    app,
    username: str | None = None,
    password: str = "OfficerPass123!",
) -> tuple[str, str]:
    """Create an officer account through the admin API."""
    username = username or f"officer_{uuid.uuid4().hex[:8]}"
    admin_client = app.test_client()
    admin_login = admin_client.post(
        "/admin/login",
        json={
            "username": app.config["ADMIN_USERNAME"],
            "password": app.config["ADMIN_PASSWORD"],
        },
    )
    assert admin_login.status_code == 200
    response = admin_client.post(
        "/admin/officers",
        json={"username": username, "full_name": "Test Officer", "password": password},
    )
    assert response.status_code == 201
    return username, password


def _create_candidate(app, candidate_id: str, officer=None) -> None:
    """Create a candidate through the officer API using a separate client."""
    username, password = officer or _create_officer(app)
    officer_client = app.test_client()
    login_response = officer_client.post(
        "/officer/login",
        json={"username": username, "password": password},
    )
    assert login_response.status_code == 200
    response = officer_client.post(
        "/officer/candidates",
        json={
            "candidate_id": candidate_id,
            "full_name": f"Candidate {candidate_id}",
            "manifesto": "Test manifesto",
        },
    )
    assert response.status_code == 201


def _election_action(app, action: str, officer=None) -> dict[str, Any]:
    username, password = officer or _create_officer(app)
    officer_client = app.test_client()
    login_response = officer_client.post(
        "/officer/login",
        json={"username": username, "password": password},
    )
    assert login_response.status_code == 200
    response = officer_client.post(
        "/officer/election/control",
        json={"action": action},
    )
    assert response.status_code == 200
    return response.get_json()


def test_voter_registration_login_and_vote_flow(client, app):
    flow_officer = _create_officer(app, username="flow_officer")
    _create_candidate(app, "candidate-1", flow_officer)
    _election_action(app, "start", flow_officer)
    credentials = _register_user(client)

    login_response = client.post(
        "/registration/login",
        json={
            "registration_id": credentials["registration_id"],
            "password": credentials["password"],
            "private_key": credentials["private_key"],
        },
    )
    assert login_response.status_code == 200

    session_response = client.get("/voting/session")
    data = session_response.get_json()
    assert data == {
        "authenticated": True,
        "user": credentials["registration_id"],
        "roles": ["voter"],
    }

    vote_response = client.post("/voting/transactions", json={"candidate_id": "candidate-1"})
    assert vote_response.status_code == 202
    vote_data = vote_response.get_json()
    assert vote_data["status"] == "pending"
    assert vote_data["transaction"]["candidate_id"] == "candidate-1"
    assert vote_data["pending_count"] == 1

    duplicate_response = client.post(
        "/voting/transactions", json={"candidate_id": "candidate-1"}
    )
    assert duplicate_response.status_code == 409
    duplicate_data = duplicate_response.get_json()
    assert "already" in duplicate_data["error"].lower()

    with app.app_context():
        node = app.config["NODE"]
        db_manager = app.config["DATABASE_MANAGER"]
        assert len(node.pending_transactions()) == 1
        assert node.ledger_state(include_pending=True).total_votes == 1
        assert db_manager.count_users() >= 1

    results_response = client.get("/results/summary")
    assert results_response.status_code == 200
    summary = results_response.get_json()
    assert summary["total_registered_voters"] >= 1
    assert summary["pending_transactions"] >= 1


def test_officer_routes_require_login_then_allow(monkeypatch, app):
    username, password = _create_officer(app, username="returning_officer")
    client = app.test_client()
    dashboard_response = client.get("/officer/dashboard")
    assert dashboard_response.status_code == 401

    login_response = client.post(
        "/officer/login",
        json={"username": username, "password": password},
    )
    assert login_response.status_code == 200

    dashboard_response = client.get("/officer/dashboard")
    assert dashboard_response.status_code == 200
    dashboard = dashboard_response.get_json()
    assert {"total_registered_voters", "pending_transactions", "blockchain_valid"} <= dashboard.keys()

    state_response = client.get("/officer/election/state")
    assert state_response.status_code == 200
    state_data = state_response.get_json()
    assert state_data["status"] in {"not_started", "paused", "in_progress", "ended", "results_declared"}

    control_response = client.post(
        "/officer/election/control",
        json={"action": "start"},
    )
    assert control_response.status_code == 200
    control_data = control_response.get_json()
    assert control_data["state"]["status"] == "in_progress"

    state_response = client.get("/officer/election/state")
    assert state_response.status_code == 200
    state_after = state_response.get_json()
    assert state_after["status"] == "in_progress"

    logs_response = client.get("/officer/logs")
    assert logs_response.status_code == 200
    logs = logs_response.get_json()["logs"]
    assert len(logs) >= 2  # login + election control


def test_officer_can_mine_pending_transactions(app):
    officer = _create_officer(app, username="mining_officer")
    _create_candidate(app, "candidate-2", officer)
    _election_action(app, "start", officer)
    client = app.test_client()
    credentials = _register_user(client)

    login_response = client.post(
        "/registration/login",
        json={
            "registration_id": credentials["registration_id"],
            "password": credentials["password"],
            "private_key": credentials["private_key"],
        },
    )
    assert login_response.status_code == 200
    vote_response = client.post(
        "/voting/transactions", json={"candidate_id": "candidate-2"}
    )
    assert vote_response.status_code == 202
    vote_data = vote_response.get_json()
    assert vote_data["status"] == "pending"
    assert vote_data["pending_count"] == 1

    login_response = client.post(
        "/officer/login",
        json={"username": officer[0], "password": officer[1]},
    )
    assert login_response.status_code == 200

    mine_response = client.post(
        "/officer/mine",
        json={"minimum_transactions": 1},
    )
    assert mine_response.status_code == 201
    data = mine_response.get_json()
    assert data["mined"] is True
    assert data["pending_transactions"] == 0

    summary = client.get("/results/summary").get_json()
    assert summary["total_votes_cast"] == 1
    assert summary["results"]["candidate-2"] == 1
    assert summary["pending_transactions"] == 0


def test_officer_candidate_crud_and_audit_logs(app):
    username, password = _create_officer(app, username="crud_officer")
    client = app.test_client()

    login_response = client.post(
        "/officer/login",
        json={"username": username, "password": password},
    )
    assert login_response.status_code == 200

    create_payload = {
        "candidate_id": "CAND-001",
        "full_name": "Candidate One",
        "manifesto": "Equality and transparency",
    }
    create_response = client.post("/officer/candidates", json=create_payload)
    assert create_response.status_code == 201
    created = create_response.get_json()["candidate"]
    assert created["candidate_id"] == "CAND-001"

    list_response = client.get("/officer/candidates")
    assert list_response.status_code == 200
    candidates = list_response.get_json()["candidates"]
    assert any(c["candidate_id"] == "CAND-001" for c in candidates)

    results_summary = client.get("/results/summary")
    assert results_summary.status_code == 200
    summary_payload = results_summary.get_json()
    assert summary_payload["results"].get("CAND-001") == 0

    update_response = client.patch(
        "/officer/candidates/CAND-001",
        json={"full_name": "Candidate Prime", "manifesto": "Innovation for all"},
    )
    assert update_response.status_code == 200
    updated = update_response.get_json()["candidate"]
    assert updated["full_name"] == "Candidate Prime"

    delete_response = client.delete("/officer/candidates/CAND-001")
    assert delete_response.status_code == 204

    list_after_delete = client.get("/officer/candidates")
    assert list_after_delete.status_code == 200
    candidates_after = list_after_delete.get_json()["candidates"]
    assert all(c["candidate_id"] != "CAND-001" for c in candidates_after)

    results_summary_after = client.get("/results/summary")
    assert results_summary_after.status_code == 200
    summary_after_payload = results_summary_after.get_json()
    assert "CAND-001" not in summary_after_payload["results"]

    logs_response = client.get("/officer/logs")
    assert logs_response.status_code == 200
    logs = logs_response.get_json()["logs"]
    actions = [log["action"] for log in logs]
    assert "candidate_create" in actions
    assert "candidate_update" in actions
    assert "candidate_delete" in actions


def test_admin_manages_multiple_officers_and_enforces_access(app):
    admin_client = app.test_client()
    assert admin_client.get("/admin/officers").status_code == 401
    login_response = admin_client.post(
        "/admin/login",
        json={
            "username": app.config["ADMIN_USERNAME"],
            "password": app.config["ADMIN_PASSWORD"],
        },
    )
    assert login_response.status_code == 200

    # Create two officers; both are separate accounts.
    for username in ("alpha_officer", "beta_officer"):
        response = admin_client.post(
            "/admin/officers",
            json={
                "username": username,
                "full_name": f"{username.title()}",
                "password": "OfficerPass123!",
            },
        )
        assert response.status_code == 201
        payload = response.get_json()["officer"]
        assert payload["username"] == username
        assert payload["is_active"] is True
        assert "password" not in payload

    listing = admin_client.get("/admin/officers")
    assert listing.status_code == 200
    data = listing.get_json()
    assert data["count"] == 2
    assert all("password_hash" not in item for item in data["officers"])

    # Duplicate usernames and invalid input rejected.
    duplicate = admin_client.post(
        "/admin/officers",
        json={
            "username": "alpha_officer",
            "full_name": "Duplicate",
            "password": "OfficerPass123!",
        },
    )
    assert duplicate.status_code == 409
    bad_password = admin_client.post(
        "/admin/officers",
        json={
            "username": "gamma_officer",
            "full_name": "Gamma",
            "password": "short",
        },
    )
    assert bad_password.status_code == 400

    # Both officers can log in with their own credentials.
    alpha_client = app.test_client()
    beta_client = app.test_client()
    assert alpha_client.post(
        "/officer/login", json={"username": "alpha_officer", "password": "OfficerPass123!"}
    ).status_code == 200
    assert beta_client.post(
        "/officer/login", json={"username": "beta_officer", "password": "OfficerPass123!"}
    ).status_code == 200
    assert alpha_client.get("/officer/dashboard").status_code == 200
    assert beta_client.get("/officer/dashboard").status_code == 200

    # A logged-in officer cannot manage other officers.
    forbidden = alpha_client.get("/admin/officers")
    assert forbidden.status_code == 403

    # Deactivating an officer blocks new logins but not other officers.
    deactivate = admin_client.patch(
        "/admin/officers/alpha_officer", json={"is_active": False}
    )
    assert deactivate.status_code == 200
    assert deactivate.get_json()["officer"]["is_active"] is False
    assert app.test_client().post(
        "/officer/login", json={"username": "alpha_officer", "password": "OfficerPass123!"}
    ).status_code == 401
    assert app.test_client().post(
        "/officer/login", json={"username": "beta_officer", "password": "OfficerPass123!"}
    ).status_code == 200

    # Admin can reset an officer's password.
    reset = admin_client.patch(
        "/admin/officers/beta_officer", json={"password": "NewOfficerPass456!"}
    )
    assert reset.status_code == 200
    assert app.test_client().post(
        "/officer/login", json={"username": "beta_officer", "password": "OfficerPass123!"}
    ).status_code == 401
    assert app.test_client().post(
        "/officer/login", json={"username": "beta_officer", "password": "NewOfficerPass456!"}
    ).status_code == 200

    # Invalid update payloads are rejected.
    bad_update = admin_client.patch(
        "/admin/officers/beta_officer", json={"is_active": "yes"}
    )
    assert bad_update.status_code == 400
    empty_update = admin_client.patch("/admin/officers/beta_officer", json={})
    assert empty_update.status_code == 400

    # Delete an officer.
    deleted = admin_client.delete("/admin/officers/alpha_officer")
    assert deleted.status_code == 204
    assert admin_client.delete("/admin/officers/alpha_officer").status_code == 404
    assert admin_client.get("/admin/officers").get_json()["count"] == 1

    with app.app_context():
        logs = app.config["DATABASE_MANAGER"].list_audit_logs(limit=20)
        actions = [log.action for log in logs]
        assert "admin_officer_create" in actions
        assert "admin_officer_update" in actions
        assert "admin_officer_delete" in actions


def test_admin_list_users_requires_auth_then_returns_data(app):
    client = app.test_client()

    unauth_response = client.get("/admin/users")
    assert unauth_response.status_code == 401

    login_response = client.post(
        "/admin/login",
        json={"username": app.config["ADMIN_USERNAME"], "password": app.config["ADMIN_PASSWORD"]},
    )
    assert login_response.status_code == 200

    users_response = client.get("/admin/users")
    assert users_response.status_code == 200
    data = users_response.get_json()
    assert "users" in data
    assert "count" in data


def test_admin_settings_backup_restore_and_reset_flow(app):
    client = app.test_client()

    login_response = client.post(
        "/admin/login",
        json={"username": app.config["ADMIN_USERNAME"], "password": app.config["ADMIN_PASSWORD"]},
    )
    assert login_response.status_code == 200

    settings_response = client.get("/admin/settings")
    assert settings_response.status_code == 200
    settings_payload = settings_response.get_json()
    assert set(settings_payload.keys()) >= {"effective", "stored", "allowed"}
    assert "session_timeout_minutes" in settings_payload["allowed"]
    assert "auto_mine_threshold" in settings_payload["allowed"]

    update_response = client.post(
        "/admin/settings",
        json={"key": "session_timeout_minutes", "value": 45},
    )
    assert update_response.status_code == 200
    update_payload = update_response.get_json()
    assert update_payload["effective"]["session_timeout_minutes"] == 45

    invalid_response = client.post(
        "/admin/settings",
        json={"key": "session_timeout_minutes", "value": 2},
    )
    assert invalid_response.status_code == 400

    with app.app_context():
        database_manager = app.config["DATABASE_MANAGER"]
        assert database_manager.get_setting("session_timeout_minutes") == "45"
        assert app.config["SESSION_TIMEOUT_MINUTES"] == 45

    backup_response = client.post("/admin/backup")
    assert backup_response.status_code == 201
    backup_payload = backup_response.get_json()
    backup_filename = backup_payload["filename"]
    backups_dir = Path(app.config["BACKUP_DIR"])
    assert (backups_dir / backup_filename).exists()

    list_response = client.get("/admin/backups")
    assert list_response.status_code == 200
    backups_payload = list_response.get_json()
    filenames = [entry["filename"] for entry in backups_payload.get("backups", [])]
    assert backup_filename in filenames

    restore_response = client.post(
        "/admin/restore",
        json={"filename": backup_filename},
    )
    assert restore_response.status_code == 200

    registration_response = client.post(
        "/registration/register", json=_registration_payload()
    )
    assert registration_response.status_code == 201

    with app.app_context():
        node = app.config["NODE"]
        assert len(node.chain.blocks) > 1
        assert len(node.ledger_state().voters) >= 1

    reset_response = client.post(
        "/admin/blockchain/reset",
        json={"confirm": True},
    )
    assert reset_response.status_code == 200

    with app.app_context():
        node = app.config["NODE"]
        assert len(node.chain.blocks) == 1
        assert not node.pending_transactions()
        assert len(node.ledger_state().voters) == 0
