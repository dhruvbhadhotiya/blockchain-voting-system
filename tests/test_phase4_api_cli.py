"""Phase 4 tests: public REST API, async voting polling, exports and CLI."""
from __future__ import annotations

import csv
import io
import itertools
import json
import uuid
from datetime import date
from pathlib import Path
from string import ascii_uppercase

import pytest

import manage
from app import create_app
from blockchain.node import NodeService
from config import load_settings
from database import DatabaseManager
from voting_engine import VotingEngine

_counter = itertools.count(1)


def _registration_payload() -> dict:
    idx = next(_counter)
    unique_int = uuid.uuid4().int
    aadhaar = f"{unique_int:012d}"[-12:]
    letter_seed = "".join(ch for ch in uuid.uuid4().hex.upper() if ch in ascii_uppercase)
    if len(letter_seed) < 3:
        letter_seed += "ABC"
    epic = f"{letter_seed[:3]}{unique_int % 10_000_000:07d}"[:10]
    mobile = f"9{unique_int:09d}"[:10]
    return {
        "full_name": f"API Test User {idx}",
        "aadhaar_number": aadhaar,
        "epic_number": epic,
        "date_of_birth": date(1990, 1, 1).isoformat(),
        "address": "123 Example Street",
        "mobile_number": mobile,
        "email": f"user{uuid.uuid4().hex}@example.com",
        "password": "StrongPass123",
    }


@pytest.fixture()
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DEMO_ACCOUNTS", "false")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "phase4.db"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "phase4-chain.json"))
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / "phase4-node"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("NETWORK_TOKEN", "phase4-test-token")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    app = create_app()
    app.config.update(TESTING=True)
    yield app


def _create_officer(app, username: str | None = None, password: str = "OfficerPass123!"):
    username = username or f"phase4_officer_{uuid.uuid4().hex[:8]}"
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
        json={"username": username, "full_name": "Phase 4 Officer", "password": password},
    )
    assert response.status_code == 201
    return username, password


