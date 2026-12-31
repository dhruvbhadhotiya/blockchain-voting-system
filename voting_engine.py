"""Election transaction orchestrator over ``NodeService`` (Phase 3).

The engine never writes votes (or election state) to SQLite. It validates
against the deterministic ledger, signs transactions with the appropriate
secp256k1 key (voter key or officer key), submits them to the node mempool,
and optionally mines/waits for inclusion.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Optional

from blockchain.crypto import private_key_to_address
from blockchain.ledger import (
    ADD_CANDIDATE,
    ADD_OFFICER,
    DELETE_CANDIDATE,
    ELECTION_END,
    ELECTION_PAUSE,
    ELECTION_START,
    REGISTER_VOTER,
    REVOKE_OFFICER,
    UPDATE_CANDIDATE,
    VOTE,
    LedgerError,
    LedgerState,
    apply_transaction,
)
from blockchain.node import NodeError, NodeService, NodeValidationError
from blockchain.transaction import (
    Transaction,
    TransactionError,
    vote_nullifier,
    voter_commitment,
)
from database import DatabaseManager, User


class VotingEngineError(Exception):
    """Base class for voting/governance orchestration failures."""


class VoteError(VotingEngineError):
    """Raised when a vote cannot be processed."""


class GovernanceError(VotingEngineError):
    """Raised when an officer/governance transaction is rejected."""


@dataclass(slots=True)
class VoteResult:
    status: str
    transaction: Transaction
    block_index: Optional[int] = None
    mined: bool = False

    @property
    def txid(self) -> str:
        return self.transaction.txid


class VotingEngine:
    """Coordinates signed election transactions over a node's chain/mempool."""

    def __init__(
        self,
        node: NodeService,
        database: DatabaseManager,
        *,
        auto_mine_threshold: int = 0,
        inclusion_timeout: float = 10.0,
        poll_interval: float = 0.1,
    ) -> None:
        self.node = node
        self.database = database
        self.auto_mine_threshold = max(int(auto_mine_threshold), 0)
        self.inclusion_timeout = float(inclusion_timeout)
        self.poll_interval = float(poll_interval)
        self._lock = threading.RLock()

    # -- ledger / inclusion helpers ----------------------------------------

    def ledger_state(self, *, include_pending: bool = False) -> LedgerState:
        return self.node.ledger_state(include_pending=include_pending)

    def _sync_cache(self) -> None:
        self.database.rebuild_chain_cache(self.node.ledger_state())

    def _find_tx_block(self, txid: str) -> Optional[int]:
        for block in self.node.chain.blocks:
            for tx in block.transactions:
                if tx.txid == txid:
                    return block.height
        return None

    def transaction_status(self, txid: str) -> dict[str, Any]:
        """Return inclusion status for ``txid`` from the chain/mempool."""
        height = self._find_tx_block(txid)
        if height is not None:
            return {
                "txid": txid,
                "status": "mined",
                "mined": True,
                "block_index": height,
                "height": height,
            }
        for tx in self.node.pending_transactions():
            if tx.txid == txid:
                return {
                    "txid": txid,
                    "status": "pending",
                    "mined": False,
                    "block_index": None,
                    "height": None,
                }
        return {
            "txid": txid,
            "status": "unknown",
            "mined": False,
            "block_index": None,
            "height": None,
        }

    def wait_for_inclusion(
        self,
        txid: str,
        *,
        timeout: Optional[float] = None,
        poll_interval: Optional[float] = None,
    ) -> Optional[int]:
        """Poll until the transaction is in a block, or return ``None``."""
        deadline = time.monotonic() + (
            self.inclusion_timeout if timeout is None else float(timeout)
        )
        interval = self.poll_interval if poll_interval is None else float(poll_interval)
        while True:
            height = self._find_tx_block(txid)
            if height is not None:
                return height
            if time.monotonic() >= deadline:
                return None
            time.sleep(max(interval, 0.0))

    # -- vote path ----------------------------------------------------------

    def submit_vote(
        self,
        registration_id: str,
        candidate_id: str,
        *,
        timestamp: Optional[float] = None,
        vote_signature: Optional[str] = None,
    ) -> VoteResult:
        """Validate, server-sign, and submit a vote transaction."""
        del vote_signature  # legacy parameter; signatures are always server-generated
        with self._lock:
            voter = self._get_voter(registration_id)
            if not voter.private_key:
                raise VoteError("Voter signing key is unavailable")
            queue_candidate = candidate_id.strip() if isinstance(candidate_id, str) else ""
            if not queue_candidate:
                raise VoteError("candidate_id is required")

            wallet_address = private_key_to_address(voter.private_key)
            if voter.wallet_address and voter.wallet_address != wallet_address:
                raise VoteError("Voter wallet key does not match registered wallet")

            projected = self.node.ledger_state(include_pending=True)
            payload = {
                "election_id": projected.election_id,
                "candidate_id": queue_candidate,
                "nullifier": vote_nullifier(projected.election_id, wallet_address),
            }
            nonce = projected.nonces.get(wallet_address, 0)
            try:
                tx = Transaction.create(
                    VOTE,
                    private_key=voter.private_key,
                    nonce=nonce,
                    payload=payload,
                    timestamp=timestamp,
                )
            except (TransactionError, ValueError) as exc:
                raise VoteError(f"cannot create vote transaction: {exc}") from exc

            # Validate against the projected ledger for a clear error message.
            try:
                apply_transaction(
                    projected.copy(), tx, height=self.node.chain.height + 1
                )
            except LedgerError as exc:
                raise VoteError(str(exc)) from exc

            try:
                submission = self.node.submit_transaction(tx)
            except (NodeValidationError, NodeError) as exc:
                raise VoteError(str(exc)) from exc
            if not submission.get("accepted"):
                reason = submission.get("reason") or "transaction rejected"
                if submission.get("duplicate"):
                    reason = "Voter has already submitted this vote"
                raise VoteError(reason)

            block = None
            if (
                self.auto_mine_threshold
                and len(self.node.pending_transactions()) >= self.auto_mine_threshold
            ):
                block = self.node.mine_once()
                if block is not None:
                    self._sync_cache()

            block_index = block.height if block is not None else self._find_tx_block(tx.txid)
            mined = block_index is not None
            return VoteResult(
                status="mined" if mined else "pending",
                transaction=tx,
                block_index=block_index,
                mined=mined,
            )

    def _get_voter(self, registration_id: str) -> User:
        voter = self.database.get_user_by_registration_id(registration_id)
        if not voter:
            raise VoteError("Voter not found")
        return voter

    def has_user_voted(self, registration_id: str) -> bool:
        voter = self._get_voter(registration_id)
        state = self.node.ledger_state(include_pending=True)
        wallet = voter.wallet_address or (
            private_key_to_address(voter.private_key) if voter.private_key else ""
        )
        if not wallet:
            return False
        return vote_nullifier(state.election_id, wallet) in state.nullifiers

    def cast_vote(self, registration_id: str, candidate_id: str) -> bool:
        try:
            result = self.submit_vote(registration_id, candidate_id)
            return result.status in {"pending", "mined"}
        except VoteError:
            return False

    # -- mining -------------------------------------------------------------

    def mine_pending_transactions(self, *, minimum_transactions: int = 1) -> Optional[int]:
        with self._lock:
            if len(self.node.pending_transactions()) < minimum_transactions:
                return None
            block = self.node.mine_once()
            if block is None:
                return None
            self._sync_cache()
            return block.height

    # -- governance / election lifecycle -----------------------------------

    def _submit_governance(
        self,
        tx_type: str,
        payload: dict[str, Any],
        *,
        signer_private_key: str,
        mine: bool = True,
        timestamp: Optional[float] = None,
    ) -> tuple[Transaction, int]:
        with self._lock:
            projected = self.node.ledger_state(include_pending=True)
            body = dict(payload)
            body.setdefault("election_id", projected.election_id)
            address = private_key_to_address(signer_private_key)
            nonce = projected.nonces.get(address, 0)
            try:
                tx = Transaction.create(
                    tx_type,
                    private_key=signer_private_key,
                    nonce=nonce,
                    payload=body,
                    timestamp=timestamp,
                )
            except (TransactionError, ValueError) as exc:
                raise GovernanceError(str(exc)) from exc

            try:
                apply_transaction(
                    projected.copy(), tx, height=self.node.chain.height + 1
                )
            except LedgerError as exc:
                raise GovernanceError(str(exc)) from exc

            existing_height = self._find_tx_block(tx.txid)
            if existing_height is None:
                try:
                    submission = self.node.submit_transaction(tx)
                except (NodeValidationError, NodeError) as exc:
                    raise GovernanceError(str(exc)) from exc
                if not submission.get("accepted") and not submission.get("duplicate"):
                    raise GovernanceError(
                        submission.get("reason") or "transaction rejected"
                    )

            block_index = existing_height
            if mine:
                if block_index is None:
                    self.node.mine_once()
                block_index = self._find_tx_block(tx.txid)
                if block_index is None:
                    raise GovernanceError("transaction was not included in a block")
                self._sync_cache()
            return tx, (block_index if block_index is not None else -1)

    def register_voter(
        self,
        *,
        voter_id: str,
        wallet_address: str,
        signer_private_key: Optional[str] = None,
        commitment: Optional[str] = None,
        mine: bool = True,
    ) -> Transaction:
        state = self.node.ledger_state()
        payload: dict[str, Any] = {
            "voter_id": voter_id,
            "wallet_address": wallet_address,
            "commitment": commitment
            or voter_commitment(state.election_id, voter_id, wallet_address),
        }
        tx, _ = self._submit_governance(
            REGISTER_VOTER,
            payload,
            signer_private_key=signer_private_key or self.node.private_key,
            mine=mine,
        )
        return tx

    def add_candidate(
        self,
        signer_private_key: str,
        *,
        candidate_id: str,
        full_name: str,
        manifesto: str = "",
        mine: bool = True,
    ) -> Transaction:
        tx, _ = self._submit_governance(
            ADD_CANDIDATE,
            {
                "candidate_id": candidate_id,
                "full_name": full_name,
                "manifesto": manifesto,
            },
            signer_private_key=signer_private_key,
            mine=mine,
        )
        return tx

    def update_candidate(
        self,
        signer_private_key: str,
        candidate_id: str,
        *,
        full_name: Optional[str] = None,
        manifesto: Optional[str] = None,
        mine: bool = True,
    ) -> Transaction:
        payload: dict[str, Any] = {"candidate_id": candidate_id}
        if full_name is not None:
            payload["full_name"] = full_name
        if manifesto is not None:
            payload["manifesto"] = manifesto
        tx, _ = self._submit_governance(
            UPDATE_CANDIDATE,
            payload,
            signer_private_key=signer_private_key,
            mine=mine,
        )
        return tx

    def delete_candidate(
        self,
        signer_private_key: str,
        candidate_id: str,
        *,
        mine: bool = True,
    ) -> Transaction:
        tx, _ = self._submit_governance(
            DELETE_CANDIDATE,
            {"candidate_id": candidate_id},
            signer_private_key=signer_private_key,
            mine=mine,
        )
        return tx

    def election_action(
        self,
        signer_private_key: str,
        action: str,
        *,
        mine: bool = True,
        timestamp: Optional[float] = None,
    ) -> Transaction:
        mapping = {
            "start": ELECTION_START,
            "pause": ELECTION_PAUSE,
            "end": ELECTION_END,
        }
        if action not in mapping:
            raise GovernanceError(f"unsupported election action: {action}")
        tx, _ = self._submit_governance(
            mapping[action],
            {},
            signer_private_key=signer_private_key,
            mine=mine,
            timestamp=timestamp,
        )
        return tx

    def add_officer(
        self,
        signer_private_key: str,
        wallet_address: str,
        *,
        mine: bool = True,
    ) -> Transaction:
        tx, _ = self._submit_governance(
            ADD_OFFICER,
            {"wallet_address": wallet_address},
            signer_private_key=signer_private_key,
            mine=mine,
        )
        return tx

    def revoke_officer(
        self,
        signer_private_key: str,
        wallet_address: str,
        *,
        mine: bool = True,
    ) -> Transaction:
        tx, _ = self._submit_governance(
            REVOKE_OFFICER,
            {"wallet_address": wallet_address},
            signer_private_key=signer_private_key,
            mine=mine,
        )
        return tx


__all__ = [
    "GovernanceError",
    "VoteError",
    "VoteResult",
    "VotingEngine",
    "VotingEngineError",
]
