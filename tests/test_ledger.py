"""Tests for deterministic ledger replay and election state transitions."""
from __future__ import annotations

import dataclasses

import pytest

from blockchain.chain import Chain, ChainConfig, ChainError
from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.ledger import (
    LedgerError,
    LedgerState,
    apply_block,
    apply_transaction,
    replay_chain,
)
from blockchain.transaction import Transaction


def _config(network_id: str = "election-net") -> ChainConfig:
    return ChainConfig(
        network_id=network_id,
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


def _tx(key: str, nonce: int, tx_type: str, payload: dict, ts: float = 1.0) -> Transaction:
    return Transaction.create(
        tx_type, private_key=key, nonce=nonce, payload=payload, timestamp=ts
    )


def _next_nonce(chain: Chain, key: str) -> int:
    address = private_key_to_address(key)
    return chain.replay_state().nonces.get(address, 0)


def _mine(chain: Chain, miner_key: str, txs: list[Transaction], ts: float) -> None:
    chain.mine_block(miner_key, txs, timestamp=ts)


def test_full_election_lifecycle_and_replay_equivalence() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter_keys = [generate_private_key() for _ in range(3)]
    outsider_key = generate_private_key()

    chain = Chain.genesis(
        _config(),
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=100.0,
    )

    # Register three voters (officer nonces 0, 1, 2).
    register_txs = [
        _tx(
            officer_key,
            index,
            "register_voter",
            {"voter_id": f"voter-{index + 1}", "wallet_address": private_key_to_address(key)},
            ts=101.0,
        )
        for index, key in enumerate(voter_keys)
    ]
    _mine(chain, miner_key, register_txs, ts=101.0)
    state = chain.replay_state()
    assert len(state.voters) == 3
    assert state.wallets[private_key_to_address(voter_keys[0])] == "voter-1"

    # Duplicate voter id/wallet and non-officer registration are rejected.
    duplicate_voter = _tx(
        officer_key,
        3,
        "register_voter",
        {"voter_id": "voter-1", "wallet_address": "a" * 64},
    )
    with pytest.raises(ChainError, match="already registered"):
        _mine(chain, miner_key, [duplicate_voter], ts=102.0)
    outsider_register = _tx(
        outsider_key,
        0,
        "register_voter",
        {"voter_id": "voter-x", "wallet_address": "b" * 64},
    )
    with pytest.raises(ChainError, match="officer"):
        _mine(chain, miner_key, [outsider_register], ts=102.0)

    # Add candidates while not started (officer nonces 3, 4).
    _mine(
        chain,
        miner_key,
        [
            _tx(officer_key, 3, "add_candidate", {"candidate_id": "c1", "full_name": "Candidate One", "manifesto": "M1"}),
            _tx(officer_key, 4, "add_candidate", {"candidate_id": "c2", "full_name": "Candidate Two"}),
        ],
        ts=102.0,
    )
    assert set(chain.replay_state().candidates) == {"c1", "c2"}

    duplicate_candidate = _tx(
        officer_key, 5, "add_candidate", {"candidate_id": "c1", "full_name": "Duplicate"}
    )
    with pytest.raises(ChainError, match="already exists"):
        _mine(chain, miner_key, [duplicate_candidate], ts=103.0)

    # Voting before start is rejected and does not advance nonces.
    vote_before_start = _tx(
        voter_keys[0], 0, "vote", {"candidate_id": "c1", "election_id": "default"}
    )
    with pytest.raises(ChainError, match="active"):
        _mine(chain, miner_key, [vote_before_start], ts=103.0)

    # Start election (officer nonce 5).
    _mine(chain, miner_key, [_tx(officer_key, 5, "election_start", {})], ts=103.0)
    assert chain.replay_state().election_status == "active"

    # Candidates are locked once the election starts.
    late_candidate = _tx(
        officer_key, 6, "add_candidate", {"candidate_id": "c3", "full_name": "Late"}
    )
    with pytest.raises(ChainError, match="locked"):
        _mine(chain, miner_key, [late_candidate], ts=104.0)

    # Two valid votes in one block.
    _mine(
        chain,
        miner_key,
        [
            _tx(voter_keys[0], 0, "vote", {"candidate_id": "c1", "election_id": "default"}),
            _tx(voter_keys[1], 0, "vote", {"candidate_id": "c2", "election_id": "default"}),
        ],
        ts=104.0,
    )
    state = chain.replay_state()
    assert state.tallies == {"c1": 1, "c2": 1}
    assert state.total_votes == 2

    # Double vote, unregistered voter, and unknown candidate are rejected.
    with pytest.raises(ChainError, match="already voted"):
        _mine(
            chain,
            miner_key,
            [_tx(voter_keys[0], 1, "vote", {"candidate_id": "c2"})],
            ts=105.0,
        )
    with pytest.raises(ChainError, match="registered voter"):
        _mine(
            chain,
            miner_key,
            [_tx(outsider_key, 0, "vote", {"candidate_id": "c1"})],
            ts=105.0,
        )
    with pytest.raises(ChainError, match="unknown candidate"):
        _mine(
            chain,
            miner_key,
            [_tx(voter_keys[0], 1, "vote", {"candidate_id": "c-missing"})],
            ts=105.0,
        )
    with pytest.raises(ChainError, match="unknown election"):
        _mine(
            chain,
            miner_key,
            [_tx(voter_keys[0], 1, "vote", {"candidate_id": "c1", "election_id": "other"})],
            ts=105.0,
        )

    # Pause (officer nonce 6), reject vote while paused, resume (nonce 7), vote, end (nonce 8).
    _mine(chain, miner_key, [_tx(officer_key, 6, "election_pause", {})], ts=105.0)
    assert chain.replay_state().election_status == "paused"
    with pytest.raises(ChainError, match="active"):
        _mine(
            chain,
            miner_key,
            [_tx(voter_keys[2], 0, "vote", {"candidate_id": "c1"})],
            ts=106.0,
        )
    _mine(chain, miner_key, [_tx(officer_key, 7, "election_start", {})], ts=106.0)
    assert chain.replay_state().election_status == "active"
    _mine(
        chain,
        miner_key,
        [_tx(voter_keys[2], 0, "vote", {"candidate_id": "c1"})],
        ts=107.0,
    )
    _mine(chain, miner_key, [_tx(officer_key, 8, "election_end", {})], ts=107.0)
    assert chain.replay_state().election_status == "ended"

    # No votes or registrations after the election ended.
    with pytest.raises(ChainError, match="active"):
        _mine(
            chain,
            miner_key,
            [_tx(voter_keys[2], 1, "vote", {"candidate_id": "c2"})],
            ts=108.0,
        )
    with pytest.raises(ChainError, match="ended"):
        _mine(
            chain,
            miner_key,
            [
                _tx(
                    officer_key,
                    9,
                    "register_voter",
                    {"voter_id": "voter-late", "wallet_address": "c" * 64},
                )
            ],
            ts=108.0,
        )

    results = chain.replay_state().results()
    assert results == {
        "election_id": "default",
        "status": "ended",
        "total_votes": 3,
        "tallies": {"c1": 2, "c2": 1},
    }

    # Full replay equals incremental block-by-block application.
    full_state = replay_chain(chain.blocks, expected_network_id="election-net")
    incremental = LedgerState()
    for block in chain.blocks:
        incremental = apply_block(incremental, block)
    assert incremental == full_state
    assert len(full_state.nullifiers) == 3
    assert len(full_state.votes) == 3
    assert full_state.votes[0]["wallet_address"] == private_key_to_address(voter_keys[0])

    # Copies are independent snapshots.
    snapshot = full_state.copy()
    assert snapshot == full_state
    snapshot.officers.add("d" * 64)
    snapshot.tallies["c1"] = 99
    snapshot.votes[0]["candidate_id"] = "changed"
    assert snapshot != full_state
    assert full_state.tallies["c1"] == 2


def test_replay_rejects_forged_signatures_and_replayed_nonces() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    chain = Chain.genesis(
        _config("legacy-net"),
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=10.0,
    )
    tx = _tx(
        officer_key,
        0,
        "add_candidate",
        {"candidate_id": "c1", "full_name": "One"},
        ts=11.0,
    )
    state = chain.replay_state()
    apply_transaction(state, tx, height=1)
    assert state.candidates["c1"]["full_name"] == "One"

    with pytest.raises(LedgerError, match="nonce"):
        apply_transaction(state, tx, height=1)

    forged = dataclasses.replace(tx, payload={"candidate_id": "c2", "full_name": "Two"})
    with pytest.raises(LedgerError, match="signature"):
        apply_transaction(chain.replay_state(), forged)

    bad_shape = dataclasses.replace(tx, signature="not-hex")
    with pytest.raises(LedgerError, match="signature"):
        apply_transaction(chain.replay_state(), bad_shape)

    with pytest.raises(LedgerError, match="network id"):
        replay_chain(chain.blocks, expected_network_id="wrong-net")

    with pytest.raises(LedgerError, match="empty"):
        replay_chain([])


def test_officer_authorization_and_invalid_transitions() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    outsider_key = generate_private_key()
    chain = Chain.genesis(
        _config(),
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=10.0,
    )
    state = chain.replay_state()

    for tx_type, payload in [
        ("add_candidate", {"candidate_id": "c1", "full_name": "C"}),
        ("register_voter", {"voter_id": "v1", "wallet_address": "a" * 64}),
        ("election_start", {}),
        ("election_pause", {}),
        ("election_end", {}),
    ]:
        with pytest.raises(LedgerError, match="officer"):
            apply_transaction(
                state.copy(),
                _tx(outsider_key, 0, tx_type, payload),
                height=1,
            )

    with pytest.raises(LedgerError, match="cannot pause"):
        apply_transaction(
            state.copy(), _tx(officer_key, 0, "election_pause", {}), height=1
        )
    with pytest.raises(LedgerError, match="cannot end"):
        apply_transaction(
            state.copy(), _tx(officer_key, 0, "election_end", {}), height=1
        )
    started = state.copy()
    apply_transaction(started, _tx(officer_key, 0, "election_start", {}), height=1)
    assert started.election_status == "active"
    with pytest.raises(LedgerError, match="cannot start"):
        apply_transaction(
            started, _tx(officer_key, 1, "election_start", {}), height=2
        )

    # Invalid payloads are rejected.
    with pytest.raises(LedgerError, match="candidate_id"):
        apply_transaction(
            state.copy(),
            _tx(officer_key, 0, "add_candidate", {"full_name": "No ID"}),
            height=1,
        )
    with pytest.raises(LedgerError, match="wallet_address"):
        apply_transaction(
            state.copy(),
            _tx(officer_key, 0, "register_voter", {"voter_id": "v1", "wallet_address": "bad"}),
            height=1,
        )
