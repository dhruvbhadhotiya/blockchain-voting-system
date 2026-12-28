"""Tests for crash-safe append-only chain storage."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from blockchain.chain import Chain, ChainConfig
from blockchain.codec import canonical_json
from blockchain.crypto import generate_private_key
from blockchain.store import (
    BLOCKS_FILENAME,
    META_FILENAME,
    ChainStore,
    ChainStoreError,
)


def _config(network_id: str = "store-net") -> ChainConfig:
    return ChainConfig(
        network_id=network_id,
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


def _chain_with_blocks(miner_key: str, count: int, *, start: float = 100.0) -> Chain:
    chain = Chain.genesis(_config(), miner_key, timestamp=start)
    for index in range(1, count):
        chain.mine_block(miner_key, [], timestamp=start + index)
    return chain


def _hashes(chain: Chain) -> list[str]:
    return [block.hash for block in chain.blocks]


def test_initialize_append_load_and_reset(tmp_path: Path) -> None:
    miner_key = generate_private_key()
    chain = _chain_with_blocks(miner_key, 2)
    store = ChainStore(tmp_path / "data")

    store.initialize(chain)
    assert store.blocks_path.is_file()
    assert store.meta_path.is_file()
    assert store.blocks_path.name == BLOCKS_FILENAME
    assert store.meta_path.name == META_FILENAME

    with pytest.raises(ChainStoreError, match="already initialized"):
        store.initialize(chain)

    loaded = store.load()
    assert _hashes(loaded) == _hashes(chain)
    assert loaded.config == chain.config
    assert store.last_recovery is None

    # Append a new block through the store.
    new_block = chain.mine_block(miner_key, [], timestamp=200.0)
    store.append_block(new_block)
    reloaded = store.load()
    assert reloaded.height == 2
    assert reloaded.tip_hash == new_block.hash

    # Wrong height is rejected.
    with pytest.raises(ChainStoreError, match="height"):
        store.append_block(chain.blocks[1])

    # Reset replaces the chain atomically and clears recovery state.
    replacement = _chain_with_blocks(miner_key, 1, start=900.0)
    store.reset(replacement)
    reset_loaded = store.load()
    assert reset_loaded.height == 0
    assert reset_loaded.tip_hash == replacement.tip_hash
    assert store.last_recovery is None


def test_load_recovers_truncated_final_line(tmp_path: Path) -> None:
    miner_key = generate_private_key()
    chain = _chain_with_blocks(miner_key, 3)
    store = ChainStore(tmp_path / "data")
    store.initialize(chain)

    raw = store.blocks_path.read_bytes()
    store.blocks_path.write_bytes(raw[:-25])  # simulate a torn final write

    recovered = store.load()
    assert store.last_recovery is not None
    assert store.last_recovery["dropped_corrupt_tail"] is True
    assert recovered.height == 1
    assert _hashes(recovered) == _hashes(chain)[:2]

    # The log is truncated and metadata refreshed, so a subsequent load is clean.
    clean = store.load()
    assert store.last_recovery is None
    assert _hashes(clean) == _hashes(recovered)
    assert store.blocks_path.read_bytes().endswith(b"\n")


def test_load_recovers_corrupt_final_line_and_stale_metadata(tmp_path: Path) -> None:
    miner_key = generate_private_key()
    chain = _chain_with_blocks(miner_key, 3)
    store = ChainStore(tmp_path / "data")
    store.initialize(chain)

    lines = store.blocks_path.read_bytes().splitlines()
    lines[-1] = b'{"this is": "not a block"}'
    store.blocks_path.write_bytes(b"\n".join(lines) + b"\n")

    recovered = store.load()
    assert store.last_recovery is not None
    assert recovered.height == 1
    assert _hashes(recovered) == _hashes(chain)[:2]
    meta = json.loads(store.meta_path.read_text(encoding="utf-8"))
    assert meta["block_count"] == 2
    assert meta["tip_hash"] == chain.blocks[1].hash

    # Crash between block append and metadata update: stale checkpoint is refreshed.
    fresh = ChainStore(tmp_path / "stale")
    fresh.initialize(Chain.genesis(_config(), miner_key, timestamp=100.0))
    complete_blocks = _chain_with_blocks(miner_key, 2)
    fresh.blocks_path.write_bytes(
        "".join(canonical_json(block.to_dict()) + "\n" for block in complete_blocks.blocks).encode("utf-8")
    )
    repaired = fresh.load()
    assert fresh.last_recovery is None
    assert repaired.height == 1
    assert json.loads(fresh.meta_path.read_text(encoding="utf-8"))["block_count"] == 2


def test_load_rejects_middle_corruption_and_bad_metadata(tmp_path: Path) -> None:
    miner_key = generate_private_key()
    chain = _chain_with_blocks(miner_key, 3)
    store = ChainStore(tmp_path / "data")
    store.initialize(chain)

    lines = store.blocks_path.read_bytes().splitlines()
    lines[1] = b"garbage-not-json"
    store.blocks_path.write_bytes(b"\n".join(lines) + b"\n")
    with pytest.raises(ChainStoreError, match="line 2"):
        store.load()

    # Tampered metadata genesis hash fails validation (never silently accepted).
    store2 = ChainStore(tmp_path / "data2")
    store2.initialize(chain)
    meta = json.loads(store2.meta_path.read_text(encoding="utf-8"))
    meta["genesis_hash"] = "f" * 64
    store2.meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ChainStoreError, match="genesis|validation"):
        store2.load()

    # Tampered metadata schema/version is rejected.
    store3 = ChainStore(tmp_path / "data3")
    store3.initialize(chain)
    meta = json.loads(store3.meta_path.read_text(encoding="utf-8"))
    meta["schema_version"] = 999
    store3.meta_path.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ChainStoreError, match="schema"):
        store3.load()

    # Missing files raise.
    with pytest.raises(ChainStoreError):
        ChainStore(tmp_path / "missing").load()


def test_backup_and_restore(tmp_path: Path) -> None:
    miner_key = generate_private_key()
    original = _chain_with_blocks(miner_key, 3)
    store = ChainStore(tmp_path / "data")
    store.initialize(original)

    backup_dir = store.backup(tmp_path / "backup")
    assert (backup_dir / BLOCKS_FILENAME).is_file()
    assert (backup_dir / META_FILENAME).is_file()

    # Replace live data with a different chain, then restore the backup.
    other = _chain_with_blocks(miner_key, 1, start=5000.0)
    store.reset(other)
    assert store.load().tip_hash != original.tip_hash

    restored = store.restore(backup_dir)
    assert _hashes(restored) == _hashes(original)
    assert _hashes(store.load()) == _hashes(original)
    assert store.last_recovery is None

    with pytest.raises(ChainStoreError, match="uninitialized"):
        ChainStore(tmp_path / "uninitialized").backup(tmp_path / "nowhere")