def _officer_client(app, username: str, password: str):
    client = app.test_client()
    response = client.post(
        "/officer/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200
    return client


def _register_voter(app):
    client = app.test_client()
    payload = _registration_payload()
    response = client.post("/registration/register", json=payload)
    assert response.status_code == 201
    credentials = response.get_json()
    assert credentials
    credentials.update(payload)
    login_response = client.post(
        "/registration/login",
        json={
            "registration_id": credentials["registration_id"],
            "password": credentials["password"],
            "private_key": credentials["private_key"],
        },
    )
    assert login_response.status_code == 200
    return client, credentials


def _setup_election(app, candidate_id: str = "candidate-api"):
    officer = _create_officer(app)
    officer_client = _officer_client(app, *officer)
    candidate_response = officer_client.post(
        "/officer/candidates",
        json={
            "candidate_id": candidate_id,
            "full_name": f"Candidate {candidate_id}",
            "manifesto": "Test manifesto",
        },
    )
    assert candidate_response.status_code == 201
    start_response = officer_client.post(
        "/officer/election/control", json={"action": "start"}
    )
    assert start_response.status_code == 200
    return officer, officer_client


def test_public_api_exposes_chain_mempool_proofs_and_validate(app):
    _officer, officer_client = _setup_election(app)
    voter_one, _ = _register_voter(app)
    voter_two, _ = _register_voter(app)

    vote_one = voter_one.post(
        "/voting/transactions", json={"candidate_id": "candidate-api"}
    )
    assert vote_one.status_code == 202
    vote_one_data = vote_one.get_json()
    txid_one = vote_one_data["txid"]
    assert txid_one == vote_one_data["transaction"]["txid"]
    assert vote_one_data["status"] == "pending"

    vote_two = voter_two.post(
        "/voting/transactions", json={"candidate_id": "candidate-api"}
    )
    assert vote_two.status_code == 202
    txid_two = vote_two.get_json()["txid"]

    anonymous = app.test_client()
    status_response = anonymous.get("/api/status")
    assert status_response.status_code == 200
    status = status_response.get_json()
    assert status["chain_valid"] is True
    assert status["mempool_size"] == 2
    assert status["height"] >= 1
    assert len(status["node_id"]) == 64

    mempool_response = anonymous.get("/api/mempool")
    assert mempool_response.status_code == 200
    mempool = mempool_response.get_json()
    assert mempool["size"] == 2
    assert mempool["next_height"] == status["height"] + 1
    assert {tx["txid"] for tx in mempool["transactions"]} == {txid_one, txid_two}
    assert all(tx["type"] == "vote" for tx in mempool["transactions"])

    pending_tx = anonymous.get(f"/api/tx/{txid_one}")
    assert pending_tx.status_code == 200
    pending_data = pending_tx.get_json()
    assert pending_data["status"] == "pending"
    assert pending_data["mined"] is False
    assert pending_data["block_index"] is None
    assert pending_data["transaction"]["candidate_id"] == "candidate-api"

    pending_proof = anonymous.get(f"/api/tx/{txid_one}/proof")
    assert pending_proof.status_code == 409
    assert "pending" in pending_proof.get_json()["error"].lower()

    poll_pending = voter_one.get(f"/voting/transactions/{txid_one}")
    assert poll_pending.status_code == 200
    assert poll_pending.get_json()["status"] == "pending"

    mine_response = officer_client.post(
        "/officer/mine", json={"minimum_transactions": 1}
    )
    assert mine_response.status_code == 201
    mine_data = mine_response.get_json()
    assert mine_data["mined"] is True
    mined_height = mine_data["block_index"]

    poll_mined = voter_one.get(f"/voting/transactions/{txid_one}")
    assert poll_mined.status_code == 200
    poll_mined_data = poll_mined.get_json()
    assert poll_mined_data["status"] == "mined"
    assert poll_mined_data["mined"] is True
    assert poll_mined_data["block_index"] == mined_height
    assert poll_mined_data["height"] == mined_height

    mined_tx = anonymous.get(f"/api/tx/{txid_one}")
    assert mined_tx.status_code == 200
    mined_data = mined_tx.get_json()
    assert mined_data["status"] == "mined"
    assert mined_data["mined"] is True
    assert mined_data["block_index"] == mined_height
    assert mined_data["block"]["height"] == mined_height
    assert mined_data["block"]["tx_count"] == 2

    proof_response = anonymous.get(f"/api/tx/{txid_one}/proof")
    assert proof_response.status_code == 200
    proof = proof_response.get_json()
    assert proof["verified"] is True
    assert proof["txid"] == txid_one
    assert proof["block"]["height"] == mined_height
    assert proof["leaves_count"] == 2
    assert len(proof["siblings"]) == 1
    assert proof["proof"]["root"] == proof["merkle_root"]

    blocks_response = anonymous.get("/api/blocks?from=0&limit=500")
    assert blocks_response.status_code == 200
    blocks_payload = blocks_response.get_json()
    assert blocks_payload["count"] == len(blocks_payload["blocks"])
    assert blocks_payload["height"] == mined_height
    assert blocks_payload["total_blocks"] == len(blocks_payload["blocks"])
    last_block = blocks_payload["blocks"][-1]
    assert last_block["height"] == mined_height
    assert last_block["cumulative_work"] == blocks_payload["cumulative_work"]
    assert "work" in last_block and "cumulative_work" in last_block
    assert [b["cumulative_work"] for b in blocks_payload["blocks"]] == sorted(
        b["cumulative_work"] for b in blocks_payload["blocks"]
    )

    by_height = anonymous.get(f"/api/blocks/{mined_height}")
    assert by_height.status_code == 200
    block_detail = by_height.get_json()
    assert block_detail["height"] == mined_height
    assert block_detail["hash"] == last_block["hash"]
    assert block_detail["tx_count"] == 2

    by_hash = anonymous.get(f"/api/blocks/{last_block['hash']}")
    assert by_hash.status_code == 200
    assert by_hash.get_json()["height"] == mined_height

    assert anonymous.get("/api/blocks?from=-1").status_code == 400
    assert anonymous.get("/api/blocks?limit=0").status_code == 400
    assert anonymous.get("/api/blocks?from=abc").status_code == 400
    assert anonymous.get("/api/blocks/999999").status_code == 404
    assert anonymous.get("/api/blocks/" + "0" * 64).status_code == 404
    assert anonymous.get("/api/blocks/not-a-height").status_code == 400
    assert anonymous.get("/api/tx/not-a-txid").status_code == 400
    assert anonymous.get("/api/tx/" + "f" * 64).status_code == 404

    peers_response = anonymous.get("/api/peers")
    assert peers_response.status_code == 200
    peers = peers_response.get_json()
    assert peers["peer_count"] == 0
    assert peers["peers"] == []
    assert peers["node_id"] == status["node_id"]

    validate_response = anonymous.get("/api/validate")
    assert validate_response.status_code == 200
    validation = validate_response.get_json()
    assert validation["valid"] is True
    assert validation["error"] is None
    assert validation["total_blocks"] == len(blocks_payload["blocks"])
    assert validation["verified_blocks"] == validation["total_blocks"]
    assert validation["integrity_score"] == 100.0
    assert validation["tip_hash"] == blocks_payload["tip_hash"]

    after_status = anonymous.get("/api/status").get_json()
    assert after_status["mempool_size"] == 0
    assert after_status["height"] == mined_height


def test_officer_mempool_peers_audit_export_and_ui_markers(app):
    _officer, officer_client = _setup_election(app)
    username = _officer[0]
    anonymous = app.test_client()

    voter, _ = _register_voter(app)
    vote = voter.post("/voting/transactions", json={"candidate_id": "candidate-api"})
    assert vote.status_code == 202
    txid = vote.get_json()["txid"]

    # Unauthenticated access is rejected on new officer endpoints.
    assert anonymous.get("/officer/mempool").status_code == 401
    assert anonymous.get("/officer/peers").status_code == 401
    assert anonymous.get("/officer/audit/export?format=json").status_code == 401

    dashboard = officer_client.get("/officer/dashboard")
    assert dashboard.status_code == 200
    dashboard_data = dashboard.get_json()
    for field in (
        "height",
        "block_count",
        "tip_hash",
        "difficulty",
        "next_difficulty",
        "cumulative_work",
        "mempool_size",
        "peer_count",
        "peers",
        "node_id",
        "network_id",
        "miner_enabled",
        "running",
    ):
        assert field in dashboard_data
    assert dashboard_data["mempool_size"] == 1

    mempool_response = officer_client.get("/officer/mempool")
    assert mempool_response.status_code == 200
    mempool = mempool_response.get_json()
    assert mempool["size"] == 1
    assert mempool["transactions"][0]["txid"] == txid
    assert mempool["transactions"][0]["candidate_id"] == "candidate-api"
    assert mempool["next_height"] == dashboard_data["height"] + 1

    peers_response = officer_client.get("/officer/peers")
    assert peers_response.status_code == 200
    peers = peers_response.get_json()
    assert peers["peer_count"] == 0
    assert peers["peers"] == []
    assert peers["node_id"] == dashboard_data["node_id"]
    assert peers["network_id"] == dashboard_data["network_id"]

    json_export = officer_client.get("/officer/audit/export?format=json")
    assert json_export.status_code == 200
    assert json_export.mimetype == "application/json"
    assert "attachment" in json_export.headers["Content-Disposition"]
    assert ".json" in json_export.headers["Content-Disposition"]
    payload = json.loads(json_export.get_data(as_text=True))
    assert payload["export_version"] == 1
    assert payload["exported_by"] == username
    assert payload["validation"]["valid"] is True
    assert payload["node"]["height"] == dashboard_data["height"]
    assert payload["election"]["state"]["status"] == "in_progress"
    assert payload["election"]["tallies"]["candidate-api"] == 0
    assert payload["mempool"]["size"] == 1
    assert payload["mempool"]["transactions"][0]["txid"] == txid
    assert len(payload["blocks"]) == dashboard_data["block_count"]
    for index, block in enumerate(payload["blocks"]):
        assert block["height"] == index
        assert "work" in block and "cumulative_work" in block
    assert any(
        tx["txid"] == txid
        for block in payload["blocks"]
        for tx in block["transactions"]
    ) is False  # still in mempool

    csv_export = officer_client.get("/officer/audit/export?format=csv")
    assert csv_export.status_code == 200
    assert csv_export.mimetype == "text/csv"
    assert "attachment" in csv_export.headers["Content-Disposition"]
    assert ".csv" in csv_export.headers["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(csv_export.get_data(as_text=True))))
    assert rows
    assert set(rows[0].keys()) == {
        "block_height",
        "block_hash",
        "block_timestamp",
        "block_merkle_root",
        "block_difficulty",
        "block_nonce",
        "block_work",
        "cumulative_work",
        "tx_index",
        "txid",
        "tx_type",
        "sender_address",
        "tx_nonce",
        "tx_timestamp",
        "candidate_id",
        "tx_payload_json",
        "tx_signature",
        "tx_valid_signature",
    }
    tx_rows = [row for row in rows if row["txid"]]
    assert tx_rows
    assert all(row["tx_valid_signature"] == "true" for row in tx_rows)
    assert tx_rows[0]["block_height"] == "0"
    assert tx_rows[0]["tx_type"] == "genesis"

    assert officer_client.get("/officer/audit/export?format=xml").status_code == 400

    logs = officer_client.get("/officer/logs?limit=20").get_json()["logs"]
    assert any(log["action"] == "audit_export" for log in logs)

    # Portal pages render the new Phase 4 UI hooks.
    explorer_html = anonymous.get("/blockchain/explorer").get_data(as_text=True)
    for marker in (
        "chain-valid-badge",
        "proof-drawer",
        "mempool-list",
        "peers-list",
        "chain-difficulty",
        "chain-work",
    ):
        assert marker in explorer_html

    officer_html = officer_client.get("/officer/portal").get_data(as_text=True)
    for marker in (
        "officer-mempool-body",
        "officer-peers-body",
        "export-json",
        "export-csv",
        "officer-difficulty",
    ):
        assert marker in officer_html

    voting_html = voter.get("/voting/portal").get_data(as_text=True)
    assert "vote-status-panel" in voting_html


def _cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "cli.db"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "cli-chain.json"))
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / "cli-node"))
    monkeypatch.setenv("NETWORK_TOKEN", "cli-token")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")


