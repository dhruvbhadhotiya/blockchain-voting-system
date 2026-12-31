"""Node coordinator: chain, mempool, peer gossip, sync and mining worker.

A :class:`NodeService` owns one persistent chain store and validator key. It
is deliberately independent of Flask so tests can drive several nodes
in-process; ``routes/node_routes.py`` is a thin authenticated HTTP wrapper
around the public methods here.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .block import Block, BlockError, mine_block as build_block
from .chain import Chain, ChainConfig, ChainError, cumulative_work, validate_chain
from .ledger import LedgerError, LedgerState, apply_transaction
from .mempool import Mempool, MempoolError
from .p2p import (
    NODE_KEY_FILENAME,
    NodeIdentity,
    PeerError,
    PeerManager,
    load_or_create_node_key,
    normalize_peer_url,
    parse_peers,
)
from .store import ChainStore, ChainStoreError
from .transaction import Transaction, TransactionError, is_hex64

logger = logging.getLogger(__name__)


class NodeError(RuntimeError):
    """Raised for node-level operational failures."""


class NodeValidationError(NodeError, ValueError):
    """Raised when network data fails validation or is malformed."""


class UnknownPeerError(NodeError):
    """Raised when a block arrives from a node that is not a known peer."""


DEFAULT_MAX_REQUEST_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_TX_PER_BLOCK = 200
DEFAULT_MAX_BLOCKS_PER_MESSAGE = 500
DEFAULT_MAX_CHAIN_LENGTH = 10_000


class NodeService:
    """One blockchain node: persistent chain + mempool + peers + miner."""

    def __init__(
        self,
        data_dir: Path | str,
        *,
        chain_config: ChainConfig | None = None,
        private_key: str | None = None,
        genesis_officers: Iterable[str] = (),
        peers: Iterable[str] | str = (),
        network_token: str,
        node_url: str | None = None,
        miner_enabled: bool = False,
        sync_interval: float = 10.0,
        mining_interval: float = 1.0,
        mempool_max_size: int = 500,
        mempool_ttl_seconds: float = 600.0,
        max_tx_per_block: int = DEFAULT_MAX_TX_PER_BLOCK,
        max_blocks_per_message: int = DEFAULT_MAX_BLOCKS_PER_MESSAGE,
        max_chain_length: int = DEFAULT_MAX_CHAIN_LENGTH,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        peer_timeout: float = 3.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not isinstance(network_token, str) or not network_token:
            raise ValueError("network_token must be a non-empty string")
        if sync_interval <= 0:
            raise ValueError("sync_interval must be greater than zero")
        if mining_interval < 0:
            raise ValueError("mining_interval must be non-negative")
        if max_tx_per_block < 1:
            raise ValueError("max_tx_per_block must be at least 1")
        if max_blocks_per_message < 1:
            raise ValueError("max_blocks_per_message must be at least 1")
        if max_chain_length < 1:
            raise ValueError("max_chain_length must be at least 1")
        if max_request_bytes < 1:
            raise ValueError("max_request_bytes must be at least 1")

        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.key_path = self.data_dir / NODE_KEY_FILENAME
        self.store = ChainStore(self.data_dir / "chain")
        self.network_token = network_token
        self.sync_interval = float(sync_interval)
        self.mining_interval = float(mining_interval)
        self.miner_enabled = bool(miner_enabled)
        self.max_tx_per_block = int(max_tx_per_block)
        self.max_blocks_per_message = int(max_blocks_per_message)
        self.max_chain_length = int(max_chain_length)
        self.max_request_bytes = int(max_request_bytes)
        self._clock = clock

        if private_key is not None:
            identity = NodeIdentity.from_private_key(private_key)
        else:
            identity = load_or_create_node_key(self.key_path)
        self.identity = identity
        self.private_key = identity.private_key
        self.node_id = identity.address

        self.genesis_officers = tuple(genesis_officers)
        requested_config = chain_config or ChainConfig()
        self.chain_config = requested_config
        chain_exists = self.store.meta_path.exists() or self.store.blocks_path.exists()
        if chain_exists:
            try:
                loaded = self.store.load()
            except ChainStoreError as exc:
                raise NodeError(f"cannot load persisted chain: {exc}") from exc
            if loaded.config.network_id != requested_config.network_id:
                raise NodeError(
                    f"persisted chain belongs to network {loaded.config.network_id!r}, "
                    f"not {requested_config.network_id!r}"
                )
            self.chain = loaded
            self.chain_config = loaded.config
        else:
            try:
                self.chain = Chain.genesis(
                    requested_config,
                    self.private_key,
                    officers=list(self.genesis_officers),
                )
            except ChainError as exc:
                raise NodeError(f"cannot initialize genesis block: {exc}") from exc
            try:
                self.store.initialize(self.chain)
            except ChainStoreError as exc:
                raise NodeError(f"cannot initialize chain store: {exc}") from exc

        self.mempool = Mempool(
            max_size=mempool_max_size,
            ttl_seconds=mempool_ttl_seconds,
            clock=clock,
        )
        configured_peers = parse_peers(peers)
        self.peers = PeerManager(
            node_id=self.node_id,
            token=network_token,
            node_url=node_url,
            configured_peers=configured_peers,
            timeout=peer_timeout,
            clock=clock,
        )

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._sync_thread: threading.Thread | None = None
        self._miner_thread: threading.Thread | None = None
        self._started = False
        self._stats: dict[str, int] = {
            "mined_blocks": 0,
            "blocks_received": 0,
            "transactions_accepted": 0,
            "transactions_rejected": 0,
            "reorgs": 0,
            "bootstrap_adoptions": 0,
        }
        self._known_txids: set[str] = set()
        self._block_hashes: set[str] = set()
        self._cached_state: LedgerState | None = None
        self._cached_tip: str | None = None
        self._rebuild_tracking_locked()

    # -- construction helpers ----------------------------------------------

    @classmethod
    def from_settings(
        cls, settings: Any, *, genesis_officers: Iterable[str] = ()
    ) -> "NodeService":
        initial = int(settings.mining_difficulty)
        chain_config = ChainConfig(
            network_id=settings.network_id,
            initial_difficulty=initial,
            min_difficulty=0,
            max_difficulty=max(6, initial),
        )
        return cls(
            settings.node_data_dir,
            chain_config=chain_config,
            genesis_officers=genesis_officers,
            peers=settings.peers,
            network_token=settings.network_token,
            node_url=settings.node_url or None,
            miner_enabled=settings.miner_enabled,
            sync_interval=settings.sync_interval_seconds,
            mining_interval=settings.mining_interval_seconds,
            mempool_max_size=settings.mempool_max_size,
            mempool_ttl_seconds=settings.mempool_ttl_seconds,
            max_tx_per_block=settings.max_tx_per_block,
        )

    # -- lifecycle ----------------------------------------------------------

    @property
    def started(self) -> bool:
        with self._lock:
            return self._started

    def start(self) -> None:
        """Start sync/miner background threads (only if needed)."""
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            if self.peers.urls():
                self._sync_thread = threading.Thread(
                    target=self._sync_loop,
                    name=f"node-sync-{self.node_id[:8]}",
                    daemon=True,
                )
                self._sync_thread.start()
            if self.miner_enabled:
                self._miner_thread = threading.Thread(
                    target=self._miner_loop,
                    name=f"node-miner-{self.node_id[:8]}",
                    daemon=True,
                )
                self._miner_thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop background workers cleanly and wait for them to exit."""
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            threads = [t for t in (self._sync_thread, self._miner_thread) if t]
            self._sync_thread = None
            self._miner_thread = None
            self._started = False
        current = threading.current_thread()
        for thread in threads:
            if thread is not current and thread.is_alive():
                thread.join(timeout=timeout)
        self._wake_event.clear()

    # -- internal helpers ---------------------------------------------------

    def _rebuild_tracking_locked(self) -> None:
        self._known_txids = {
            tx.txid for block in self.chain.blocks for tx in block.transactions
        }
        self._block_hashes = {block.hash for block in self.chain.blocks}
        self._cached_state = None
        self._cached_tip = None

    def _committed_state_locked(self) -> LedgerState:
        """Return the cached ledger state for the committed chain."""
        tip = self.chain.tip_hash
        if self._cached_state is None or self._cached_tip != tip:
            self._cached_state = self.chain.replay_state()
            self._cached_tip = tip
        return self._cached_state

    def _revalidate_mempool_locked(self) -> list[Transaction]:
        base = self._committed_state_locked()
        dropped = self.mempool.revalidate(base, next_height=self.chain.height + 1)
        if dropped:
            self._stats["transactions_rejected"] += len(dropped)
        return dropped

    def _commit_block_locked(self, block: Block) -> None:
        """Validate a candidate next block, persist it, then switch memory."""
        if block.height != self.chain.height + 1:
            raise NodeValidationError(
                f"block height must be {self.chain.height + 1}, got {block.height}"
            )
        if block.previous_hash != self.chain.tip_hash:
            raise NodeValidationError("block does not extend local tip")
        if block.difficulty != self.chain.next_difficulty:
            raise NodeValidationError(
                f"block difficulty {block.difficulty} does not match expected "
                f"{self.chain.next_difficulty}"
            )
        if len(block.transactions) > self.max_tx_per_block:
            raise NodeValidationError(
                f"block has {len(block.transactions)} transactions; limit is "
                f"{self.max_tx_per_block}"
            )
        try:
            block.verify()
        except BlockError as exc:
            raise NodeValidationError(f"invalid block: {exc}") from exc

        # Incremental ledger validation on top of the cached committed state.
        base = self._committed_state_locked()
        next_state = base.copy()
        seen_local: set[str] = set()
        for tx in block.transactions:
            try:
                txid = tx.txid
            except TransactionError as exc:
                raise NodeValidationError(f"invalid transaction: {exc}") from exc
            if txid in self._known_txids or txid in seen_local:
                raise NodeValidationError(f"duplicate transaction {txid} in chain")
            seen_local.add(txid)
            try:
                apply_transaction(next_state, tx, height=block.height)
            except LedgerError as exc:
                raise NodeValidationError(f"ledger validation failed: {exc}") from exc

        try:
            self.store.append_block(block)
        except ChainStoreError as exc:
            raise NodeError(f"cannot persist block: {exc}") from exc
        self.chain = Chain(
            self.chain.blocks + [block], self.chain.config, validate=False
        )
        self._cached_state = next_state
        self._cached_tip = block.hash
        self._block_hashes.add(block.hash)
        for tx in block.transactions:
            self._known_txids.add(tx.txid)

    def _prune_after_block_locked(self, block: Block) -> None:
        for tx in block.transactions:
            self.mempool.remove(tx.txid)
        self._revalidate_mempool_locked()

    def _readd_orphans_locked(self, orphaned: Iterable[Transaction]) -> int:
        readded = 0
        base = self._committed_state_locked()
        for tx in orphaned:
            if tx.type == "genesis" or tx.txid in self._known_txids:
                continue
            try:
                self.mempool.add(tx, base, next_height=self.chain.height + 1)
            except MempoolError:
                continue
            readded += 1
        return readded

    @staticmethod
    def _coerce_block(entry: Any) -> Block:
        if isinstance(entry, Block):
            try:
                entry.verify()
            except BlockError as exc:
                raise NodeValidationError(f"invalid block: {exc}") from exc
            return entry
        if isinstance(entry, Mapping):
            try:
                return Block.from_dict(dict(entry))
            except BlockError as exc:
                raise NodeValidationError(f"invalid block: {exc}") from exc
        raise NodeValidationError("each block must be a JSON object")

    # -- status / query payloads -------------------------------------------

    def status(self) -> dict[str, Any]:
        with self._lock:
            chain = self.chain
            tip = chain.tip
            payload = {
                "node_id": self.node_id,
                "node_url": self.peers.node_url,
                "network_id": chain.config.network_id,
                "height": chain.height,
                "tip_hash": chain.tip_hash,
                "cumulative_work": chain.cumulative_work,
                "difficulty": tip.difficulty,
                "next_difficulty": chain.next_difficulty,
                "mempool_size": len(self.mempool),
                "peer_count": self.peers.peer_count,
                "peers": self.peers.urls(),
                "miner_enabled": self.miner_enabled,
                "running": self._started,
                "chain_valid": True,
                "config": asdict(chain.config),
                "stats": dict(self._stats),
            }
        return payload

    def chain_payload(
        self, from_height: int = 0, limit: int | None = None
    ) -> dict[str, Any]:
        if isinstance(from_height, bool) or not isinstance(from_height, int) or from_height < 0:
            raise ValueError("from_height must be a non-negative integer")
        slice_limit = self.max_blocks_per_message if limit is None else limit
        if isinstance(slice_limit, bool) or not isinstance(slice_limit, int) or slice_limit < 1:
            raise ValueError("limit must be a positive integer")
        slice_limit = min(slice_limit, self.max_blocks_per_message)
        with self._lock:
            chain = self.chain
            blocks = chain.blocks[from_height : from_height + slice_limit]
            return {
                "node_id": self.node_id,
                "network_id": chain.config.network_id,
                "height": chain.height,
                "tip_hash": chain.tip_hash,
                "cumulative_work": chain.cumulative_work,
                "from": from_height,
                "count": len(blocks),
                "limit": slice_limit,
                "config": asdict(chain.config),
                "blocks": [block.to_dict() for block in blocks],
            }

    def peers_payload(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_url": self.peers.node_url,
            "peers": self.peers.records(),
            "known_peers": self.peers.known_node_ids(),
        }

    def mempool_payload(self) -> dict[str, Any]:
        with self._lock:
            transactions = self.mempool.transactions()
        return {
            "size": len(transactions),
            "transactions": [tx.to_dict() for tx in transactions],
        }

    def pending_transactions(self) -> list[Transaction]:
        """Return pending transactions in admission order."""
        with self._lock:
            return list(self.mempool.transactions())

    def ledger_state(self, *, include_pending: bool = False) -> LedgerState:
        """Replay the committed chain and optionally project pending txs."""
        with self._lock:
            state = self._committed_state_locked()
            if not include_pending:
                return state.copy()
            projected = state.copy()
            next_height = self.chain.height + 1
            for tx in self.mempool.transactions():
                try:
                    apply_transaction(projected, tx, height=next_height)
                except LedgerError:
                    break
            return projected

    def is_chain_valid(self) -> bool:
        """Return whether the full chain (including ledger rules) validates."""
        with self._lock:
            try:
                validate_chain(self.chain.blocks, self.chain.config, full=True)
            except ChainError:
                return False
            return True

    # -- transactions -------------------------------------------------------

    def submit_transaction(
        self,
        transaction: Transaction | Mapping[str, Any],
        *,
        from_peer: bool = False,
        sender_node_id: str | None = None,
        broadcast: bool = True,
    ) -> dict[str, Any]:
        """Validate and admit a transaction, then gossip newly accepted ones."""
        try:
            if isinstance(transaction, Transaction):
                tx = transaction
            elif isinstance(transaction, Mapping):
                tx = Transaction.from_dict(dict(transaction))
            else:
                raise NodeValidationError("transaction must be an object")
            txid = tx.txid
        except TransactionError as exc:
            raise NodeValidationError(f"invalid transaction: {exc}") from exc
        except NodeValidationError:
            raise

        with self._lock:
            if txid in self._known_txids or txid in self.mempool:
                return {
                    "accepted": False,
                    "duplicate": True,
                    "txid": txid,
                    "reason": "transaction already known",
                }
            base = self._committed_state_locked()
            try:
                self.mempool.add(tx, base, next_height=self.chain.height + 1)
            except MempoolError as exc:
                self._stats["transactions_rejected"] += 1
                raise NodeValidationError(str(exc)) from exc
            self._stats["transactions_accepted"] += 1
            self._wake_event.set()
            result = {"accepted": True, "duplicate": False, "txid": txid}

        if broadcast:
            exclude = (
                self.peers.url_for_node(sender_node_id) if sender_node_id else None
            )
            self._broadcast_transaction(tx, exclude_url=exclude)
        return result

    # -- blocks / chain sync ------------------------------------------------

    def receive_block(
        self,
        block: Block | Mapping[str, Any],
        *,
        sender_node_id: str | None = None,
        broadcast: bool = True,
    ) -> dict[str, Any]:
        """Validate and append a single block if it extends the local tip."""
        if sender_node_id is not None and not self.peers.is_known_peer(sender_node_id):
            raise UnknownPeerError("block submissions are only accepted from known peers")
        parsed = self._coerce_block(block)
        if len(parsed.transactions) > self.max_tx_per_block:
            raise NodeValidationError(
                f"block has {len(parsed.transactions)} transactions; limit is "
                f"{self.max_tx_per_block}"
            )
        with self._lock:
            if parsed.height <= self.chain.height:
                return {
                    "accepted": False,
                    "duplicate": parsed.hash in self._block_hashes,
                    "hash": parsed.hash,
                    "reason": "block already known or stale",
                }
            if (
                parsed.height != self.chain.height + 1
                or parsed.previous_hash != self.chain.tip_hash
            ):
                return {
                    "accepted": False,
                    "duplicate": False,
                    "hash": parsed.hash,
                    "reason": "block does not extend local tip",
                }
            self._commit_block_locked(parsed)
            self._stats["blocks_received"] += 1
            self._prune_after_block_locked(parsed)
            result = {
                "accepted": True,
                "duplicate": False,
                "hash": parsed.hash,
                "height": parsed.height,
            }

        if broadcast:
            exclude = (
                self.peers.url_for_node(sender_node_id) if sender_node_id else None
            )
            self._broadcast_block(parsed, exclude_url=exclude)
        return result

    def adopt_chain_blocks(
        self,
        blocks: Iterable[Block | Mapping[str, Any]],
        *,
        source: str | None = None,
    ) -> dict[str, Any]:
        """Validate a full chain or contiguous segment and adopt it if heavier."""
        if isinstance(blocks, (str, bytes, Mapping)):
            raise NodeValidationError("blocks must be a list")
        parsed = [self._coerce_block(entry) for entry in blocks]
        if not parsed:
            raise NodeValidationError("blocks must not be empty")
        for block in parsed:
            if len(block.transactions) > self.max_tx_per_block:
                raise NodeValidationError(
                    f"block {block.height} has {len(block.transactions)} "
                    f"transactions; limit is {self.max_tx_per_block}"
                )

        with self._lock:
            local = self.chain
            if parsed[0].height != 0:
                if len(parsed) > self.max_blocks_per_message:
                    raise NodeValidationError("too many blocks in one message")
                if (
                    parsed[0].height != local.height + 1
                    or parsed[0].previous_hash != local.tip_hash
                ):
                    raise NodeValidationError("block segment does not extend local tip")
                candidate_blocks = list(local.blocks) + parsed
            else:
                candidate_blocks = parsed

            if len(candidate_blocks) > self.max_chain_length:
                raise NodeValidationError("candidate chain exceeds maximum length")
            try:
                validate_chain(candidate_blocks, local.config, full=True)
            except ChainError as exc:
                raise NodeValidationError(str(exc)) from exc

            candidate_work = cumulative_work(candidate_blocks)
            candidate_tip = candidate_blocks[-1].hash
            local_work = local.cumulative_work
            local_tip = local.tip_hash
            different_genesis = candidate_blocks[0].hash != local.blocks[0].hash
            if different_genesis and local.height != 0:
                raise NodeValidationError("candidate chain has a different genesis block")

            if different_genesis:
                # A node with only its own genesis may bootstrap onto an existing
                # network's chain if that chain is valid and wins fork choice.
                better = candidate_work > local_work or (
                    candidate_work == local_work and candidate_tip < local_tip
                )
                if not better:
                    return {
                        "accepted": False,
                        "reorg": False,
                        "bootstrap": False,
                        "reason": "candidate chain does not have more cumulative work",
                    }
                old_blocks = list(local.blocks)
                new_txids = {
                    tx.txid for block in candidate_blocks for tx in block.transactions
                }
                orphaned = [
                    tx
                    for block in old_blocks[1:]
                    for tx in block.transactions
                    if tx.type != "genesis" and tx.txid not in new_txids
                ]
                try:
                    new_chain = Chain(candidate_blocks, local.config, validate=False)
                    self.store.reset(new_chain)
                except ChainStoreError as exc:
                    raise NodeError(f"cannot persist adopted chain: {exc}") from exc
                self.chain = new_chain
                self._rebuild_tracking_locked()
                self._revalidate_mempool_locked()
                readded = self._readd_orphans_locked(orphaned)
                self._stats["bootstrap_adoptions"] += 1
                return {
                    "accepted": True,
                    "reorg": True,
                    "bootstrap": True,
                    "common_ancestor_height": None,
                    "height": self.chain.height,
                    "tip_hash": self.chain.tip_hash,
                    "cumulative_work": self.chain.cumulative_work,
                    "orphaned_transactions": len(orphaned),
                    "readded_transactions": readded,
                    "source": source,
                    "reason": "chain bootstrap accepted",
                }

            old_height = local.height
            old_blocks = list(local.blocks)
            try:
                result = local.replace_chain(candidate_blocks)
            except ChainError as exc:
                raise NodeValidationError(str(exc)) from exc
            if not result.accepted:
                return {
                    "accepted": False,
                    "reorg": False,
                    "bootstrap": False,
                    "reason": result.reason,
                }
            try:
                self.store.reset(local)
            except ChainStoreError as exc:
                local.blocks = old_blocks
                raise NodeError(f"cannot persist adopted chain: {exc}") from exc
            self.chain = local
            self._rebuild_tracking_locked()
            self._revalidate_mempool_locked()
            readded = self._readd_orphans_locked(result.orphaned_transactions)
            is_reorg = (
                result.common_ancestor_height is not None
                and result.common_ancestor_height < old_height
            )
            if is_reorg:
                self._stats["reorgs"] += 1
            return {
                "accepted": True,
                "reorg": is_reorg,
                "bootstrap": False,
                "common_ancestor_height": result.common_ancestor_height,
                "height": self.chain.height,
                "tip_hash": self.chain.tip_hash,
                "cumulative_work": self.chain.cumulative_work,
                "orphaned_transactions": len(result.orphaned_transactions),
                "readded_transactions": readded,
                "source": source,
                "reason": "reorg accepted" if is_reorg else "chain accepted",
            }

    def ingest_blocks_payload(
        self, payload: Mapping[str, Any], *, sender_node_id: str
    ) -> dict[str, Any]:
        """Handle a ``POST /node/blocks`` payload from an authenticated peer."""
        if not self.peers.is_known_peer(sender_node_id):
            raise UnknownPeerError("block submissions are only accepted from known peers")
        if not isinstance(payload, Mapping):
            raise NodeValidationError("request body must be an object")
        if "block" in payload:
            return self.receive_block(
                payload["block"], sender_node_id=sender_node_id, broadcast=True
            )
        if "blocks" in payload:
            raw_blocks = payload["blocks"]
            if not isinstance(raw_blocks, list) or not raw_blocks:
                raise NodeValidationError("blocks must be a non-empty list")
            if len(raw_blocks) > self.max_blocks_per_message:
                raise NodeValidationError("too many blocks in one message")
            return self.adopt_chain_blocks(raw_blocks, source=sender_node_id)
        raise NodeValidationError("payload must contain 'block' or 'blocks'")

    # -- peer registration --------------------------------------------------

    def handle_peer_registration(
        self, sender_node_id: str, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise NodeValidationError("request body must be an object")
        node_id = payload.get("node_id", sender_node_id)
        if node_id != sender_node_id:
            raise NodeValidationError("node_id must match the authenticated sender")
        url = payload.get("url")
        normalized: str | None = None
        if url is not None:
            if not isinstance(url, str):
                raise NodeValidationError("url must be a string")
            if url.strip():
                try:
                    normalized = normalize_peer_url(url)
                except ValueError as exc:
                    raise NodeValidationError(str(exc)) from exc
        self.peers.register_known_peer(sender_node_id, normalized)
        return {
            "node_id": self.node_id,
            "peers": self.peers.records(),
            "known_peers": self.peers.known_node_ids(),
        }

    # -- gossip -------------------------------------------------------------

    def announce(self) -> list[dict[str, Any]]:
        """Register our identity with known peers (best effort)."""
        results: list[dict[str, Any]] = []
        for url in self.peers.eligible_urls():
            client = self.peers.client(url)
            try:
                response = client.register_peer(
                    self.node_id, self.peers.node_url
                )
                remote_id = response.get("node_id")
                self.peers.record_success(
                    url,
                    node_id=remote_id if isinstance(remote_id, str) else None,
                )
                results.append({"url": url, "ok": True})
            except PeerError as exc:
                self.peers.record_failure(url, exc)
                results.append({"url": url, "ok": False, "error": str(exc)})
        return results

    def _broadcast_transaction(
        self, tx: Transaction, *, exclude_url: str | None = None
    ) -> dict[str, int]:
        sent = {"ok": 0, "failed": 0}
        payload = tx.to_dict()
        for url in self.peers.eligible_urls():
            if url == exclude_url:
                continue
            try:
                self.peers.client(url).submit_transaction(payload)
                self.peers.record_success(url)
                sent["ok"] += 1
            except PeerError as exc:
                self.peers.record_failure(url, exc)
                sent["failed"] += 1
        return sent

    def _broadcast_block(
        self, block: Block, *, exclude_url: str | None = None
    ) -> dict[str, int]:
        sent = {"ok": 0, "failed": 0}
        payload = block.to_dict()
        for url in self.peers.eligible_urls():
            if url == exclude_url:
                continue
            try:
                self.peers.client(url).submit_block(payload)
                self.peers.record_success(url)
                sent["ok"] += 1
            except PeerError as exc:
                self.peers.record_failure(url, exc)
                sent["failed"] += 1
        return sent

    # -- mining -------------------------------------------------------------

    def mine_once(
        self,
        transactions: Iterable[Transaction] | None = None,
        *,
        broadcast: bool = True,
        timestamp: float | None = None,
    ) -> Block | None:
        """Mine one block from the mempool (or explicit transactions)."""
        with self._lock:
            if transactions is None:
                base = self._committed_state_locked()
                self.mempool.revalidate(base, next_height=self.chain.height + 1)
                selected = self.mempool.transactions(limit=self.max_tx_per_block)
                if not selected:
                    return None
            else:
                selected = list(transactions)
                if len(selected) > self.max_tx_per_block:
                    raise NodeValidationError(
                        f"too many transactions for one block "
                        f"(limit {self.max_tx_per_block})"
                    )
            try:
                block = build_block(
                    height=self.chain.height + 1,
                    previous_hash=self.chain.tip_hash,
                    transactions=selected,
                    difficulty=self.chain.next_difficulty,
                    miner_private_key=self.private_key,
                    timestamp=timestamp,
                )
            except (BlockError, ValueError) as exc:
                raise NodeValidationError(f"cannot build block: {exc}") from exc
            try:
                self._commit_block_locked(block)
            except NodeValidationError:
                self._revalidate_mempool_locked()
                raise
            self._prune_after_block_locked(block)
            self._stats["mined_blocks"] += 1
        if broadcast:
            self._broadcast_block(block)
        return block

    def reset_chain(self, genesis_officers: Iterable[str] | None = None) -> Chain:
        """Replace the local chain with a fresh genesis block and clear pending txs."""
        with self._lock:
            if genesis_officers is not None:
                self.genesis_officers = tuple(genesis_officers)
            try:
                new_chain = Chain.genesis(
                    self.chain_config,
                    self.private_key,
                    officers=list(self.genesis_officers),
                )
            except ChainError as exc:
                raise NodeError(f"cannot create fresh genesis block: {exc}") from exc
            try:
                self.store.reset(new_chain)
            except ChainStoreError as exc:
                raise NodeError(f"cannot persist reset chain: {exc}") from exc
            self.chain = new_chain
            self.mempool.clear()
            self._rebuild_tracking_locked()
            self._stats = {
                "mined_blocks": 0,
                "blocks_received": 0,
                "transactions_accepted": 0,
                "transactions_rejected": 0,
                "reorgs": 0,
                "bootstrap_adoptions": 0,
            }
            return new_chain

    # -- sync ---------------------------------------------------------------

    def _fetch_chain_from_peer(
        self, client: Any, expected_height: int
    ) -> list[dict[str, Any]]:
        if expected_height < 0:
            raise NodeValidationError("peer reported an invalid height")
        if expected_height + 1 > self.max_chain_length:
            raise NodeValidationError("peer chain exceeds maximum length")
        blocks: list[Any] = []
        target = expected_height + 1
        while len(blocks) < target:
            response = client.get_chain(len(blocks))
            chunk = response.get("blocks")
            if not isinstance(chunk, list) or not chunk:
                break
            if len(chunk) > self.max_blocks_per_message:
                raise NodeValidationError("peer returned too many blocks in one response")
            blocks.extend(chunk)
        if len(blocks) < target:
            raise NodeValidationError("peer chain response was incomplete")
        return blocks[:target]

    def sync_once(self) -> dict[str, Any]:
        """Pull and adopt heavier valid chains from eligible peers."""
        summary: dict[str, Any] = {"checked": 0, "adopted": 0, "details": []}
        for url in self.peers.eligible_urls():
            summary["checked"] += 1
            client = self.peers.client(url)
            try:
                peer_status = client.status()
            except PeerError as exc:
                self.peers.record_failure(url, exc)
                summary["details"].append({"url": url, "ok": False, "error": str(exc)})
                continue

            peer_node_id = peer_status.get("node_id")
            self.peers.record_success(
                url,
                node_id=peer_node_id if isinstance(peer_node_id, str) else None,
            )
            if peer_status.get("network_id") != self.chain.config.network_id:
                summary["details"].append(
                    {"url": url, "ok": False, "error": "network id mismatch"}
                )
                continue

            peer_work = peer_status.get("cumulative_work")
            peer_tip = peer_status.get("tip_hash")
            peer_height = peer_status.get("height")
            if (
                isinstance(peer_work, bool)
                or not isinstance(peer_work, int)
                or isinstance(peer_height, bool)
                or not isinstance(peer_height, int)
                or peer_height < 0
            ):
                self.peers.record_failure(url, "malformed status response")
                summary["details"].append(
                    {"url": url, "ok": False, "error": "malformed status response"}
                )
                continue

            with self._lock:
                local_work = self.chain.cumulative_work
                local_tip = self.chain.tip_hash
            peer_better = peer_work > local_work or (
                peer_work == local_work
                and isinstance(peer_tip, str)
                and is_hex64(peer_tip)
                and peer_tip < local_tip
            )
            if not peer_better:
                continue

            try:
                raw_blocks = self._fetch_chain_from_peer(client, peer_height)
                result = self.adopt_chain_blocks(raw_blocks, source=url)
            except PeerError as exc:
                self.peers.record_failure(url, exc)
                summary["details"].append(
                    {"url": url, "ok": False, "error": str(exc)}
                )
                continue
            except (NodeError, ValueError) as exc:
                self.peers.record_failure(url, exc)
                summary["details"].append(
                    {"url": url, "ok": False, "error": str(exc)}
                )
                continue
            if result.get("accepted"):
                summary["adopted"] += 1
            summary["details"].append(
                {"url": url, "ok": True, "result": result}
            )
        return summary

    # -- background loops ---------------------------------------------------

    def _sync_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.announce()
            except Exception:  # pragma: no cover - defensive logging
                logger.exception("peer announce failed")
            try:
                self.sync_once()
            except Exception:  # pragma: no cover - defensive logging
                logger.exception("chain sync failed")
            if self._stop_event.wait(self.sync_interval):
                break

    def _miner_loop(self) -> None:
        while not self._stop_event.is_set():
            block = None
            try:
                block = self.mine_once()
            except Exception as exc:
                logger.warning("mining attempt failed: %s", exc)
            if block is None:
                self._wake_event.wait(self.mining_interval)
                self._wake_event.clear()


__all__ = [
    "DEFAULT_MAX_BLOCKS_PER_MESSAGE",
    "DEFAULT_MAX_CHAIN_LENGTH",
    "DEFAULT_MAX_REQUEST_BYTES",
    "DEFAULT_MAX_TX_PER_BLOCK",
    "NodeError",
    "NodeService",
    "NodeValidationError",
    "UnknownPeerError",
]
