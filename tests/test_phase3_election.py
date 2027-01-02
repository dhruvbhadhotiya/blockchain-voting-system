"""Phase 3 tests: on-chain election semantics, portal migration, rebuild CLI."""
from __future__ import annotations

import json
import uuid
from datetime import date
from pathlib import Path
from string import ascii_uppercase

import pytest

import manage
from app import create_app
from blockchain.chain import Chain, ChainConfig
from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.ledger import LedgerError, apply_transaction
from blockchain.node import NodeService
from blockchain.transaction import Transaction, vote_nullifier
from config import load_settings
from database import DatabaseManager
from user_manager import UserManager
from voting_engine import VotingEngine


def _config(network_id: str = "phase3-net") -> ChainConfig:
    return ChainConfig(
        network_id=network_id,
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


def _tx(key: str, nonce: int, tx_type: str, payload: dict, ts: float = 10.0) -> Transaction:
    return Transaction.create(
        tx_type, private_key=key, nonce=nonce, payload=payload, timestamp=ts
    )


def test_officer_roles_and_candidate_updates_on_chain() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    officer2_key = generate_private_key()
    outsider_key = generate_private_key()
    officer_wallet = private_key_to_address(officer_key)
    officer2_wallet = private_key_to_address(officer2_key)

    chain = Chain.genesis(
        _config(),
        miner_key,
        officers=[officer_wallet],
        timestamp=100.0,
    )
    state = chain.replay_state()
    assert officer_wallet in state.officers
    assert private_key_to_address(miner_key) in state.officers

    apply_transaction(
        state,
        _tx(officer_key, 0, "add_candidate", {"candidate_id": "c1", "full_name": "One", "manifesto": "M1"}),
        height=1,
    )
    apply_transaction(
        state,
        _tx(officer_key, 1, "update_candidate", {"candidate_id": "c1", "full_name": "Prime", "manifesto": "M2"}),
        height=2,
    )
    assert state.candidates["c1"]["full_name"] == "Prime"
    assert state.candidates["c1"]["manifesto"] == "M2"

    with pytest.raises(LedgerError, match="officer"):
        apply_transaction(
            state.copy(),
            _tx(outsider_key, 0, "add_officer", {"wallet_address": officer2_wallet}),
            height=3,
        )

    apply_transaction(
        state,
        _tx(officer_key, 2, "add_officer", {"wallet_address": officer2_wallet}),
        height=3,
    )
    assert officer2_wallet in state.officers

    # A newly authorized officer can act, then loses the role after revocation.
    apply_transaction(
        state,
        _tx(officer2_key, 0, "add_candidate", {"candidate_id": "c2", "full_name": "Two"}),
        height=4,
    )
    apply_transaction(
        state,
        _tx(officer_key, 3, "revoke_officer", {"wallet_address": officer2_wallet}),
        height=5,
    )
    assert officer2_wallet not in state.officers
    with pytest.raises(LedgerError, match="officer"):
        apply_transaction(
            state.copy(),
            _tx(officer2_key, 1, "delete_candidate", {"candidate_id": "c2"}),
            height=6,
        )

    apply_transaction(
        state,
        _tx(officer_key, 4, "delete_candidate", {"candidate_id": "c1"}),
        height=6,
    )
    assert "c1" not in state.candidates
    assert "c1" not in state.tallies

    # The only remaining officer cannot be revoked.
    solo_chain = Chain.genesis(_config("solo"), miner_key, timestamp=200.0)
    solo_state = solo_chain.replay_state()
    assert solo_state.officers == {private_key_to_address(miner_key)}
    with pytest.raises(LedgerError, match="last active officer"):
        apply_transaction(
            solo_state,
            _tx(
                miner_key,
                1,
                "revoke_officer",
                {"wallet_address": private_key_to_address(miner_key)},
            ),
            height=1,
        )


def test_vote_nullifier_and_cross_fork_replay_guards() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter_key = generate_private_key()
    voter2_key = generate_private_key()
    voter_wallet = private_key_to_address(voter_key)

    chain = Chain.genesis(
        _config(),
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=100.0,
    )
    state = chain.replay_state()
    apply_transaction(
        state,
        _tx(officer_key, 0, "register_voter", {"voter_id": "v1", "wallet_address": voter_wallet}),
        height=1,
    )
    apply_transaction(
        state,
        _tx(officer_key, 1, "register_voter", {"voter_id": "v2", "wallet_address": private_key_to_address(voter2_key)}),
        height=2,
    )
    apply_transaction(
        state,
        _tx(officer_key, 2, "add_candidate", {"candidate_id": "c1", "full_name": "One"}),
        height=3,
    )
    apply_transaction(state, _tx(officer_key, 3, "election_start", {}), height=4)

    nullifier = vote_nullifier(state.election_id, voter_wallet)
    with pytest.raises(LedgerError, match="nullifier"):
        apply_transaction(
            state.copy(),
            _tx(voter2_key, 0, "vote", {"candidate_id": "c1", "nullifier": "0" * 64}),
            height=5,
        )

    vote_tx = _tx(
        voter_key,
        0,
        "vote",
        {"candidate_id": "c1", "election_id": state.election_id, "nullifier": nullifier},
        ts=10.0,
    )
    apply_transaction(state, vote_tx, height=5)
    assert state.total_votes == 1
    assert state.nullifiers == {nullifier}

    # Even with a later nonce, the same nullifier cannot be reused.
    state.nonces[voter_wallet] = 1
    second_vote = _tx(
        voter_key,
        1,
        "vote",
        {"candidate_id": "c1", "election_id": state.election_id, "nullifier": nullifier},
        ts=11.0,
    )
    with pytest.raises(LedgerError, match="already voted"):
        apply_transaction(state.copy(), second_vote, height=6)

    # A second voter can still cast a valid vote.
    apply_transaction(
        state,
        _tx(voter2_key, 0, "vote", {"candidate_id": "c1"}),
        height=6,
    )
    assert state.results() == {
        "election_id": "default",
        "status": "active",
        "total_votes": 2,
        "tallies": {"c1": 2},
    }


def _registration_payload() -> dict[str, str]:
    unique_int = uuid.uuid4().int
    letters = "".join(ch for ch in uuid.uuid4().hex.upper() if ch in ascii_uppercase)
    letters = (letters + "ABC")[:3]
    return {
        "full_name": "Phase Three Voter",
        "aadhaar_number": f"{unique_int:012d}"[-12:],
        "epic_number": f"{letters}{unique_int % 10_000_000:07d}"[:10],
        "date_of_birth": date(1990, 1, 1).isoformat(),
        "address": "1 Test Street",
        "mobile_number": f"9{unique_int:09d}"[:10],
        "email": f"voter-{uuid.uuid4().hex}@example.com",
        "password": "StrongPass123",
    }


@pytest.fixture()
def portal_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DEMO_ACCOUNTS", "false")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / f"app-{uuid.uuid4().hex}.db"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / f"chain-{uuid.uuid4().hex}.json"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    app = create_app()
    app.config.update(TESTING=True)
    return app


def test_portal_routes_use_ledger_and_serializers(portal_app) -> None:
    app = portal_app

    admin_client = app.test_client()
    assert admin_client.post(
        "/admin/login",
        json={"username": app.config["ADMIN_USERNAME"], "password": app.config["ADMIN_PASSWORD"]},
    ).status_code == 200
    assert admin_client.post(
        "/admin/officers",
        json={"username": "phase3_officer", "full_name": "Phase Three Officer", "password": "OfficerPass123!"},
    ).status_code == 201

    officer_client = app.test_client()
    assert officer_client.post(
        "/officer/login",
        json={"username": "phase3_officer", "password": "OfficerPass123!"},
    ).status_code == 200
    assert officer_client.post(
        "/officer/candidates",
        json={"candidate_id": "cand-1", "full_name": "Candidate One", "manifesto": "Manifesto"},
    ).status_code == 201
    start = officer_client.post("/officer/election/control", json={"action": "start"})
    assert start.status_code == 200
    assert start.get_json()["state"]["status"] == "in_progress"

    voter_client = app.test_client()
    credentials = voter_client.post(
        "/registration/register", json=_registration_payload()
    ).get_json()
    assert voter_client.post(
        "/registration/login",
        json={
            "registration_id": credentials["registration_id"],
            "password": "StrongPass123",
            "private_key": credentials["private_key"],
        },
    ).status_code == 200
    vote = voter_client.post("/voting/transactions", json={"candidate_id": "cand-1"})
    assert vote.status_code == 202
    txid = vote.get_json()["transaction"]["txid"]

    # Mining is performed by the officer session.
    assert officer_client.post("/officer/mine", json={"minimum_transactions": 1}).status_code == 201

    candidates = voter_client.get("/voting/candidates").get_json()["candidates"]
    assert [c["candidate_id"] for c in candidates] == ["cand-1"]

    chain_payload = voter_client.get("/blockchain/chain").get_json()
    assert chain_payload["valid"] is True
    assert chain_payload["length"] >= 2
    assert chain_payload["blocks"][0]["index"] == 0
    assert "transaction_count" in chain_payload["blocks"][0]
    assert chain_payload["pending_transactions"] == []

    genesis = voter_client.get("/blockchain/blocks/0").get_json()
    assert genesis["index"] == 0
    assert genesis["transactions"][0]["type"] == "genesis"
    assert voter_client.get("/blockchain/blocks/999").status_code == 404

    search_candidate = voter_client.get(
        "/blockchain/search", query_string={"q": "cand-1", "type": "candidate"}
    ).get_json()
    assert search_candidate["total_found"] >= 1
    assert any(
        match["transaction"].get("candidate_id") == "cand-1"
        for match in search_candidate["matches"]
    )

    search_tx = voter_client.get(
        "/blockchain/search", query_string={"q": txid, "type": "hash"}
    ).get_json()
    assert any(match["type"] == "transaction" for match in search_tx["matches"])

    validation = voter_client.get("/blockchain/validate").get_json()
    assert validation["valid"] is True
    assert validation["details"]["total_blocks"] == chain_payload["length"]
    assert validation["details"]["verified_blocks"] == chain_payload["length"]
    assert validation["integrity_score"] == 100.0

    summary = voter_client.get("/results/summary").get_json()
    assert summary["total_registered_voters"] == 1
    assert summary["total_votes_cast"] == 1
    assert summary["pending_transactions"] == 0
    assert summary["results"]["cand-1"] == 1
    assert summary["blockchain_valid"] is True
    assert "peak_voting_hour" in summary
    assert "avg_block_time" in summary
    assert "voting_timeline" in summary

    trend = voter_client.get("/results/trend").get_json()
    assert trend["blocks"]
    latest = trend["blocks"][-1]
    assert latest["index"] == chain_payload["length"] - 1
    assert latest["vote_counts"] == {"cand-1": 1}
    assert latest["total_votes"] == 1
    assert trend["blocks"][0]["total_votes"] == 0

    dashboard = officer_client.get("/officer/dashboard").get_json()
    assert dashboard["total_registered_voters"] == 1
    assert dashboard["total_votes_cast"] == 1
    assert dashboard["pending_transactions"] == 0
    assert dashboard["blockchain_valid"] is True

    status = admin_client.get("/admin/system-status").get_json()
    assert status["blockchain_valid"] is True
    assert status["total_blocks"] == chain_payload["length"]
    assert status["pending_transactions"] == 0
    assert status["registered_voters"] == 1


def test_rebuild_index_cli_restores_sqlite_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "rebuild.db"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "rebuild-chain.json"))
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / "rebuild-node"))
    monkeypatch.setenv("NETWORK_TOKEN", "rebuild-token")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")

    settings = load_settings(env_file=None)
    database = DatabaseManager(settings.database_path)
    node = NodeService.from_settings(settings)
    engine = VotingEngine(node, database)
    engine.add_candidate(
        node.private_key,
        candidate_id="cand-cache",
        full_name="Cached Candidate",
        manifesto="Cache rebuild",
        mine=True,
    )
    engine.election_action(node.private_key, "start", mine=True)

    with database.connection() as conn:
        conn.execute("DELETE FROM candidates")
        conn.execute("UPDATE election_state SET status = 'not_started' WHERE id = 1")
    assert database.list_candidates() == []
    assert database.get_election_state().status == "not_started"

    exit_code = manage.main(["rebuild-index", "--json"])
    assert exit_code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["candidates"] == 1
    assert summary["election_status"] == "active"

    candidates = database.list_candidates()
    assert [candidate.candidate_id for candidate in candidates] == ["cand-cache"]
    assert candidates[0].full_name == "Cached Candidate"
    assert database.get_election_state().status == "active"
