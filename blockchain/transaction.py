"""Typed, signed blockchain transactions with deterministic IDs."""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from .codec import canonical_json_bytes, hash_dict, sha256_hex
from .crypto import CryptoError, private_key_to_public_key, public_key_to_address, sign, verify

TX_TYPES = frozenset(
    {
        "genesis",
        "register_voter",
        "add_candidate",
        "update_candidate",
        "delete_candidate",
        "election_start",
        "election_pause",
        "election_end",
        "vote",
        "add_officer",
        "revoke_officer",
    }
)

HEX64 = frozenset("0123456789abcdef")


class TransactionError(ValueError):
    """Raised when a transaction is malformed or fails verification."""


def is_hex64(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in HEX64 for char in value)
    )


@dataclass(frozen=True)
class Transaction:
    """A signed state transition.

    The transaction ID is derived deterministically from the unsigned fields
    (domain-separated with ``"tx"``), and the signature is an ECDSA signature
    over the same canonical unsigned payload.
    """

    type: str
    from_pubkey: str
    nonce: int
    timestamp: float
    payload: dict[str, Any]
    signature: str

    @property
    def unsigned_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "from_pubkey": self.from_pubkey,
            "nonce": self.nonce,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }

    @property
    def signing_payload(self) -> dict[str, Any]:
        return {"domain": "tx", **self.unsigned_dict}

    @property
    def signing_bytes(self) -> bytes:
        try:
            return canonical_json_bytes(self.signing_payload)
        except (TypeError, ValueError) as exc:
            raise TransactionError(f"transaction payload is not serializable: {exc}") from exc

    @property
    def txid(self) -> str:
        return sha256_hex(self.signing_bytes)

    @property
    def sender_address(self) -> str:
        return public_key_to_address(self.from_pubkey)

    def verify_signature(self) -> bool:
        """Validate shape and signature (business rules belong to the ledger)."""
        if not isinstance(self.type, str) or self.type not in TX_TYPES:
            return False
        if not isinstance(self.from_pubkey, str) or len(self.from_pubkey) != 66:
            return False
        if isinstance(self.nonce, bool) or not isinstance(self.nonce, int) or self.nonce < 0:
            return False
        if (
            isinstance(self.timestamp, bool)
            or not isinstance(self.timestamp, (int, float))
            or not math.isfinite(self.timestamp)
        ):
            return False
        if not isinstance(self.payload, dict):
            return False
        if not isinstance(self.signature, str) or len(self.signature) != 128:
            return False
        try:
            message = self.signing_bytes
        except TransactionError:
            return False
        return verify(message, self.signature, self.from_pubkey)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "from_pubkey": self.from_pubkey,
            "nonce": self.nonce,
            "timestamp": self.timestamp,
            "payload": self.payload,
            "signature": self.signature,
            "txid": self.txid,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Transaction":
        if not isinstance(data, dict):
            raise TransactionError("transaction must be an object")
        try:
            tx_type = data["type"]
            from_pubkey = data["from_pubkey"]
            nonce = data["nonce"]
            timestamp = float(data["timestamp"])
            payload = data["payload"]
            signature = data["signature"]
        except (KeyError, TypeError, ValueError) as exc:
            raise TransactionError(f"invalid transaction fields: {exc}") from exc
        if not isinstance(payload, dict):
            raise TransactionError("transaction payload must be an object")
        transaction = cls(
            type=tx_type,
            from_pubkey=from_pubkey,
            nonce=nonce,
            timestamp=timestamp,
            payload=payload,
            signature=signature,
        )
        provided_txid = data.get("txid")
        if provided_txid is not None and provided_txid != transaction.txid:
            raise TransactionError("transaction ID does not match contents")
        return transaction

    @classmethod
    def create(
        cls,
        tx_type: str,
        *,
        private_key: str,
        nonce: int,
        payload: dict[str, Any],
        timestamp: float | None = None,
    ) -> "Transaction":
        if tx_type not in TX_TYPES:
            raise TransactionError(f"unknown transaction type: {tx_type}")
        if isinstance(nonce, bool) or not isinstance(nonce, int) or nonce < 0:
            raise TransactionError("nonce must be a non-negative integer")
        if not isinstance(payload, dict):
            raise TransactionError("payload must be an object")
        timestamp_value = float(time.time() if timestamp is None else timestamp)
        if not math.isfinite(timestamp_value):
            raise TransactionError("timestamp must be finite")
        from_pubkey = private_key_to_public_key(private_key)
        unsigned = cls(
            type=tx_type,
            from_pubkey=from_pubkey,
            nonce=nonce,
            timestamp=timestamp_value,
            payload=payload,
            signature="",
        )
        signature = sign(unsigned.signing_bytes, private_key)
        return cls(
            type=tx_type,
            from_pubkey=from_pubkey,
            nonce=nonce,
            timestamp=timestamp_value,
            payload=payload,
            signature=signature,
        )


def create_genesis_transaction(
    network_id: str,
    private_key: str,
    *,
    officers: list[str] | tuple[str, ...] = (),
    election_id: str = "default",
    timestamp: float = 0.0,
) -> Transaction:
    """Create the genesis transaction that seeds network and officer identity."""
    return Transaction.create(
        "genesis",
        private_key=private_key,
        nonce=0,
        payload={
            "network_id": network_id,
            "officers": list(officers),
            "election_id": election_id,
        },
        timestamp=timestamp,
    )


def vote_nullifier(election_id: str, wallet_address: str) -> str:
    """Deterministic per-election nullifier preventing double voting."""
    return hash_dict(
        {
            "domain": "vote-nullifier",
            "election_id": election_id,
            "wallet_address": wallet_address,
        }
    )


def voter_commitment(
    election_id: str, voter_id: str, wallet_address: str
) -> str:
    """Deterministic on-chain commitment binding a voter id to a wallet."""
    return hash_dict(
        {
            "domain": "voter-commitment",
            "election_id": election_id,
            "voter_id": voter_id,
            "wallet_address": wallet_address,
        }
    )


__all__ = [
    "TX_TYPES",
    "Transaction",
    "TransactionError",
    "create_genesis_transaction",
    "vote_nullifier",
    "voter_commitment",
    "is_hex64",
    "CryptoError",
]
