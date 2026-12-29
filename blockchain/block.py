"""Block header, proof-of-work mining, and block validation.

A block commits to its transactions through a Merkle root. The header fields
are hashed canonically to produce the block hash; proof-of-work requires that
hash to have ``difficulty`` leading zero hex digits. The miner signs the block
hash with their secp256k1 key so every block (including genesis) is
attributable to a validator identity.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from typing import Any, Iterable

from .codec import canonical_json_bytes, sha256_hex
from .crypto import (
    CryptoError,
    private_key_to_public_key,
    public_key_to_address,
    sign,
    verify,
)
from .merkle import merkle_root as compute_merkle_root
from .transaction import Transaction, TransactionError, is_hex64

BLOCK_VERSION = 1
ZERO_HASH = "0" * 64


class BlockError(ValueError):
    """Raised when a block is malformed or fails verification."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True)
class Block:
    """An immutable block containing a signed header and transactions."""

    version: int
    height: int
    timestamp: float
    previous_hash: str
    merkle_root: str
    tx_count: int
    difficulty: int
    nonce: int
    miner: str
    miner_pubkey: str
    transactions: tuple[Transaction, ...]
    signature: str

    @property
    def header(self) -> dict[str, Any]:
        """Fields covered by the block hash (everything except signature)."""
        return {
            "version": self.version,
            "height": self.height,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "merkle_root": self.merkle_root,
            "tx_count": self.tx_count,
            "difficulty": self.difficulty,
            "nonce": self.nonce,
            "miner": self.miner,
            "miner_pubkey": self.miner_pubkey,
        }

    @property
    def hash(self) -> str:
        return sha256_hex(
            canonical_json_bytes({"domain": "block-header", **self.header})
        )

    @property
    def work(self) -> int:
        """Expected work represented by this block: 16**difficulty."""
        return 16**self.difficulty

    def meets_target(self) -> bool:
        if self.difficulty < 0:
            return False
        return self.hash.startswith("0" * self.difficulty)

    def verify_signature(self) -> bool:
        try:
            address = public_key_to_address(self.miner_pubkey)
        except (CryptoError, TypeError, ValueError):
            return False
        if address != self.miner:
            return False
        return verify(self.hash, self.signature, self.miner_pubkey)

    def verify(self) -> None:
        """Validate header shape, Merkle root, PoW target, and miner signature."""
        if not _is_int(self.version) or self.version != BLOCK_VERSION:
            raise BlockError(f"unsupported block version: {self.version!r}")
        if not _is_int(self.height) or self.height < 0:
            raise BlockError("block height must be a non-negative integer")
        if (
            isinstance(self.timestamp, bool)
            or not isinstance(self.timestamp, (int, float))
            or not math.isfinite(self.timestamp)
        ):
            raise BlockError("block timestamp must be a finite number")
        if not is_hex64(self.previous_hash):
            raise BlockError("previous_hash must be 64 lowercase hex characters")
        if self.height == 0 and self.previous_hash != ZERO_HASH:
            raise BlockError("genesis previous_hash must be zero hash")
        if self.height > 0 and self.previous_hash == ZERO_HASH:
            raise BlockError("non-genesis block cannot reference zero previous_hash")
        if not is_hex64(self.merkle_root):
            raise BlockError("merkle_root must be 64 lowercase hex characters")
        if not _is_int(self.tx_count) or self.tx_count < 0:
            raise BlockError("tx_count must be a non-negative integer")
        if not isinstance(self.transactions, tuple) or any(
            not isinstance(tx, Transaction) for tx in self.transactions
        ):
            raise BlockError("transactions must be a tuple of Transaction objects")
        if self.tx_count != len(self.transactions):
            raise BlockError("tx_count does not match transactions length")
        if not _is_int(self.difficulty) or self.difficulty < 0:
            raise BlockError("difficulty must be a non-negative integer")
        if not _is_int(self.nonce) or self.nonce < 0:
            raise BlockError("nonce must be a non-negative integer")
        if not is_hex64(self.miner):
            raise BlockError("miner must be a 64-hex wallet address")
        if not isinstance(self.miner_pubkey, str):
            raise BlockError("miner_pubkey must be a string")

        try:
            expected_root = compute_merkle_root([tx.txid for tx in self.transactions])
        except TransactionError as exc:
            raise BlockError(f"invalid transaction: {exc}") from exc
        if expected_root != self.merkle_root:
            raise BlockError("merkle_root does not match transactions")

        if not self.meets_target():
            raise BlockError("block hash does not meet proof-of-work target")
        if not self.verify_signature():
            raise BlockError("invalid block miner signature or identity")

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.header,
            "transactions": [tx.to_dict() for tx in self.transactions],
            "signature": self.signature,
            "hash": self.hash,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Block":
        if not isinstance(data, dict):
            raise BlockError("block must be an object")
        try:
            raw_transactions = data["transactions"]
            if not isinstance(raw_transactions, list):
                raise BlockError("transactions must be a list")
            transactions = tuple(Transaction.from_dict(entry) for entry in raw_transactions)
            block = cls(
                version=data["version"],
                height=data["height"],
                timestamp=data["timestamp"],
                previous_hash=data["previous_hash"],
                merkle_root=data["merkle_root"],
                tx_count=data["tx_count"],
                difficulty=data["difficulty"],
                nonce=data["nonce"],
                miner=data["miner"],
                miner_pubkey=data["miner_pubkey"],
                transactions=transactions,
                signature=data["signature"],
            )
        except BlockError:
            raise
        except (KeyError, TypeError, ValueError, TransactionError) as exc:
            raise BlockError(f"invalid block fields: {exc}") from exc

        if not isinstance(block.timestamp, (int, float)) or isinstance(
            block.timestamp, bool
        ):
            raise BlockError("block timestamp must be a number")
        block = replace(block, timestamp=float(block.timestamp))

        provided_hash = data.get("hash")
        if provided_hash is not None and provided_hash != block.hash:
            raise BlockError("block hash does not match header contents")
        block.verify()
        return block


