"""Tests for blocks, PoW/difficulty retargeting, chain validation, and forks."""
from __future__ import annotations

import dataclasses

import pytest

from blockchain.block import Block, BlockError, ZERO_HASH, mine_block
from blockchain.chain import (
    Chain,
    ChainConfig,
    ChainError,
    cumulative_work,
    next_difficulty,
    validate_chain,
)
from blockchain.crypto import (
    generate_private_key,
    private_key_to_address,
)
from blockchain.ledger import LedgerError, replay_chain
from blockchain.transaction import Transaction


def _tx(key: str, nonce: int, tx_type: str, payload: dict, ts: float = 1.0) -> Transaction:
    return Transaction.create(
        tx_type, private_key=key, nonce=nonce, payload=payload, timestamp=ts
    )


def _base_config(**overrides) -> ChainConfig:
    defaults = dict(
        network_id="test-net",
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )
    defaults.update(overrides)
    return ChainConfig(**defaults)


def test_genesis_chain_creation_and_params() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    config = _base_config(initial_difficulty=1)
    chain = Chain.genesis(config, miner_key, timestamp=100.0)

    assert chain.height == 0
    assert chain.tip.height == 0
    assert chain.tip.previous_hash == ZERO_HASH
    assert chain.tip.difficulty == 1
    assert chain.tip.work == 16
    assert chain.cumulative_work == 16
    assert chain.tip.hash.startswith("0")
    chain.validate()
    state = chain.replay_state()
    assert state.network_id == "test-net"
    assert private_key_to_address(miner_key) in state.officers

    with_officer = Chain.genesis(
        config,
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=100.0,
    )
    assert private_key_to_address(officer_key) in with_officer.replay_state().officers


@pytest.mark.parametrize(
    "overrides",
    [
        {"network_id": ""},
        {"initial_difficulty": -1},
        {"retarget_interval": 0},
        {"target_block_time": 0},
        {"min_difficulty": -1},
        {"min_difficulty": 2, "max_difficulty": 1, "initial_difficulty": 2},
        {"initial_difficulty": 5, "max_difficulty": 4},
    ],
)
def test_chain_config_validation(overrides: dict) -> None:
    with pytest.raises(ValueError):
        _base_config(**overrides)


def test_mine_block_links_and_validates() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter_key = generate_private_key()
    config = _base_config(network_id="mine-net")
    chain = Chain.genesis(config, miner_key, officers=[private_key_to_address(officer_key)], timestamp=10.0)

    register = _tx(
        officer_key,
        0,
        "register_voter",
        {"voter_id": "voter-1", "wallet_address": private_key_to_address(voter_key)},
        ts=11.0,
    )
    block = chain.mine_block(miner_key, [register], timestamp=11.0)
    assert block.height == 1
    assert block.previous_hash == chain.blocks[0].hash
    assert block.tx_count == 1
    assert block.merkle_root != ""
    assert chain.cumulative_work == 2
    chain.validate()
    assert chain.replay_state().voters == {
        "voter-1": private_key_to_address(voter_key)
    }


def test_block_and_transaction_tampering_is_detected() -> None:
    miner_key = generate_private_key()
    config = _base_config()
    chain = Chain.genesis(config, miner_key, timestamp=10.0)
    block = chain.mine_block(miner_key, [], timestamp=11.0)

    tampered_timestamp = dataclasses.replace(block, timestamp=block.timestamp + 1)
    with pytest.raises(BlockError):
        tampered_timestamp.verify()
    with pytest.raises(BlockError):
        Block.from_dict(tampered_timestamp.to_dict())

    tampered_merkle = dataclasses.replace(block, merkle_root="f" * 64)
    with pytest.raises(BlockError, match="merkle_root"):
        tampered_merkle.verify()

    tampered_count = dataclasses.replace(block, tx_count=1)
    with pytest.raises(BlockError, match="tx_count"):
        tampered_count.verify()

    tampered_miner = dataclasses.replace(block, miner="f" * 64)
    with pytest.raises(BlockError, match="signature|identity"):
        tampered_miner.verify()

    bad_dict = block.to_dict()
    bad_dict["timestamp"] = block.timestamp + 5
    with pytest.raises(BlockError, match="hash"):
        Block.from_dict(bad_dict)

    # Valid tx in block, then tamper its payload: Merkle root no longer matches.
    tx = Transaction.create(
        "add_candidate",
        private_key=miner_key,
        nonce=1,
        payload={"candidate_id": "c1", "full_name": "C1"},
        timestamp=12.0,
    )
    block2 = chain.mine_block(miner_key, [tx], timestamp=12.0)
    tampered_txs = (dataclasses.replace(tx, payload={"candidate_id": "c2", "full_name": "C2"}),)
    tampered_block = dataclasses.replace(block2, transactions=tampered_txs)
    with pytest.raises(BlockError, match="merkle_root"):
        tampered_block.verify()


