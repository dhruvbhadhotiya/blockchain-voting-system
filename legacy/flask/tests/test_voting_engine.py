"""Unit tests for the VotingEngine (Phase 4)."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable

import pytest

from blockchain.blockchain import Blockchain, Transaction
from database import DatabaseManager
from user_manager import UserManager
from voting_engine import VoteError, VotingEngine


@pytest.fixture()
def setup_environment(tmp_path: Path):
    db_path = tmp_path / "voters.db"
    blockchain_path = tmp_path / "chain.json"
    database = DatabaseManager(db_path)
    blockchain = Blockchain(chain_file=blockchain_path)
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

    yield database, blockchain, user_manager, credentials


def _make_engine(blockchain: Blockchain, database: DatabaseManager, *, threshold: int = 0) -> VotingEngine:
    return VotingEngine(blockchain, database, auto_mine_threshold=threshold)


def test_vote_submission_adds_pending_transaction(setup_environment) -> None:
    database, blockchain, _, credentials = setup_environment
    engine = _make_engine(blockchain, database)

    result = engine.submit_vote(credentials["registration_id"], "candidate-1")
    assert result.status == "pending"
    assert len(blockchain.pending_transactions) == 1


def test_duplicate_vote_rejected(setup_environment) -> None:
    database, blockchain, _, credentials = setup_environment
    engine = _make_engine(blockchain, database)

    engine.submit_vote(credentials["registration_id"], "candidate-1")
    with pytest.raises(VoteError):
        engine.submit_vote(credentials["registration_id"], "candidate-2")


def test_auto_mining_threshold_triggers_block(setup_environment) -> None:
    database, blockchain, _, credentials = setup_environment
    engine = _make_engine(blockchain, database, threshold=1)

    result = engine.submit_vote(credentials["registration_id"], "candidate-1")
    assert result.mined is True
    assert result.block_index == 1
    assert not blockchain.pending_transactions


def test_manual_mining_requires_minimum_transactions(setup_environment) -> None:
    database, blockchain, _, credentials = setup_environment
    engine = _make_engine(blockchain, database)

    engine.submit_vote(credentials["registration_id"], "candidate-1")
    assert engine.mine_pending_transactions(minimum_transactions=2) is None
    index = engine.mine_pending_transactions(minimum_transactions=1)
    assert index == 1


def test_vote_signature_deterministic_inputs(setup_environment) -> None:
    database, blockchain, _, credentials = setup_environment
    engine = _make_engine(blockchain, database)

    timestamp = 1700000000.0
    result1 = engine.submit_vote(credentials["registration_id"], "candidate-1", timestamp=timestamp)
    blockchain.pending_transactions.clear()
    result2 = engine.submit_vote(credentials["registration_id"], "candidate-1", timestamp=timestamp)
    assert result1.transaction.vote_signature != result2.transaction.vote_signature
