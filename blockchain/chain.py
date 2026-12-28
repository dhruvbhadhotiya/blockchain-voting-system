"""Chain validation, proof-of-work consensus parameters, and fork choice."""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from .block import ZERO_HASH, Block, BlockError, mine_block
from .ledger import LedgerError, replay_chain
from .transaction import Transaction, TransactionError, create_genesis_transaction


class ChainError(ValueError):
    """Raised when a chain, block, or reorg candidate is invalid."""


@dataclass(frozen=True)
class ChainConfig:
    """Consensus parameters for a single-blockchain network."""

    network_id: str = "voting-network"
    initial_difficulty: int = 2
    retarget_interval: int = 5
    target_block_time: float = 10.0
    min_difficulty: int = 1
    max_difficulty: int = 6

    def __post_init__(self) -> None:
        if not isinstance(self.network_id, str) or not self.network_id.strip():
            raise ValueError("network_id must be a non-empty string")
        if self.initial_difficulty < 0:
            raise ValueError("initial_difficulty must be >= 0")
        if self.retarget_interval < 1:
            raise ValueError("retarget_interval must be >= 1")
        if self.target_block_time <= 0:
            raise ValueError("target_block_time must be > 0")
        if self.min_difficulty < 0:
            raise ValueError("min_difficulty must be >= 0")
        if self.max_difficulty < self.min_difficulty:
            raise ValueError("max_difficulty must be >= min_difficulty")
        if not self.min_difficulty <= self.initial_difficulty <= self.max_difficulty:
            raise ValueError("initial_difficulty must be within difficulty bounds")


@dataclass(frozen=True)
class ReorgResult:
    accepted: bool
    chain: tuple[Block, ...]
    orphaned_transactions: tuple[Transaction, ...]
    common_ancestor_height: int | None
    reason: str


def cumulative_work(blocks: Sequence[Block]) -> int:
    return sum(block.work for block in blocks)


def next_difficulty(
    chain: Sequence[Block], height: int, config: ChainConfig
) -> int:
    """Determine the required difficulty for the block at ``height``.

    Difficulty only changes at retarget boundaries (``height`` a multiple of
    ``retarget_interval``). Timestamps are compared via medians of the recent
    and previous windows; the adjustment is clamped to +/-1 per retarget and
    within ``[min_difficulty, max_difficulty]``.
    """
    if height < 0:
        raise ChainError("height must be non-negative")
    if height == 0:
        return config.initial_difficulty
    if len(chain) < height:
        raise ChainError("not enough blocks to calculate next difficulty")
    previous_difficulty = chain[height - 1].difficulty
    if height % config.retarget_interval != 0:
        return previous_difficulty

    interval = config.retarget_interval
    recent = chain[height - interval : height]
    if height >= 2 * interval:
        older = chain[height - 2 * interval : height - interval]
        older_median = statistics.median(block.timestamp for block in older)
        recent_median = statistics.median(block.timestamp for block in recent)
        elapsed = recent_median - older_median
        expected = interval * config.target_block_time
    else:
        # First retarget: compare median of non-genesis blocks with genesis.
        if height <= 1:
            elapsed = config.target_block_time
            expected = config.target_block_time
        else:
            non_genesis = [block.timestamp for block in recent[1:]]
            elapsed = statistics.median(non_genesis) - chain[0].timestamp
            expected = max(height - 1, 1) * config.target_block_time

    adjusted = previous_difficulty
    if elapsed < expected / 2:
        adjusted += 1
    elif elapsed > expected * 2:
        adjusted -= 1
    return max(config.min_difficulty, min(config.max_difficulty, adjusted))


def validate_chain(
    blocks: Sequence[Block],
    config: ChainConfig,
    *,
    full: bool = True,
    expected_genesis_hash: str | None = None,
) -> None:
    """Validate structural linkage, PoW/difficulty, signatures, and (if full)
    ledger/state-transition rules. Raises :class:`ChainError` on failure."""
    if not blocks:
        raise ChainError("chain must contain a genesis block")
    previous: Block | None = None
    seen_txids: set[str] = set()

    for index, block in enumerate(blocks):
        if not isinstance(block, Block):
            raise ChainError(f"block at height {index} is not a Block")
        try:
            block.verify()
        except BlockError as exc:
            raise ChainError(f"invalid block at height {index}: {exc}") from exc
        if block.height != index:
            raise ChainError(
                f"block height mismatch at index {index}: got {block.height}"
            )
        if index == 0:
            if block.previous_hash != ZERO_HASH:
                raise ChainError("genesis block must reference zero hash")
        else:
            assert previous is not None
            if block.previous_hash != previous.hash:
                raise ChainError(f"block {index} does not link to previous block")
        expected_difficulty = next_difficulty(blocks[:index], index, config)
        if block.difficulty != expected_difficulty:
            raise ChainError(
                f"block {index} has difficulty {block.difficulty}, "
                f"expected {expected_difficulty}"
            )
        for tx in block.transactions:
            try:
                txid = tx.txid
            except TransactionError as exc:
                raise ChainError(f"invalid transaction in block {index}: {exc}") from exc
            if txid in seen_txids:
                raise ChainError(f"duplicate transaction {txid} in chain")
            seen_txids.add(txid)
        previous = block

    if expected_genesis_hash is not None and blocks[0].hash != expected_genesis_hash:
        raise ChainError("genesis hash does not match expected value")

    if full:
        try:
            replay_chain(blocks, expected_network_id=config.network_id)
        except LedgerError as exc:
            raise ChainError(f"ledger validation failed: {exc}") from exc


