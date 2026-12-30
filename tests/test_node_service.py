"""Unit tests for the NodeService coordinator (no HTTP servers)."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from blockchain.block import mine_block as build_block
from blockchain.chain import Chain, ChainConfig
from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.node import (
    NodeError,
    NodeService,
    NodeValidationError,
    UnknownPeerError,
)
from blockchain.store import ChainStore
from blockchain.transaction import Transaction


def _config(network_id: str = "node-net") -> ChainConfig:
    return ChainConfig(
        network_id=network_id,
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


def _node(
    tmp_path: Path,
    name: str = "a",
    *,
    config: ChainConfig | None = None,
    token: str = "test-network-token",
    **kwargs,
) -> NodeService:
    return NodeService(
        tmp_path / name,
        chain_config=config or _config(),
        network_token=token,
        peer_timeout=0.05,
        **kwargs,
    )


def _tx(key: str, nonce: int, tx_type: str, payload: dict, ts: float = 100.0):
    return Transaction.create(
        tx_type, private_key=key, nonce=nonce, payload=payload, timestamp=ts
    )


def test_node_identity_and_chain_persist_across_restart(tmp_path: Path) -> None:
    node = _node(tmp_path)
    assert node.key_path == tmp_path / "a" / "node_key.json"
    assert node.key_path.is_file()
    initial_id = node.node_id
    assert initial_id == private_key_to_address(node.private_key)
    status = node.status()
    assert status["node_id"] == initial_id
    assert status["height"] == 0
    assert status["height"] == node.chain.height
    assert status["chain_valid"] is True
    assert status["config"]["network_id"] == "node-net"

    # Mining an empty block explicitly persists it and broadcasts to no peers.
    block = node.mine_once([], timestamp=150.0)
    assert block is not None
    assert block.height == 1
    assert node.store.blocks_path.is_file()
    assert node.status()["height"] == 1
    assert node.status()["tip_hash"] == block.hash
    # No mempool transactions left -> worker mining returns None.
    assert node.mine_once() is None

    # Restart keeps identity, height and tip.
    restarted = _node(tmp_path)
    assert restarted.node_id == initial_id
    assert restarted.chain.height == 1
    assert restarted.chain.tip_hash == block.hash
    assert restarted.status()["cumulative_work"] == node.chain.cumulative_work

    # A persisted chain from another network cannot be opened silently.
    with pytest.raises(NodeError, match="network"):
        _node(tmp_path, config=_config("other-net"))


def test_transaction_admission_dedupe_and_mining(tmp_path: Path) -> None:
    node = _node(tmp_path)
    # The genesis sender is the node itself; its genesis transaction used nonce 0.
    tx = _tx(
        node.private_key,
        1,
        "add_candidate",
        {"candidate_id": "c1", "full_name": "One"},
    )
    result = node.submit_transaction(tx)
    assert result == {"accepted": True, "duplicate": False, "txid": tx.txid}
    assert node.status()["mempool_size"] == 1
    payload = node.mempool_payload()
    assert payload["size"] == 1
    assert payload["transactions"][0]["txid"] == tx.txid

    # Duplicate gossip is deduped by txid.
    duplicate = node.submit_transaction(tx)
    assert duplicate["accepted"] is False
    assert duplicate["duplicate"] is True
    assert node.status()["mempool_size"] == 1

    # Nonce gap and malformed payloads are rejected.
    gap_tx = _tx(
        node.private_key,
        5,
        "add_candidate",
        {"candidate_id": "c2", "full_name": "Two"},
    )
    with pytest.raises(NodeValidationError, match="nonce"):
        node.submit_transaction(gap_tx)
    with pytest.raises(NodeValidationError):
        node.submit_transaction({"type": "vote"})

    block = node.mine_once(timestamp=160.0)
    assert block is not None
    assert block.height == 1
    assert len(block.transactions) == 1
    assert node.status()["mempool_size"] == 0
    assert "c1" in node.chain.replay_state().candidates

    # Resubmitting mined transaction is a deduplicated no-op.
    duplicate = node.submit_transaction(tx)
    assert duplicate["duplicate"] is True
    assert node.status()["mempool_size"] == 0


def test_chain_payload_pagination_and_validation(tmp_path: Path) -> None:
    node = _node(tmp_path, max_blocks_per_message=2)
    for index in range(3):
        node.mine_once([], timestamp=200.0 + index)
    assert node.chain.height == 3

    full = node.chain_payload(0)
    assert [block["height"] for block in full["blocks"]] == [0, 1]
    assert full["count"] == 2
    assert full["height"] == 3
    assert full["limit"] == 2
    assert full["node_id"] == node.node_id

    second = node.chain_payload(2)
    assert [block["height"] for block in second["blocks"]] == [2, 3]
    third = node.chain_payload(4)
    assert third["blocks"] == []
    assert third["count"] == 0

    with pytest.raises(ValueError):
        node.chain_payload(-1)
    with pytest.raises(ValueError):
        node.chain_payload(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        node.chain_payload(0, limit=0)

    payload = node.peers_payload()
    assert payload["node_id"] == node.node_id
    assert payload["peers"] == []


def test_unknown_peer_and_size_limits(tmp_path: Path) -> None:
    node = _node(
        tmp_path,
        max_tx_per_block=2,
        max_blocks_per_message=2,
        max_chain_length=4,
    )
    unknown = "b" * 64

    with pytest.raises(UnknownPeerError):
        node.receive_block({}, sender_node_id=unknown)
    node.peers.register_known_peer(unknown, "http://127.0.0.1:5001")
    assert node.peers.is_known_peer(unknown)
    with pytest.raises(NodeValidationError):
        node.receive_block({}, sender_node_id=unknown)
    with pytest.raises(UnknownPeerError):
        node.ingest_blocks_payload({"blocks": [{}]}, sender_node_id="c" * 64)

    # A well-formed block carrying 3 valid transactions still exceeds the
    # per-block transaction cap of 2.
    txs = [
        _tx(
            node.private_key,
            index,
            "add_candidate",
            {"candidate_id": f"c{index}", "full_name": f"C{index}"},
        )
        for index in range(3)
    ]
    big_block = build_block(
        height=1,
        previous_hash=node.chain.tip_hash,
        transactions=txs,
        difficulty=node.chain.next_difficulty,
        miner_private_key=node.private_key,
        timestamp=300.0,
    )
    with pytest.raises(NodeValidationError, match="limit is 2"):
        node.receive_block(big_block.to_dict(), sender_node_id=unknown)
    with pytest.raises(NodeValidationError, match="too many blocks"):
        node.ingest_blocks_payload(
            {"blocks": [{}, {}, {}]}, sender_node_id=unknown
        )
    assert node.chain.height == 0

    # Maximum chain length is enforced on adoption.
    short_limit_node = _node(tmp_path / "short", max_chain_length=1)
    empty_block = build_block(
        height=1,
        previous_hash=short_limit_node.chain.tip_hash,
        transactions=[],
        difficulty=short_limit_node.chain.next_difficulty,
        miner_private_key=short_limit_node.private_key,
        timestamp=301.0,
    )
    with pytest.raises(NodeValidationError, match="maximum length"):
        short_limit_node.adopt_chain_blocks(
            [short_limit_node.chain.blocks[0], empty_block]
        )
    assert short_limit_node.chain.height == 0


def test_adopt_rejects_tampered_and_invalid_ledger_longest_chains(
    tmp_path: Path,
) -> None:
    node = _node(tmp_path)
    tx1 = _tx(
        node.private_key,
        1,
        "add_candidate",
        {"candidate_id": "c1", "full_name": "One"},
    )
    block1 = build_block(
        height=1,
        previous_hash=node.chain.tip_hash,
        transactions=[tx1],
        difficulty=node.chain.next_difficulty,
        miner_private_key=node.private_key,
        timestamp=400.0,
    )
    # Even though this chain has more work, a tampered PoW nonce/signature is
    # rejected without changing local state.
    tampered = dataclasses.replace(block1, nonce=block1.nonce + 1)
    with pytest.raises(NodeValidationError, match="signature|hash|block"):
        node.adopt_chain_blocks([node.chain.blocks[0], tampered])
    assert node.chain.height == 0

    # A structurally valid block whose transaction violates ledger rules
    # (duplicate candidate id) is also rejected.
    tx2 = _tx(
        node.private_key,
        2,
        "add_candidate",
        {"candidate_id": "c1", "full_name": "Duplicate"},
    )
    bad_block2 = build_block(
        height=2,
        previous_hash=block1.hash,
        transactions=[tx2],
        difficulty=node.chain.next_difficulty,
        miner_private_key=node.private_key,
        timestamp=401.0,
    )
    with pytest.raises(NodeValidationError, match="already exists|ledger"):
        node.adopt_chain_blocks([node.chain.blocks[0], block1, bad_block2])
    assert node.chain.height == 0

    # A valid longer chain is adopted.
    result = node.adopt_chain_blocks([node.chain.blocks[0], block1])
    assert result["accepted"] is True
    assert result["height"] == 1
    assert node.chain.tip_hash == block1.hash


def test_sync_failure_tracks_backoff(tmp_path: Path) -> None:
    now = [1000.0]
    node = _node(
        tmp_path,
        peers=["http://127.0.0.1:1"],
        clock=lambda: now[0],
    )
    first = node.sync_once()
    assert first["checked"] == 1
    assert first["adopted"] == 0
    record = node.peers.get("http://127.0.0.1:1")
    assert record is not None
    assert record.consecutive_failures == 1
    assert record.next_attempt_at == 1000.5

    # Still in backoff: peer is skipped entirely.
    second = node.sync_once()
    assert second["checked"] == 0

    now[0] = 1001.0
    third = node.sync_once()
    assert third["checked"] == 1
    record = node.peers.get("http://127.0.0.1:1")
    assert record is not None
    assert record.consecutive_failures == 2
    assert record.next_attempt_at == 1002.0


def test_handle_peer_registration_requires_matching_identity(tmp_path: Path) -> None:
    node = _node(tmp_path)
    peer_id = "d" * 64
    response = node.handle_peer_registration(
        peer_id, {"node_id": peer_id, "url": "http://127.0.0.1:5002/"}
    )
    assert response["node_id"] == node.node_id
    assert node.peers.is_known_peer(peer_id)
    assert node.peers.url_for_node(peer_id) == "http://127.0.0.1:5002"

    with pytest.raises(NodeValidationError, match="match"):
        node.handle_peer_registration(peer_id, {"node_id": "e" * 64})
    with pytest.raises(NodeValidationError, match="URL|url"):
        node.handle_peer_registration(peer_id, {"url": "ftp://bad"})
    with pytest.raises(NodeValidationError, match="url"):
        node.handle_peer_registration(peer_id, {"url": 123})
    with pytest.raises(NodeValidationError):
        node.handle_peer_registration(peer_id, "not-an-object")  # type: ignore[arg-type]


def _shared_active_chain() -> tuple[Chain, dict[str, str]]:
    """Build a common active-election chain for fork tests."""
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter1 = generate_private_key()
    voter2 = generate_private_key()
    config = _config("fork-net")
    chain = Chain.genesis(
        config,
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=10.0,
    )
    setup = [
        _tx(officer_key, 0, "add_candidate", {"candidate_id": "c1", "full_name": "One"}, 11.0),
        _tx(officer_key, 1, "add_candidate", {"candidate_id": "c2", "full_name": "Two"}, 11.0),
        _tx(
            officer_key,
            2,
            "register_voter",
            {"voter_id": "v1", "wallet_address": private_key_to_address(voter1)},
            11.0,
        ),
        _tx(
            officer_key,
            3,
            "register_voter",
            {"voter_id": "v2", "wallet_address": private_key_to_address(voter2)},
            11.0,
        ),
        _tx(officer_key, 4, "election_start", {}, 11.0),
    ]
    chain.mine_block(miner_key, setup, timestamp=11.0)
    return chain, {"officer": officer_key, "voter1": voter1, "voter2": voter2}


def _node_with_chain(
    tmp_path: Path, name: str, chain: Chain
) -> NodeService:
    data_dir = tmp_path / name
    store = ChainStore(data_dir / "chain")
    store.initialize(chain)
    return NodeService(
        data_dir,
        chain_config=chain.config,
        network_token="test-network-token",
        peer_timeout=0.05,
    )


def test_fork_reorg_readds_orphaned_transaction_and_updates_state(
    tmp_path: Path,
) -> None:
    base_chain, keys = _shared_active_chain()
    node_a = _node_with_chain(tmp_path, "a", base_chain)
    node_b = _node_with_chain(tmp_path, "b", base_chain)
    assert node_a.chain.tip_hash == node_b.chain.tip_hash

    vote1 = _tx(
        keys["voter1"], 0, "vote", {"candidate_id": "c1", "election_id": "default"}, 20.0
    )
    vote2 = _tx(
        keys["voter2"], 0, "vote", {"candidate_id": "c2", "election_id": "default"}, 21.0
    )

    # Fork A: one block with voter1's vote.
    block_a = node_a.mine_once([vote1], broadcast=False, timestamp=20.0)
    assert block_a is not None
    # Fork B: two blocks (vote2 + empty) -> strictly more cumulative work.
    block_b1 = node_b.mine_once([vote2], broadcast=False, timestamp=21.0)
    block_b2 = node_b.mine_once([], broadcast=False, timestamp=22.0)
    assert block_b1 is not None and block_b2 is not None
    assert node_b.chain.cumulative_work > node_a.chain.cumulative_work

    # A adopts B's heavier valid chain; vote1 is orphaned and returned to the
    # mempool because it is still valid on the new chain.
    result = node_a.adopt_chain_blocks(node_b.chain.blocks)
    assert result["accepted"] is True
    assert result["reorg"] is True
    assert result["common_ancestor_height"] == base_chain.height
    assert result["orphaned_transactions"] == 1
    assert result["readded_transactions"] == 1
    assert node_a.chain.tip_hash == node_b.chain.tip_hash
    assert node_a.status()["stats"]["reorgs"] == 1
    assert node_a.chain.replay_state().tallies == {"c1": 0, "c2": 1}
    assert node_a.mempool.get(vote1.txid) is not None
    assert node_a.mempool.get(vote2.txid) is None

    # The orphaned vote can be mined into the next block on the canonical chain.
    block_a2 = node_a.mine_once(broadcast=False, timestamp=23.0)
    assert block_a2 is not None
    assert block_a2.height == base_chain.height + 3
    assert {tx.txid for tx in block_a2.transactions} == {vote1.txid}
    state = node_a.chain.replay_state()
    assert state.tallies == {"c1": 1, "c2": 1}
    assert state.total_votes == 2
    assert node_a.status()["mempool_size"] == 0

    # A shorter/equal-work candidate is not adopted.
    shorter = node_a.adopt_chain_blocks(base_chain.blocks)
    assert shorter["accepted"] is False
    assert node_a.chain.tip_hash == block_a2.hash