def test_wrong_difficulty_and_broken_link_rejected() -> None:
    miner_key = generate_private_key()
    config = _base_config(initial_difficulty=1)
    chain = Chain.genesis(config, miner_key, timestamp=10.0)

    wrong_pow = mine_block(
        height=1,
        previous_hash=chain.tip_hash,
        transactions=[],
        difficulty=0,
        miner_private_key=miner_key,
        timestamp=11.0,
    )
    with pytest.raises(ChainError, match="difficulty"):
        chain.add_block(wrong_pow)

    wrong_height = mine_block(
        height=2,
        previous_hash=chain.tip_hash,
        transactions=[],
        difficulty=1,
        miner_private_key=miner_key,
        timestamp=11.0,
    )
    with pytest.raises(ChainError, match="height"):
        chain.add_block(wrong_height)

    wrong_link = mine_block(
        height=1,
        previous_hash="a" * 64,
        transactions=[],
        difficulty=1,
        miner_private_key=miner_key,
        timestamp=11.0,
    )
    with pytest.raises(ChainError, match="link"):
        chain.add_block(wrong_link)


def test_difficulty_retarget_uses_medians_and_clamped_bounds() -> None:
    miner_key = generate_private_key()
    config = ChainConfig(
        network_id="retarget-net",
        initial_difficulty=0,
        retarget_interval=3,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=3,
    )
    chain = Chain.genesis(config, miner_key, timestamp=0.0)
    # Non-retarget heights keep the current difficulty.
    assert chain.next_difficulty == 0
    chain.mine_block(miner_key, [], timestamp=1.0)
    chain.mine_block(miner_key, [], timestamp=2.0)
    # First retarget at height 3: blocks were mined far too fast -> +1.
    assert chain.next_difficulty == 1
    chain.mine_block(miner_key, [], timestamp=100.0)
    assert chain.next_difficulty == 1
    chain.mine_block(miner_key, [], timestamp=101.0)
    chain.mine_block(miner_key, [], timestamp=102.0)
    # Second retarget at height 6: median recent (101) - median older (1) > 2x expected -> -1.
    assert chain.next_difficulty == 0
    chain.mine_block(miner_key, [], timestamp=103.0)
    chain.validate()

    # Max/min clamps: fast blocks cannot exceed max_difficulty.
    clamped_max = ChainConfig(
        network_id="clamp-max",
        initial_difficulty=0,
        retarget_interval=2,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=1,
    )
    chain_max = Chain.genesis(clamped_max, miner_key, timestamp=0.0)
    chain_max.mine_block(miner_key, [], timestamp=0.1)
    assert chain_max.next_difficulty == 1
    chain_max.mine_block(miner_key, [], timestamp=0.2)
    chain_max.mine_block(miner_key, [], timestamp=0.3)
    assert chain_max.next_difficulty == 1

    # Min clamp: slow blocks cannot go below min_difficulty.
    clamped_min = ChainConfig(
        network_id="clamp-min",
        initial_difficulty=1,
        retarget_interval=2,
        target_block_time=10.0,
        min_difficulty=1,
        max_difficulty=3,
    )
    chain_min = Chain.genesis(clamped_min, miner_key, timestamp=0.0)
    chain_min.mine_block(miner_key, [], timestamp=100.0)
    # First retarget at height 2: elapsed median(100) - 0 = 100 > 2x expected 10 -> -1 clamped to 1.
    assert chain_min.next_difficulty == 1


def test_validate_chain_rejects_bad_genesis_and_network_mismatch() -> None:
    miner_key = generate_private_key()
    config = _base_config(network_id="net-a")
    chain = Chain.genesis(config, miner_key, timestamp=1.0)

    with pytest.raises(ChainError, match="genesis"):
        validate_chain(chain.blocks, config, expected_genesis_hash="f" * 64)

    other_config = _base_config(network_id="net-b")
    with pytest.raises(ChainError, match="ledger"):
        validate_chain(chain.blocks, other_config)

    with pytest.raises(LedgerError, match="network id"):
        replay_chain(chain.blocks, expected_network_id="net-b")