class Chain:
    """An in-memory validated chain with mining and fork-choice helpers."""

    def __init__(
        self, blocks: Sequence[Block], config: ChainConfig, *, validate: bool = True
    ) -> None:
        self.config = config
        self.blocks: list[Block] = list(blocks)
        if validate:
            validate_chain(self.blocks, config, full=True)

    @classmethod
    def genesis(
        cls,
        config: ChainConfig,
        miner_private_key: str,
        *,
        officers: Iterable[str] = (),
        timestamp: float | None = None,
        transactions: Sequence[Transaction] | None = None,
        validate: bool = True,
    ) -> "Chain":
        ts = float(time.time() if timestamp is None else timestamp)
        if transactions is None:
            try:
                transactions = [
                    create_genesis_transaction(
                        config.network_id,
                        miner_private_key,
                        officers=list(officers),
                        timestamp=ts,
                    )
                ]
            except (TransactionError, ValueError) as exc:
                raise ChainError(f"cannot create genesis transaction: {exc}") from exc
        try:
            genesis_block = mine_block(
                height=0,
                previous_hash=ZERO_HASH,
                transactions=transactions,
                difficulty=config.initial_difficulty,
                miner_private_key=miner_private_key,
                timestamp=ts,
            )
        except (BlockError, ValueError) as exc:
            raise ChainError(f"cannot mine genesis block: {exc}") from exc
        return cls([genesis_block], config, validate=validate)

    @property
    def height(self) -> int:
        return len(self.blocks) - 1

    @property
    def tip(self) -> Block:
        return self.blocks[-1]

    @property
    def tip_hash(self) -> str:
        return self.tip.hash

    @property
    def cumulative_work(self) -> int:
        return cumulative_work(self.blocks)

    @property
    def next_difficulty(self) -> int:
        return next_difficulty(self.blocks, len(self.blocks), self.config)

    def add_block(self, block: Block) -> None:
        if not isinstance(block, Block):
            raise ChainError("expected a Block")
        index = len(self.blocks)
        if block.height != index:
            raise ChainError(f"expected block height {index}, got {block.height}")
        if block.previous_hash != self.tip_hash:
            raise ChainError("block does not link to current tip")
        expected_difficulty = self.next_difficulty
        if block.difficulty != expected_difficulty:
            raise ChainError(
                f"block difficulty {block.difficulty} does not match expected "
                f"{expected_difficulty}"
            )
        candidate = self.blocks + [block]
        validate_chain(candidate, self.config, full=True)
        self.blocks = candidate

    def mine_block(
        self,
        miner_private_key: str,
        transactions: Iterable[Transaction] = (),
        *,
        timestamp: float | None = None,
        nonce_start: int = 0,
    ) -> Block:
        """Mine and append a block containing ``transactions``."""
        tx_list = list(transactions)
        try:
            block = mine_block(
                height=len(self.blocks),
                previous_hash=self.tip_hash,
                transactions=tx_list,
                difficulty=self.next_difficulty,
                miner_private_key=miner_private_key,
                timestamp=timestamp,
                nonce_start=nonce_start,
            )
        except (BlockError, ValueError) as exc:
            raise ChainError(f"mining failed: {exc}") from exc
        self.add_block(block)
        return block

    def validate(self, *, full: bool = True) -> None:
        validate_chain(self.blocks, self.config, full=full)

    def replay_state(self) -> Any:
        try:
            return replay_chain(self.blocks, expected_network_id=self.config.network_id)
        except LedgerError as exc:
            raise ChainError(f"ledger replay failed: {exc}") from exc

    def replace_chain(self, candidate: Sequence[Block]) -> ReorgResult:
        """Adopt ``candidate`` if valid and it has more work (tie: smaller tip hash).

        Orphaned transactions (present in the old suffix but not in the new
        chain) are returned so a mempool can re-admit them.
        """
        candidate_blocks = list(candidate)
        if not candidate_blocks:
            raise ChainError("candidate chain is empty")
        if any(not isinstance(block, Block) for block in candidate_blocks):
            raise ChainError("candidate chain must contain Block objects")
        if candidate_blocks[0].hash != self.blocks[0].hash:
            raise ChainError("candidate chain has a different genesis block")
        try:
            validate_chain(candidate_blocks, self.config, full=True)
        except ChainError as exc:
            raise ChainError(f"invalid candidate chain: {exc}") from exc

        candidate_work = cumulative_work(candidate_blocks)
        candidate_tip = candidate_blocks[-1].hash
        current_work = self.cumulative_work
        current_tip = self.tip_hash
        better = candidate_work > current_work or (
            candidate_work == current_work and candidate_tip < current_tip
        )
        if not better:
            return ReorgResult(
                accepted=False,
                chain=tuple(self.blocks),
                orphaned_transactions=(),
                common_ancestor_height=None,
                reason="candidate chain does not have more cumulative work",
            )

        common = -1
        for old_block, new_block in zip(self.blocks, candidate_blocks):
            if old_block.hash != new_block.hash:
                break
            common = old_block.height

        old_suffix = self.blocks[common + 1 :]
        new_txids = {
            tx.txid for block in candidate_blocks for tx in block.transactions
        }
        orphaned: list[Transaction] = []
        seen_orphans: set[str] = set()
        for block in old_suffix:
            for tx in block.transactions:
                txid = tx.txid
                if txid in new_txids or txid in seen_orphans:
                    continue
                seen_orphans.add(txid)
                orphaned.append(tx)

        self.blocks = candidate_blocks
        return ReorgResult(
            accepted=True,
            chain=tuple(self.blocks),
            orphaned_transactions=tuple(orphaned),
            common_ancestor_height=common,
            reason="reorg accepted",
        )


__all__ = [
    "Chain",
    "ChainConfig",
    "ChainError",
    "ReorgResult",
    "cumulative_work",
    "next_difficulty",
    "validate_chain",
]
