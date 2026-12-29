"""Crash-safe chain persistence using an append-only block log.

Layout inside a store directory:

- ``blocks.jsonl``: one canonical-JSON block per line, append-only.
- ``chain_meta.json``: schema version, network config, genesis hash, and
  checkpoint (block count + tip hash).

Appends are flushed and ``fsync``-ed; metadata updates use temp-file +
``fsync`` + atomic replace. On load, a corrupt/truncated *final* line is
recovered by dropping it and truncating the log (reported through
``last_recovery``), while corruption anywhere earlier or any invalid chain
raises :class:`ChainStoreError`.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .block import Block, BlockError
from .chain import Chain, ChainConfig, ChainError, validate_chain
from .codec import canonical_json
from .transaction import is_hex64

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
BLOCKS_FILENAME = "blocks.jsonl"
META_FILENAME = "chain_meta.json"


class ChainStoreError(RuntimeError):
    """Raised when chain storage is missing, corrupt, or inconsistent."""


def _fsync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return  # Not supported on Windows; best effort only.
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        _fsync_directory(path.parent)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    data = (canonical_json(payload) + "\n").encode("utf-8")
    _atomic_write_bytes(path, data)


def _build_meta(chain: Chain) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "network_id": chain.config.network_id,
        "genesis_hash": chain.blocks[0].hash,
        "config": asdict(chain.config),
        "block_count": len(chain.blocks),
        "tip_hash": chain.tip_hash,
    }


def _read_meta(meta_path: Path) -> tuple[dict[str, Any], ChainConfig]:
    if not meta_path.is_file():
        raise ChainStoreError(f"chain metadata file is missing: {meta_path}")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChainStoreError(f"invalid chain metadata: {exc}") from exc
    if not isinstance(meta, dict):
        raise ChainStoreError("chain metadata must be a JSON object")
    if meta.get("schema_version") != SCHEMA_VERSION:
        raise ChainStoreError(
            f"unsupported chain schema version: {meta.get('schema_version')!r}"
        )
    if not is_hex64(meta.get("genesis_hash")):
        raise ChainStoreError("chain metadata has invalid genesis_hash")
    config_data = meta.get("config")
    if not isinstance(config_data, dict):
        raise ChainStoreError("chain metadata config must be an object")
    try:
        config = ChainConfig(**config_data)
    except (TypeError, ValueError) as exc:
        raise ChainStoreError(f"invalid chain config in metadata: {exc}") from exc
    if meta.get("network_id") != config.network_id:
        raise ChainStoreError("chain metadata network_id does not match config")
    return meta, config


def _parse_blocks(raw: bytes) -> tuple[list[Block], int, bool, str | None]:
    """Parse block lines, recovering only a corrupt/truncated final line."""
    if not raw.strip():
        raise ChainStoreError("blocks log is empty")
    raw_lines = raw.splitlines(keepends=True)
    blocks: list[Block] = []
    offset = 0
    recovered_tail = False
    recovery_reason: str | None = None

    for index, raw_line in enumerate(raw_lines):
        is_last = index == len(raw_lines) - 1
        try:
            text = raw_line.decode("utf-8").strip()
            if not text:
                raise ValueError("blank line in blocks log")
            data = json.loads(text)
            block = Block.from_dict(data)
        except (UnicodeDecodeError, json.JSONDecodeError, BlockError, ValueError, TypeError) as exc:
            if is_last:
                recovered_tail = True
                recovery_reason = str(exc)
                break
            raise ChainStoreError(
                f"corrupt block record at line {index + 1}: {exc}"
            ) from exc
        blocks.append(block)
        offset += len(raw_line)

    if not blocks:
        raise ChainStoreError("blocks log contains no valid blocks")
    return blocks, offset, recovered_tail, recovery_reason


def _load_snapshot(directory: Path) -> tuple[
    Chain, dict[str, Any], bool, str | None, bytes, bytes, Path, Path
]:
    blocks_path = directory / BLOCKS_FILENAME
    meta_path = directory / META_FILENAME
    meta, config = _read_meta(meta_path)
    if not blocks_path.is_file():
        raise ChainStoreError(f"blocks log is missing: {blocks_path}")
    try:
        raw = blocks_path.read_bytes()
    except OSError as exc:
        raise ChainStoreError(f"cannot read blocks log: {exc}") from exc

    blocks, valid_offset, recovered, reason = _parse_blocks(raw)
    valid_bytes = raw[:valid_offset]
    try:
        validate_chain(
            blocks,
            config,
            full=True,
            expected_genesis_hash=meta["genesis_hash"],
        )
    except ChainError as exc:
        raise ChainStoreError(f"stored chain failed validation: {exc}") from exc
    chain = Chain(blocks, config, validate=False)
    return chain, meta, recovered, reason, valid_bytes, raw, blocks_path, meta_path


class ChainStore:
    """Manages the append-only block log and metadata for one node."""

    def __init__(self, directory: Path | str = "data") -> None:
        self.directory = Path(directory)
        self.blocks_path = self.directory / BLOCKS_FILENAME
        self.meta_path = self.directory / META_FILENAME
        self.last_recovery: dict[str, Any] | None = None

    def _write_snapshot(self, chain: Chain) -> None:
        try:
            validate_chain(chain.blocks, chain.config, full=True)
        except ChainError as exc:
            raise ChainStoreError(f"refusing to persist invalid chain: {exc}") from exc
        blocks_data = (
            "".join(canonical_json(block.to_dict()) + "\n" for block in chain.blocks)
        ).encode("utf-8")
        _atomic_write_bytes(self.blocks_path, blocks_data)
        _atomic_write_json(self.meta_path, _build_meta(chain))

    def initialize(self, chain: Chain) -> None:
        if self.blocks_path.exists() or self.meta_path.exists():
            raise ChainStoreError(
                f"chain store already initialized at {self.directory}"
            )
        self._write_snapshot(chain)
        self.last_recovery = None

    def reset(self, chain: Chain) -> None:
        self._write_snapshot(chain)
        self.last_recovery = None

    def append_block(self, block: Block) -> None:
        if not self.meta_path.is_file():
            raise ChainStoreError("chain store is not initialized")
        meta, _config = _read_meta(self.meta_path)
        if block.height != meta.get("block_count"):
            raise ChainStoreError(
                f"cannot append block at height {block.height}: metadata expects "
                f"{meta.get('block_count')}"
            )
        if block.previous_hash != meta.get("tip_hash"):
            raise ChainStoreError("block does not link to stored tip")
        try:
            block.verify()
        except BlockError as exc:
            raise ChainStoreError(f"refusing to append invalid block: {exc}") from exc
        line = (canonical_json(block.to_dict()) + "\n").encode("utf-8")
        self.directory.mkdir(parents=True, exist_ok=True)
        with self.blocks_path.open("ab") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        meta["block_count"] = block.height + 1
        meta["tip_hash"] = block.hash
        _atomic_write_json(self.meta_path, meta)

    def load(self) -> Chain:
        (
            chain,
            meta,
            recovered,
            reason,
            valid_bytes,
            _raw,
            _blocks_path,
            _meta_path,
        ) = _load_snapshot(self.directory)

        expected_meta = _build_meta(chain)
        needs_meta_update = (
            meta.get("block_count") != expected_meta["block_count"]
            or meta.get("tip_hash") != expected_meta["tip_hash"]
            or meta.get("config") != expected_meta["config"]
            or meta.get("network_id") != expected_meta["network_id"]
        )

        if recovered:
            _atomic_write_bytes(self.blocks_path, valid_bytes)
            logger.warning(
                "Recovered chain store at %s by dropping corrupt final line (%s); "
                "retained %d block(s)",
                self.directory,
                reason,
                len(chain.blocks),
            )
            self.last_recovery = {
                "dropped_corrupt_tail": True,
                "reason": reason,
                "block_count": len(chain.blocks),
            }
        else:
            self.last_recovery = None

        if recovered or needs_meta_update:
            if not recovered:
                logger.warning(
                    "Chain metadata checkpoint was stale; refreshed to height %d",
                    chain.height,
                )
            _atomic_write_json(self.meta_path, expected_meta)
        return chain

    def backup(self, destination: Path | str) -> Path:
        if not self.blocks_path.is_file() or not self.meta_path.is_file():
            raise ChainStoreError("cannot back up an uninitialized chain store")
        dest_dir = Path(destination)
        dest_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(dest_dir / BLOCKS_FILENAME, self.blocks_path.read_bytes())
        _atomic_write_bytes(dest_dir / META_FILENAME, self.meta_path.read_bytes())
        return dest_dir

    def restore(self, source: Path | str) -> Chain:
        source_dir = Path(source)
        chain, *_ = _load_snapshot(source_dir)
        self.reset(chain)
        return chain


__all__ = [
    "BLOCKS_FILENAME",
    "META_FILENAME",
    "SCHEMA_VERSION",
    "ChainStore",
    "ChainStoreError",
]
