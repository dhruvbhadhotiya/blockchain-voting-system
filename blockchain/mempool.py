"""Validated pending-transaction pool with TTL eviction and reorg support.

The mempool is deliberately chain-agnostic: callers pass the current ledger
state (and the height of the next block) so admission validates each candidate
against the exact rules that block validation uses. Pending transactions are
applied on top of that base state in admission order, which gives strict
per-sender nonce ordering and prevents duplicate nullifiers before mining.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from .ledger import LedgerError, LedgerState, apply_transaction
from .transaction import Transaction, TransactionError


class MempoolError(ValueError):
    """Raised when a transaction cannot be admitted to the mempool."""


@dataclass
class _Entry:
    tx: Transaction
    received_at: float


class Mempool:
    """In-memory pending transaction pool.

    Limits:
    - ``max_size``: hard cap on the number of pending transactions. New
      transactions are rejected once the pool is full (after expired entries
      are purged).
    - ``ttl_seconds``: entries older than this are evicted lazily on any
      operation.
    """

    def __init__(
        self,
        *,
        max_size: int = 500,
        ttl_seconds: float = 600.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < 1:
            raise ValueError("max_size must be a positive integer")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be greater than zero")
        self.max_size = max_size
        self.ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._lock = threading.RLock()
        self._entries: "OrderedDict[str, _Entry]" = OrderedDict()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __contains__(self, txid: object) -> bool:
        with self._lock:
            return txid in self._entries

    def txids(self) -> list[str]:
        with self._lock:
            return list(self._entries)

    def transactions(self, limit: int | None = None) -> list[Transaction]:
        """Return pending transactions in admission order."""
        if limit is not None and limit < 0:
            raise ValueError("limit must be non-negative")
        with self._lock:
            values = [entry.tx for entry in self._entries.values()]
        return values if limit is None else values[:limit]

    def get(self, txid: str) -> Transaction | None:
        with self._lock:
            entry = self._entries.get(txid)
            return entry.tx if entry else None

    def _purge_locked(self, now: float) -> int:
        expired = [
            txid
            for txid, entry in self._entries.items()
            if now - entry.received_at > self.ttl_seconds
        ]
        for txid in expired:
            del self._entries[txid]
        return len(expired)

    def purge(self, now: float | None = None) -> int:
        """Drop expired transactions and return how many were removed."""
        with self._lock:
            return self._purge_locked(self._clock() if now is None else now)

    def _revalidate_locked(
        self, base_state: LedgerState, next_height: int, now: float
    ) -> list[Transaction]:
        self._purge_locked(now)
        kept: "OrderedDict[str, _Entry]" = OrderedDict()
        dropped: list[Transaction] = []
        projected = base_state.copy()
        for txid, entry in self._entries.items():
            try:
                apply_transaction(projected, entry.tx, height=next_height)
            except LedgerError:
                dropped.append(entry.tx)
            else:
                kept[txid] = entry
        self._entries = kept
        return dropped

    def revalidate(
        self,
        base_state: LedgerState,
        *,
        next_height: int,
        now: float | None = None,
    ) -> list[Transaction]:
        """Re-validate every pending transaction against ``base_state``.

        Transactions that are no longer valid (for example after a new block
        or a reorg) are removed and returned. Remaining transactions preserve
        admission order. Expired transactions are also evicted.
        """
        with self._lock:
            return self._revalidate_locked(
                base_state, next_height, self._clock() if now is None else now
            )

    def add(
        self,
        tx: Transaction,
        base_state: LedgerState,
        *,
        next_height: int,
        now: float | None = None,
    ) -> Transaction:
        """Validate and admit ``tx``, raising :class:`MempoolError` if invalid."""
        if not isinstance(tx, Transaction):
            raise MempoolError("expected a Transaction")
        if tx.type == "genesis":
            raise MempoolError("genesis transactions are not accepted into the mempool")
        try:
            txid = tx.txid
        except TransactionError as exc:
            raise MempoolError(f"invalid transaction: {exc}") from exc
        if not tx.verify_signature():
            raise MempoolError("invalid transaction signature or shape")

        timestamp = self._clock() if now is None else now
        with self._lock:
            self._purge_locked(timestamp)
            if txid in self._entries:
                raise MempoolError("transaction already in mempool")
            self._revalidate_locked(base_state, next_height, timestamp)
            if len(self._entries) >= self.max_size:
                raise MempoolError("mempool is full")
            projected = base_state.copy()
            for entry in self._entries.values():
                # Entries were just revalidated against projected state.
                apply_transaction(projected, entry.tx, height=next_height)
            try:
                apply_transaction(projected, tx, height=next_height)
            except LedgerError as exc:
                raise MempoolError(str(exc)) from exc
            self._entries[txid] = _Entry(tx=tx, received_at=timestamp)
        return tx

    def remove(self, txid: str) -> Transaction | None:
        with self._lock:
            entry = self._entries.pop(txid, None)
            return entry.tx if entry else None

    def remove_many(self, transactions: list[Transaction] | tuple[Transaction, ...]) -> int:
        removed = 0
        with self._lock:
            for tx in transactions:
                if self._entries.pop(tx.txid, None) is not None:
                    removed += 1
        return removed

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


__all__ = ["Mempool", "MempoolError"]
