"""Tests for the validated pending-transaction mempool."""
from __future__ import annotations

import dataclasses

import pytest

from blockchain.chain import Chain, ChainConfig
from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.mempool import Mempool, MempoolError
from blockchain.transaction import Transaction


def _config() -> ChainConfig:
    return ChainConfig(
        network_id="mempool-net",
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


def _tx(
    key: str,
    nonce: int,
    tx_type: str,
    payload: dict,
    timestamp: float = 100.0,
) -> Transaction:
    return Transaction.create(
        tx_type,
        private_key=key,
        nonce=nonce,
        payload=payload,
        timestamp=timestamp,
    )


def _genesis(active: bool = True, voter_count: int = 3):
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter_keys = [generate_private_key() for _ in range(voter_count)]
    chain = Chain.genesis(
        _config(),
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=50.0,
    )
    setup = [
        _tx(officer_key, 0, "add_candidate", {"candidate_id": "c1", "full_name": "One"}),
        _tx(officer_key, 1, "add_candidate", {"candidate_id": "c2", "full_name": "Two"}),
    ]
    for index, key in enumerate(voter_keys):
        setup.append(
            _tx(
                officer_key,
                2 + index,
                "register_voter",
                {
                    "voter_id": f"voter-{index + 1}",
                    "wallet_address": private_key_to_address(key),
                },
            )
        )
    chain.mine_block(miner_key, setup, timestamp=51.0)
    officer_nonce = 2 + voter_count
    if active:
        chain.mine_block(
            miner_key,
            [_tx(officer_key, officer_nonce, "election_start", {})],
            timestamp=52.0,
        )
        officer_nonce += 1
    keys = {
        "miner": miner_key,
        "officer": officer_key,
        "voters": voter_keys,
        "officer_nonce": officer_nonce,
        "outsider": generate_private_key(),
    }
    return chain, keys


def test_admit_validates_rules_nonce_order_and_duplicates() -> None:
    chain, keys = _genesis()
    base = chain.replay_state()
    next_height = chain.height + 1
    mempool = Mempool()

    voter1, voter2 = keys["voters"][0], keys["voters"][1]
    vote1 = _tx(
        voter1, 0, "vote", {"candidate_id": "c1", "election_id": "default"}, 60.0
    )
    vote2 = _tx(
        voter2, 0, "vote", {"candidate_id": "c2", "election_id": "default"}, 61.0
    )

    assert mempool.add(vote1, base, next_height=next_height) is vote1
    assert len(mempool) == 1
    assert vote1.txid in mempool
    assert mempool.transactions() == [vote1]

    with pytest.raises(MempoolError, match="already in mempool"):
        mempool.add(vote1, base, next_height=next_height)

    # Same voter cannot vote twice even before the first vote is mined.
    double_vote = _tx(
        voter1, 1, "vote", {"candidate_id": "c2", "election_id": "default"}, 62.0
    )
    with pytest.raises(MempoolError, match="already voted"):
        mempool.add(double_vote, base, next_height=next_height)

    # Nonce gap is rejected; strict nonce ordering is enforced per sender.
    gap_vote = _tx(
        voter2, 1, "vote", {"candidate_id": "c1", "election_id": "default"}, 63.0
    )
    with pytest.raises(MempoolError, match="invalid nonce"):
        mempool.add(gap_vote, base, next_height=next_height)
    assert mempool.add(vote2, base, next_height=next_height) is vote2
    assert mempool.transactions() == [vote1, vote2]

    # Unregistered wallet, unknown candidate, unknown election.
    outsider_vote = _tx(keys["outsider"], 0, "vote", {"candidate_id": "c1"})
    with pytest.raises(MempoolError, match="registered voter"):
        mempool.add(outsider_vote, base, next_height=next_height)
    unknown_candidate = _tx(voter2, 1, "vote", {"candidate_id": "missing"})
    with pytest.raises(MempoolError, match="unknown candidate"):
        mempool.add(unknown_candidate, base, next_height=next_height)
    unknown_election = _tx(
        voter2, 1, "vote", {"candidate_id": "c1", "election_id": "other"}
    )
    with pytest.raises(MempoolError, match="unknown election"):
        mempool.add(unknown_election, base, next_height=next_height)

    # Forged signature and genesis transaction are rejected.
    forged = dataclasses.replace(vote1, payload={"candidate_id": "c2"})
    with pytest.raises(MempoolError, match="signature"):
        mempool.add(forged, base, next_height=next_height)
    bad_shape = dataclasses.replace(vote1, signature="00" * 64)
    with pytest.raises(MempoolError, match="signature"):
        mempool.add(bad_shape, base, next_height=next_height)
    genesis_tx = chain.blocks[0].transactions[0]
    with pytest.raises(MempoolError, match="genesis"):
        mempool.add(genesis_tx, base, next_height=next_height)

    # Remove operations.
    assert mempool.remove(vote1.txid) is vote1
    assert mempool.remove(vote1.txid) is None
    assert mempool.transactions() == [vote2]
    assert mempool.remove_many([vote2]) == 1
    assert len(mempool) == 0


def test_pending_state_transitions_are_projected_in_order() -> None:
    chain, keys = _genesis(active=False)
    base = chain.replay_state()
    next_height = chain.height + 1
    mempool = Mempool()
    officer = keys["officer"]
    voter = keys["voters"][0]
    nonce = keys["officer_nonce"]

    # Votes are rejected while election is not_started.
    vote = _tx(voter, 0, "vote", {"candidate_id": "c1"}, 70.0)
    with pytest.raises(MempoolError, match="active"):
        mempool.add(vote, base, next_height=next_height)

    # Candidates are locked once a pending election_start is projected.
    start = _tx(officer, nonce, "election_start", {}, 71.0)
    assert mempool.add(start, base, next_height=next_height) is start

    locked_candidate = _tx(
        officer,
        nonce + 1,
        "add_candidate",
        {"candidate_id": "late", "full_name": "Late"},
        72.0,
    )
    with pytest.raises(MempoolError, match="locked"):
        mempool.add(locked_candidate, base, next_height=next_height)

    # A vote is valid once the pending start makes the projected state active.
    assert mempool.add(vote, base, next_height=next_height) is vote

    # Officer nonce gap and reuse are rejected against projected pending txs.
    gap = _tx(officer, nonce + 2, "election_pause", {}, 73.0)
    with pytest.raises(MempoolError, match="invalid nonce"):
        mempool.add(gap, base, next_height=next_height)
    reused = _tx(
        officer,
        nonce,
        "election_pause",
        {},
        74.0,
    )
    with pytest.raises(MempoolError, match="invalid nonce"):
        mempool.add(reused, base, next_height=next_height)

    pause = _tx(officer, nonce + 1, "election_pause", {}, 75.0)
    assert mempool.add(pause, base, next_height=next_height) is pause

    # After a pending pause, further votes are projected as invalid.
    second_voter = keys["voters"][1]
    vote_after_pause = _tx(
        second_voter, 0, "vote", {"candidate_id": "c1"}, 76.0
    )
    with pytest.raises(MempoolError, match="active"):
        mempool.add(vote_after_pause, base, next_height=next_height)


def test_ttl_eviction_size_limit_and_revalidation() -> None:
    chain, keys = _genesis(voter_count=3)
    base = chain.replay_state()
    next_height = chain.height + 1
    now = [1000.0]
    mempool = Mempool(max_size=2, ttl_seconds=10.0, clock=lambda: now[0])

    votes = [
        _tx(keys["voters"][i], 0, "vote", {"candidate_id": "c1"}, 100.0 + i)
        for i in range(3)
    ]
    assert mempool.add(votes[0], base, next_height=next_height, now=1000.0) is votes[0]
    assert mempool.add(votes[1], base, next_height=next_height, now=1000.0) is votes[1]
    with pytest.raises(MempoolError, match="full"):
        mempool.add(votes[2], base, next_height=next_height, now=1000.0)

    # Not yet expired.
    assert mempool.purge(now=1005.0) == 0
    assert len(mempool) == 2

    # At t+10.1 both entries are expired and purged by the next operation.
    now[0] = 1010.1
    assert mempool.purge() == 2
    assert len(mempool) == 0
    assert mempool.add(votes[2], base, next_height=next_height, now=1010.1) is votes[2]

    # Simulate a block containing votes[2] being mined: revalidation drops it.
    mined = chain.mine_block(keys["miner"], [votes[2]], timestamp=110.0)
    assert mined.height == chain.height
    dropped = mempool.revalidate(
        chain.replay_state(), next_height=chain.height + 1, now=1010.1
    )
    assert [tx.txid for tx in dropped] == [votes[2].txid]
    assert len(mempool) == 0

    # Re-adding the mined transaction is rejected against the updated state.
    with pytest.raises(MempoolError, match="nonce|already voted"):
        mempool.add(votes[2], chain.replay_state(), next_height=chain.height + 1)

    # A pending transaction invalidated by a chain change is also dropped.
    assert mempool.add(votes[1], base, next_height=next_height, now=1010.1) is votes[1]
    mined_other = chain.mine_block(keys["miner"], [votes[1]], timestamp=111.0)
    assert mined_other.height == chain.height
    dropped = mempool.revalidate(
        chain.replay_state(), next_height=chain.height + 1, now=1010.1
    )
    assert [tx.txid for tx in dropped] == [votes[1].txid]
    assert len(mempool) == 0


def test_mempool_validates_configuration_and_clear() -> None:
    with pytest.raises(ValueError):
        Mempool(max_size=0)
    with pytest.raises(ValueError):
        Mempool(ttl_seconds=0)

    chain, keys = _genesis(voter_count=1)
    base = chain.replay_state()
    mempool = Mempool()
    vote = _tx(keys["voters"][0], 0, "vote", {"candidate_id": "c1"})
    mempool.add(vote, base, next_height=chain.height + 1)
    with pytest.raises(MempoolError):
        mempool.add("not a transaction", base, next_height=chain.height + 1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        mempool.transactions(limit=-1)
    mempool.clear()
    assert len(mempool) == 0