def test_replace_chain_prefers_more_work_and_returns_orphans() -> None:
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter_key = generate_private_key()
    config = _base_config()
    base = Chain.genesis(
        config,
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=1000.0,
    )
    register = _tx(
        officer_key,
        0,
        "register_voter",
        {"voter_id": "v1", "wallet_address": private_key_to_address(voter_key)},
        ts=1001.0,
    )
    base.mine_block(miner_key, [register], timestamp=1001.0)

    old_chain = Chain(list(base.blocks), config)
    new_chain = Chain(list(base.blocks), config)
    old_tx = _tx(
        officer_key,
        1,
        "add_candidate",
        {"candidate_id": "c-old", "full_name": "Old"},
        ts=1002.0,
    )
    new_tx = _tx(
        officer_key,
        1,
        "add_candidate",
        {"candidate_id": "c-new", "full_name": "New"},
        ts=1002.0,
    )
    old_chain.mine_block(miner_key, [old_tx], timestamp=1002.0)
    new_chain.mine_block(miner_key, [new_tx], timestamp=1002.0)
    new_chain.mine_block(miner_key, [], timestamp=1003.0)

    # Shorter chain is rejected.
    shorter = old_chain.replace_chain([base.blocks[0]])
    assert shorter.accepted is False
    assert shorter.orphaned_transactions == ()
    assert old_chain.height == 2

    # Longer chain (more cumulative work) wins and old branch tx is orphaned.
    result = old_chain.replace_chain(new_chain.blocks)
    assert result.accepted is True
    assert result.common_ancestor_height == 1
    assert [tx.txid for tx in result.orphaned_transactions] == [old_tx.txid]
    assert old_chain.tip_hash == new_chain.tip_hash
    assert old_chain.cumulative_work == cumulative_work(new_chain.blocks)
    assert old_chain.replay_state().candidates.keys() == {"c-new"}

    # A different genesis cannot replace the chain.
    other_genesis = Chain.genesis(config, miner_key, timestamp=9999.0)
    with pytest.raises(ChainError, match="genesis"):
        old_chain.replace_chain(other_genesis.blocks)


def test_replace_chain_tie_breaks_by_lexicographic_tip_hash() -> None:
    miner_key = generate_private_key()
    config = _base_config()
    genesis_blocks = list(Chain.genesis(config, miner_key, timestamp=100.0).blocks)
    current = Chain(list(genesis_blocks), config)
    current.mine_block(miner_key, [], timestamp=5000.0)
    current_tip = current.tip_hash

    better = None
    worse = None
    for ts in range(6000, 7000):
        candidate = Chain(list(genesis_blocks), config)
        block = candidate.mine_block(miner_key, [], timestamp=float(ts))
        if block.hash < current_tip and better is None:
            better = list(candidate.blocks)
        if block.hash > current_tip and worse is None:
            worse = list(candidate.blocks)
        if better is not None and worse is not None:
            break
    assert better is not None and worse is not None
    assert cumulative_work(better) == current.cumulative_work

    rejected = current.replace_chain(worse)
    assert rejected.accepted is False
    accepted = current.replace_chain(better)
    assert accepted.accepted is True
    assert accepted.common_ancestor_height == 0
    assert current.tip_hash == better[-1].hash


def test_invalid_longest_chain_attack_is_rejected() -> None:
    miner_key = generate_private_key()
    config = _base_config()
    chain = Chain.genesis(config, miner_key, timestamp=100.0)
    current = Chain(list(chain.blocks), config)
    attacker = Chain(list(chain.blocks), config)
    attacker.mine_block(miner_key, [], timestamp=101.0)
    attacker.mine_block(miner_key, [], timestamp=102.0)

    bad_blocks = list(attacker.blocks)
    bad_blocks[1] = dataclasses.replace(bad_blocks[1], timestamp=999.0)
    assert cumulative_work(bad_blocks) > current.cumulative_work
    with pytest.raises(ChainError, match="invalid candidate chain"):
        current.replace_chain(bad_blocks)
    assert current.tip_hash == chain.tip_hash
