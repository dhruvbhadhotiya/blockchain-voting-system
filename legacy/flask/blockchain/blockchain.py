"""Core blockchain implementation for the voting system (Phase 1)."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

_DEFAULT_CHAIN_FILENAME = Path("data/blockchain.json")
_EMPTY_HASH = sha256(b"").hexdigest()


@dataclass(slots=True)
class Transaction:
    """Represents a single vote transaction."""

    voter_address: str
    candidate_id: str
    vote_signature: str
    timestamp: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "voter_address": self.voter_address,
            "candidate_id": self.candidate_id,
            "vote_signature": self.vote_signature,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Transaction":
        return cls(
            voter_address=data["voter_address"],
            candidate_id=data["candidate_id"],
            vote_signature=data["vote_signature"],
            timestamp=float(data["timestamp"]),
        )

    def hash(self) -> str:
        return hash_dict(self.to_dict())


def hash_dict(data: Dict[str, Any]) -> str:
    """Create a deterministic SHA-256 hash for a dictionary."""

    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


def _pairwise_hash(values: Sequence[str]) -> List[str]:
    hashed: List[str] = []
    total = len(values)
    for index in range(0, total, 2):
        left = values[index]
        right = values[index + 1] if index + 1 < total else left
        hashed.append(sha256(f"{left}{right}".encode("utf-8")).hexdigest())
    return hashed


def calculate_merkle_root(transactions: Sequence[Transaction]) -> str:
    """Calculate the merkle root for a list of transactions."""

    if not transactions:
        return _EMPTY_HASH

    layer = [txn.hash() for txn in transactions]
    while len(layer) > 1:
        layer = _pairwise_hash(layer)
    return layer[0]


@dataclass(slots=True)
class Block:
    """Represents a block in the blockchain."""

    index: int
    timestamp: float
    transactions: List[Transaction]
    previous_hash: str
    nonce: int = 0
    merkle_root: str = field(default_factory=lambda: _EMPTY_HASH)
    hash: str = field(default_factory=lambda: _EMPTY_HASH)

    def calculate_hash(self) -> str:
        block_data = {
            "index": self.index,
            "timestamp": self.timestamp,
            "transactions": [txn.to_dict() for txn in self.transactions],
            "previous_hash": self.previous_hash,
            "nonce": self.nonce,
            "merkle_root": self.merkle_root,
        }
        return hash_dict(block_data)

    def update_merkle_root(self) -> None:
        self.merkle_root = calculate_merkle_root(self.transactions)

    def mine(self, difficulty: int) -> None:
        prefix = "0" * max(difficulty, 0)
        if not prefix:
            # Zero difficulty means immediate acceptance.
            self.hash = self.calculate_hash()
            return

        while True:
            self.hash = self.calculate_hash()
            if self.hash.startswith(prefix):
                return
            self.nonce += 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "transactions": [txn.to_dict() for txn in self.transactions],
            "previous_hash": self.previous_hash,
            "nonce": self.nonce,
            "merkle_root": self.merkle_root,
            "hash": self.hash,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Block":
        transactions = [Transaction.from_dict(entry) for entry in data.get("transactions", [])]
        block = cls(
            index=int(data["index"]),
            timestamp=float(data["timestamp"]),
            transactions=transactions,
            previous_hash=data["previous_hash"],
            nonce=int(data.get("nonce", 0)),
            merkle_root=data.get("merkle_root", _EMPTY_HASH),
            hash=data.get("hash", _EMPTY_HASH),
        )

        expected_merkle = calculate_merkle_root(block.transactions)
        if block.merkle_root != expected_merkle:
            block.merkle_root = expected_merkle
        if not block.hash or block.hash != block.calculate_hash():
            block.hash = block.calculate_hash()
        return block


class Blockchain:
    """Simple proof-of-work blockchain tailored for voting transactions."""

    def __init__(
        self,
        *,
        difficulty: int = 3,
        chain_file: Path | str = _DEFAULT_CHAIN_FILENAME,
    ) -> None:
        self.difficulty = max(difficulty, 0)
        self.chain_file = Path(chain_file)
        self.chain: List[Block] = []
        self.pending_transactions: List[Transaction] = []
        self._load_or_initialize_chain()

    def _load_or_initialize_chain(self) -> None:
        if self.chain_file.exists():
            self.load()
        else:
            self.chain_file.parent.mkdir(parents=True, exist_ok=True)
            self._create_genesis_block()
            self.save()

    def _create_genesis_block(self) -> None:
        genesis_block = Block(
            index=0,
            timestamp=time.time(),
            transactions=[],
            previous_hash="0" * 64,
        )
        genesis_block.update_merkle_root()
        genesis_block.mine(self.difficulty)
        self.chain = [genesis_block]

    @property
    def last_block(self) -> Block:
        return self.chain[-1]

    def add_transaction(self, transaction: Transaction) -> None:
        self.pending_transactions.append(transaction)

    def mine_pending_transactions(self) -> Optional[Block]:
        if not self.pending_transactions:
            return None

        new_block = Block(
            index=len(self.chain),
            timestamp=time.time(),
            transactions=list(self.pending_transactions),
            previous_hash=self.last_block.hash,
        )
        new_block.update_merkle_root()
        new_block.mine(self.difficulty)
        self.chain.append(new_block)
        self.pending_transactions.clear()
        self.save()
        return new_block

    def is_chain_valid(self) -> bool:
        if not self.chain:
            return False

        for index in range(1, len(self.chain)):
            current = self.chain[index]
            previous = self.chain[index - 1]

            if current.previous_hash != previous.hash:
                return False

            if current.calculate_hash() != current.hash:
                return False

            expected_merkle = calculate_merkle_root(current.transactions)
            if expected_merkle != current.merkle_root:
                return False

        return True

    def save(self) -> None:
        self.chain_file.parent.mkdir(parents=True, exist_ok=True)
        serialized = [block.to_dict() for block in self.chain]
        with self.chain_file.open("w", encoding="utf-8") as file:
            json.dump(serialized, file, indent=2)

    def load(self) -> None:
        with self.chain_file.open("r", encoding="utf-8") as file:
            content = file.read().strip()
            if not content:
                self._create_genesis_block()
                self.save()
                return
            serialized = json.loads(content)

        if not isinstance(serialized, list):
            raise ValueError("Invalid blockchain file format")

        self.chain = [Block.from_dict(entry) for entry in serialized]
        if not self.chain:
            self._create_genesis_block()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "difficulty": self.difficulty,
            "chain": [block.to_dict() for block in self.chain],
            "pending_transactions": [txn.to_dict() for txn in self.pending_transactions],
        }

    def reset_chain(self) -> None:
        self._create_genesis_block()
        self.pending_transactions.clear()
        self.save()


__all__ = [
    "Transaction",
    "Block",
    "Blockchain",
    "calculate_merkle_root",
    "hash_dict",
]
