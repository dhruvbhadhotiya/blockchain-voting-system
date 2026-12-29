"""Voting engine handling vote validation and mining logic (Phase 4)."""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Dict, Optional

from blockchain.blockchain import Blockchain, Transaction, hash_dict
from database import DatabaseManager, User


class VoteError(Exception):
    """Raised when a vote cannot be processed."""


@dataclass(slots=True)
class VoteResult:
    status: str
    transaction: Transaction
    block_index: Optional[int] = None
    mined: bool = False


class VotingEngine:
    """Coordinates vote submission, validation, and mining."""

    def __init__(
        self,
        blockchain: Blockchain,
        database: DatabaseManager,
        *,
        auto_mine_threshold: int = 0,
    ) -> None:
        self.blockchain = blockchain
        self.database = database
        self.auto_mine_threshold = max(auto_mine_threshold, 0)

    def submit_vote(
        self,
        registration_id: str,
        candidate_id: str,
        *,
        timestamp: Optional[float] = None,
        vote_signature: Optional[str] = None,
    ) -> VoteResult:
        voter = self._get_voter(registration_id)
        wallet_address = voter.wallet_address

        if self._has_cast_vote(wallet_address):
            raise VoteError("Voter has already cast a vote")

        if not candidate_id:
            raise VoteError("candidate_id is required")

        timestamp = float(timestamp or time.time())
        signature = vote_signature or self._generate_signature(
            registration_id=registration_id,
            wallet_address=wallet_address,
            candidate_id=candidate_id,
            timestamp=timestamp,
        )

        transaction = Transaction(
            voter_address=wallet_address,
            candidate_id=candidate_id,
            vote_signature=signature,
            timestamp=timestamp,
        )
        self.blockchain.add_transaction(transaction)

        mined_block = None
        if self.auto_mine_threshold and len(self.blockchain.pending_transactions) >= self.auto_mine_threshold:
            mined_block = self.blockchain.mine_pending_transactions()

        return VoteResult(
            status="mined" if mined_block else "pending",
            transaction=transaction,
            block_index=mined_block.index if mined_block else None,
            mined=mined_block is not None,
        )

    def mine_pending_transactions(self, *, minimum_transactions: int = 1) -> Optional[int]:
        if len(self.blockchain.pending_transactions) < minimum_transactions:
            return None
        mined_block = self.blockchain.mine_pending_transactions()
        return mined_block.index if mined_block else None

    def _get_voter(self, registration_id: str) -> User:
        voter = self.database.get_user_by_registration_id(registration_id)
        if not voter:
            raise VoteError("Voter not found")
        return voter

    def _has_cast_vote(self, wallet_address: str) -> bool:
        for pending in self.blockchain.pending_transactions:
            if pending.voter_address == wallet_address:
                return True

        for block in self.blockchain.chain[1:]:  # skip genesis
            for transaction in block.transactions:
                if transaction.voter_address == wallet_address:
                    return True
        return False

    @staticmethod
    def _generate_signature(
        *,
        registration_id: str,
        wallet_address: str,
        candidate_id: str,
        timestamp: float,
    ) -> str:
        payload: Dict[str, str | float] = {
            "registration_id": registration_id,
            "wallet_address": wallet_address,
            "candidate_id": candidate_id,
            "timestamp": timestamp,
            "nonce": datetime.now(UTC).isoformat(),
        }
        return hash_dict(payload)

    def has_user_voted(self, registration_id: str) -> bool:
        """Check if a user has already cast a vote."""
        voter = self._get_voter(registration_id)
        return self._has_cast_vote(voter.wallet_address)

    def cast_vote(self, registration_id: str, candidate_id: str) -> bool:
        """Cast a vote for a candidate."""
        try:
            result = self.submit_vote(registration_id, candidate_id)
            return result.status in ["pending", "mined"]
        except VoteError:
            return False


__all__ = ["VotingEngine", "VoteError", "VoteResult"]