def test_manage_cli_commands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys):
    _cli_env(monkeypatch, tmp_path)

    assert manage.main(["init", "--json"]) == 0
    init_summary = json.loads(capsys.readouterr().out)
    assert init_summary["initialized"] is True
    assert init_summary["created_chain"] is True
    assert init_summary["height"] == 0
    assert init_summary["candidates"] == 0
    assert Path(init_summary["node_key_path"]).is_file()
    assert Path(init_summary["database_path"]).is_file()
    node_id = init_summary["node_id"]
    assert len(node_id) == 64

    assert manage.main(["init", "--json"]) == 0
    second_init = json.loads(capsys.readouterr().out)
    assert second_init["created_chain"] is False
    assert second_init["node_id"] == node_id
    assert second_init["tip_hash"] == init_summary["tip_hash"]

    assert manage.main(["node-key", "--json"]) == 0
    key_output = capsys.readouterr().out
    key_info = json.loads(key_output)
    assert key_info["node_id"] == node_id
    assert key_info["created"] is False
    assert "private_key" not in key_info
    assert "private_key" not in key_output

    assert manage.main(["peers", "--json"]) == 0
    peers = json.loads(capsys.readouterr().out)
    assert peers["node_id"] == node_id
    assert peers["peer_count"] == 0
    assert peers["peers"] == []

    assert manage.main(["validate", "--json"]) == 0
    validation = json.loads(capsys.readouterr().out)
    assert validation["valid"] is True
    assert validation["total_blocks"] == 1
    assert validation["error"] is None

    assert manage.main(["mine", "--json"]) == 0
    no_pending = json.loads(capsys.readouterr().out)
    assert no_pending["mined"] is False
    assert no_pending["pending_before"] == 0

    assert manage.main(["simulate-fork", "--json"]) == 0
    simulation = json.loads(capsys.readouterr().out)
    assert simulation["reorg_accepted"] is True
    assert simulation["fork_a"]["height"] == 1
    assert simulation["fork_b"]["height"] == 2
    assert simulation["fork_b"]["cumulative_work"] > simulation["fork_a"]["cumulative_work"]
    assert simulation["before"]["height"] == 1
    assert simulation["after"]["height"] == 2
    assert simulation["after"]["tip_hash"] == simulation["fork_b"]["tip_hash"]
    assert simulation["common_ancestor_height"] == 0
    assert simulation["before"]["tip_hash"] == simulation["fork_a"]["tip_hash"]

    # Simulation must not mutate the configured node storage.
    assert manage.main(["validate", "--json"]) == 0
    after_simulation = json.loads(capsys.readouterr().out)
    assert after_simulation["total_blocks"] == 1

    # Prepare a pending transaction in-process, then exercise the mine command
    # against that node (mempool is intentionally in-memory).
    settings = load_settings(env_file=None)
    database = DatabaseManager(settings.database_path)
    node = NodeService.from_settings(settings)
    engine = VotingEngine(node, database)
    engine.add_candidate(
        node.private_key,
        candidate_id="cli-candidate",
        full_name="CLI Candidate",
        manifesto="Mined by CLI",
        mine=False,
    )
    assert node.status()["mempool_size"] == 1

    class _NodeFactory:
        @staticmethod
        def from_settings(_settings):
            return node

    monkeypatch.setattr(manage, "NodeService", _NodeFactory)
    assert manage.main(["mine", "--json"]) == 0
    mined = json.loads(capsys.readouterr().out)
    assert mined["mined"] is True
    assert mined["block_index"] == 1
    assert mined["transaction_count"] == 1
    assert mined["pending_before"] == 1
    assert mined["pending_after"] == 0
    assert mined["height"] == 1

    monkeypatch.setattr(manage, "NodeService", NodeService)
    assert manage.main(["validate", "--json"]) == 0
    validation_after = json.loads(capsys.readouterr().out)
    assert validation_after["valid"] is True
    assert validation_after["total_blocks"] == 2

    assert manage.main(["rebuild-index", "--json"]) == 0
    cache = json.loads(capsys.readouterr().out)
    assert cache["candidates"] == 1
