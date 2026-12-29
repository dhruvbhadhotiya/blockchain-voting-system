"""Unit tests for the Phase 1 blockchain implementation."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from blockchain import Block, Blockchain, Transaction, calculate_merkle_root


@pytest.fixture()
def temp_chain_file(tmp_path: Path) -> Path:
    return tmp_path / "chain.json"


def test_genesis_block_created(temp_chain_file: Path) -> None:
    blockchain = Blockchain(difficulty=1, chain_file=temp_chain_file)
    assert len(blockchain.chain) == 1
    genesis = blockchain.chain[0]
    assert genesis.index == 0
    assert genesis.previous_hash == "0" * 64
    assert genesis.hash.startswith("0")


def test_add_block_with_transactions(temp_chain_file: Path) -> None:
    blockchain = Blockchain(difficulty=1, chain_file=temp_chain_file)
    txn = Transaction(
        voter_address="addr1",
        candidate_id="candidateA",
        vote_signature="sig",
        timestamp=time.time(),
    )
    blockchain.add_transaction(txn)
    mined = blockchain.mine_pending_transactions()
    assert mined is not None
    assert mined.index == 1
    assert mined.previous_hash == blockchain.chain[0].hash
    assert len(mined.transactions) == 1
    assert blockchain.is_chain_valid()


def test_chain_validation_detects_tampering(temp_chain_file: Path) -> None:
    blockchain = Blockchain(difficulty=1, chain_file=temp_chain_file)
    txn = Transaction(
        voter_address="addr1",
        candidate_id="candidateA",
        vote_signature="sig",
        timestamp=time.time(),
    )
    blockchain.add_transaction(txn)
    blockchain.mine_pending_transactions()
    blockchain.chain[1].transactions[0].candidate_id = "candidateB"
    blockchain.chain[1].update_merkle_root()

    assert not blockchain.is_chain_valid()


def test_merkle_root_calculation() -> None:
    txns = [
        Transaction("addr1", "cand1", "sig1", 1.0),
        Transaction("addr2", "cand2", "sig2", 1.0),
        Transaction("addr3", "cand3", "sig3", 1.0),
    ]
    root = calculate_merkle_root(txns)
    # Ensure deterministic hashing by checking against recomputation
    root_again = calculate_merkle_root(txns)
    assert root == root_again


def test_persistence_cycle(temp_chain_file: Path) -> None:
    blockchain = Blockchain(difficulty=1, chain_file=temp_chain_file)
    txn = Transaction("addr1", "c1", "sig", 123.0)
    blockchain.add_transaction(txn)
    blockchain.mine_pending_transactions()

    # Reload from file and ensure integrity
    restored = Blockchain(difficulty=1, chain_file=temp_chain_file)
    assert restored.is_chain_valid()
    assert len(restored.chain) == len(blockchain.chain)
    assert restored.chain[1].transactions[0].candidate_id == "c1"


def test_reset_chain(temp_chain_file: Path) -> None:
    blockchain = Blockchain(difficulty=1, chain_file=temp_chain_file)
    txn = Transaction("addr1", "c1", "sig", 123.0)
    blockchain.add_transaction(txn)
    blockchain.mine_pending_transactions()

    blockchain.reset_chain()
    assert len(blockchain.chain) == 1
    assert not blockchain.pending_transactions
