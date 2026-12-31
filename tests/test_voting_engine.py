"""Unit tests for the Phase 3 VotingEngine orchestrator."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from blockchain.chain import ChainConfig
from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.node import NodeService
from blockchain.transaction import Transaction
from database import DatabaseManager
from user_manager import UserManager
from voting_engine import GovernanceError, VoteError, VotingEngine


def _chain_config(network_id: str = "engine-test-net") -> ChainConfig:
    return ChainConfig(
        network_id=network_id,
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


@pytest.fixture()
def environment(tmp_path: Path):
    database = DatabaseManager(tmp_path / "voters.db")
    node = NodeService(
        tmp_path / "node",
        chain_config=_chain_config(),
        network_token="engine-test-token",
    )
    user_manager = UserManager(database)
    credentials = user_manager.register_user(
        full_name="Alice",
        aadhaar_number="123456789012",
        epic_number="ABC1234567",
        date_of_birth=datetime(1990, 1, 1, tzinfo=UTC).date(),
        address="Street 1",
        mobile_number="9999999999",
        email="alice@example.com",
        password="Password123",
    )
    engine = VotingEngine(node, database, auto_mine_threshold=0)
    engine.register_voter(
        voter_id=credentials["registration_id"],
        wallet_address=credentials["wallet_address"],
        signer_private_key=node.private_key,
        mine=True,
    )
    engine.add_candidate(
        node.private_key,
        candidate_id="candidate-1",
        full_name="Candidate One",
        manifesto="Manifesto One",
        mine=True,
    )
    engine.add_candidate(
        node.private_key,
        candidate_id="candidate-2",
        full_name="Candidate Two",
        manifesto="Manifesto Two",
        mine=True,
    )
    engine.election_action(node.private_key, "start", mine=True)
    yield database, node, engine, credentials


def test_vote_submission_adds_pending_transaction(environment) -> None:
    _, node, engine, credentials = environment

    result = engine.submit_vote(credentials["registration_id"], "candidate-1")
    assert result.status == "pending"
    assert result.mined is False
    assert result.transaction.type == "vote"
    assert result.transaction.sender_address == credentials["wallet_address"]
    assert result.transaction.payload["candidate_id"] == "candidate-1"
    assert len(node.pending_transactions()) == 1
    assert engine.has_user_voted(credentials["registration_id"]) is True


def test_duplicate_vote_rejected(environment) -> None:
    _, node, engine, credentials = environment

    engine.submit_vote(credentials["registration_id"], "candidate-1")
    with pytest.raises(VoteError, match="already voted"):
        engine.submit_vote(credentials["registration_id"], "candidate-2")
    assert len(node.pending_transactions()) == 1
    assert engine.cast_vote(credentials["registration_id"], "candidate-2") is False


def test_auto_mining_threshold_triggers_block(environment) -> None:
    _, node, engine, credentials = environment
    engine.auto_mine_threshold = 1
    expected_height = node.chain.height + 1

    result = engine.submit_vote(credentials["registration_id"], "candidate-1")
    assert result.mined is True
    assert result.status == "mined"
    assert result.block_index == expected_height
    assert not node.pending_transactions()
    state = node.ledger_state()
    assert state.tallies["candidate-1"] == 1
    assert state.total_votes == 1


def test_manual_mining_requires_minimum_transactions(environment) -> None:
    _, node, engine, credentials = environment

    engine.submit_vote(credentials["registration_id"], "candidate-1")
    assert engine.mine_pending_transactions(minimum_transactions=2) is None
    expected_height = node.chain.height + 1
    index = engine.mine_pending_transactions(minimum_transactions=1)
    assert index == expected_height
    assert not node.pending_transactions()
    assert node.ledger_state().total_votes == 1


def test_vote_signature_deterministic_inputs(environment) -> None:
    _, _, engine, credentials = environment

    timestamp = 1700000000.0
    result = engine.submit_vote(
        credentials["registration_id"], "candidate-1", timestamp=timestamp
    )
    tx = result.transaction
    recreated = Transaction.create(
        "vote",
        private_key=credentials["private_key"],
        nonce=tx.nonce,
        payload=tx.payload,
        timestamp=timestamp,
    )
    assert recreated.signature == tx.signature
    assert recreated.txid == tx.txid
    assert tx.verify_signature() is True


def test_transaction_status_reports_pending_then_mined(environment) -> None:
    _, _, engine, credentials = environment

    result = engine.submit_vote(credentials["registration_id"], "candidate-1")
    pending = engine.transaction_status(result.txid)
    assert pending["status"] == "pending"
    assert pending["mined"] is False

    height = engine.mine_pending_transactions(minimum_transactions=1)
    mined = engine.transaction_status(result.txid)
    assert mined["status"] == "mined"
    assert mined["mined"] is True
    assert mined["block_index"] == height
    assert engine.wait_for_inclusion(result.txid, timeout=0.01) == height


def test_vote_requires_active_election_and_registered_voter(tmp_path: Path) -> None:
    database = DatabaseManager(tmp_path / "voters.db")
    node = NodeService(
        tmp_path / "node",
        chain_config=_chain_config(),
        network_token="engine-test-token",
    )
    engine = VotingEngine(node, database)
    credentials = UserManager(database).register_user(
        full_name="Bob",
        aadhaar_number="123456789013",
        epic_number="ABC1234568",
        date_of_birth=datetime(1990, 1, 1, tzinfo=UTC).date(),
        address="Street 2",
        mobile_number="9999999998",
        email="bob@example.com",
        password="Password123",
    )
    engine.register_voter(
        voter_id=credentials["registration_id"],
        wallet_address=credentials["wallet_address"],
        signer_private_key=node.private_key,
        mine=True,
    )
    engine.add_candidate(
        node.private_key,
        candidate_id="candidate-1",
        full_name="Candidate One",
        mine=True,
    )

    with pytest.raises(VoteError, match="not_started"):
        engine.submit_vote(credentials["registration_id"], "candidate-1")

    engine.election_action(node.private_key, "start", mine=True)
    engine.election_action(node.private_key, "pause", mine=True)
    with pytest.raises(VoteError, match="paused"):
        engine.submit_vote(credentials["registration_id"], "candidate-1")

    engine.election_action(node.private_key, "start", mine=True)
    engine.election_action(node.private_key, "end", mine=True)
    with pytest.raises(VoteError, match="ended"):
        engine.submit_vote(credentials["registration_id"], "candidate-1")


def test_governance_requires_officer_and_candidates_lock_after_start(
    environment,
) -> None:
    _, node, engine, _ = environment

    outsider = generate_private_key()
    with pytest.raises(GovernanceError, match="officer"):
        engine.add_candidate(
            outsider, candidate_id="candidate-3", full_name="Outsider", mine=True
        )

    with pytest.raises(GovernanceError, match="locked"):
        engine.update_candidate(
            node.private_key, "candidate-1", manifesto="Too late", mine=True
        )
    with pytest.raises(GovernanceError, match="locked"):
        engine.delete_candidate(node.private_key, "candidate-1", mine=True)

    # Officer keys can be granted and revoked on-chain.
    new_officer = generate_private_key()
    new_wallet = private_key_to_address(new_officer)
    engine.add_officer(node.private_key, new_wallet, mine=True)
    assert new_wallet in node.ledger_state().officers

    engine.election_action(new_officer, "pause", mine=True)
    assert node.ledger_state().election_status == "paused"

    engine.revoke_officer(node.private_key, new_wallet, mine=True)
    assert new_wallet not in node.ledger_state().officers
    with pytest.raises(GovernanceError, match="officer"):
        engine.election_action(new_officer, "start", mine=True)


def test_candidate_update_and_delete_before_start(tmp_path: Path) -> None:
    database = DatabaseManager(tmp_path / "voters.db")
    node = NodeService(
        tmp_path / "node",
        chain_config=_chain_config(),
        network_token="engine-test-token",
    )
    engine = VotingEngine(node, database)
    engine.add_candidate(
        node.private_key,
        candidate_id="candidate-1",
        full_name="Original",
        manifesto="Old",
        mine=True,
    )
    engine.update_candidate(
        node.private_key,
        "candidate-1",
        full_name="Updated",
        manifesto="New",
        mine=True,
    )
    state = node.ledger_state()
    assert state.candidates["candidate-1"]["full_name"] == "Updated"
    assert state.candidates["candidate-1"]["manifesto"] == "New"

    engine.delete_candidate(node.private_key, "candidate-1", mine=True)
    state = node.ledger_state()
    assert "candidate-1" not in state.candidates
    assert "candidate-1" not in state.tallies