def mine_block(
    *,
    height: int,
    previous_hash: str,
    transactions: Iterable[Transaction],
    difficulty: int,
    miner_private_key: str,
    timestamp: float | None = None,
    nonce_start: int = 0,
    version: int = BLOCK_VERSION,
) -> Block:
    """Construct and mine a signed block satisfying ``difficulty``.

    ``nonce`` is incremented from ``nonce_start`` until the header hash has
    ``difficulty`` leading zero hex digits, then the hash is signed by the
    miner key.
    """
    if not _is_int(difficulty) or difficulty < 0:
        raise BlockError("difficulty must be a non-negative integer")
    if not _is_int(nonce_start) or nonce_start < 0:
        raise BlockError("nonce_start must be a non-negative integer")

    tx_tuple = tuple(transactions)
    if any(not isinstance(tx, Transaction) for tx in tx_tuple):
        raise BlockError("all transactions must be Transaction objects")

    timestamp_value = float(time.time() if timestamp is None else timestamp)
    if not math.isfinite(timestamp_value):
        raise BlockError("timestamp must be finite")

    try:
        miner_pubkey = private_key_to_public_key(miner_private_key)
        miner = public_key_to_address(miner_pubkey)
        root = compute_merkle_root([tx.txid for tx in tx_tuple])
    except (CryptoError, TransactionError) as exc:
        raise BlockError(f"cannot build block: {exc}") from exc

    prefix = "0" * difficulty
    nonce = nonce_start
    while True:
        candidate = Block(
            version=version,
            height=height,
            timestamp=timestamp_value,
            previous_hash=previous_hash,
            merkle_root=root,
            tx_count=len(tx_tuple),
            difficulty=difficulty,
            nonce=nonce,
            miner=miner,
            miner_pubkey=miner_pubkey,
            transactions=tx_tuple,
            signature="",
        )
        block_hash = candidate.hash
        if block_hash.startswith(prefix):
            signature = sign(block_hash, miner_private_key)
            return replace(candidate, signature=signature)
        nonce += 1


__all__ = [
    "BLOCK_VERSION",
    "ZERO_HASH",
    "Block",
    "BlockError",
    "mine_block",
]
