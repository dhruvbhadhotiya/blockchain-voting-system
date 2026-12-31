"""JSON serialization helpers shared by the Flask portals (Phase 3).

The chain core exposes deterministic ``Transaction.to_dict`` / ``Block.to_dict``
shapes. Portal routes also preserve a few legacy fields (``index``,
``candidate_id``, ``voter_address``, ``vote_signature``) so existing UI pages
and clients keep working while reading ledger-derived data.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .transaction import Transaction

_STATUS_ALIASES = {"active": "in_progress"}


def iso_timestamp(value: object) -> str | None:
    """Convert a unix timestamp (seconds) to an ISO-8601 UTC string."""
    if value is None:
        return None
    if isinstance(value, str) and value:
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(float(value), UTC).isoformat()


def portal_election_status(status: str) -> str:
    """Map ledger status names to the legacy portal status names."""
    return _STATUS_ALIASES.get(status, status)


def serialize_transaction(tx: Transaction, *, aliases: bool = True) -> dict[str, Any]:
    """Serialize a transaction, adding legacy flat fields for vote receipts."""
    data = tx.to_dict()
    if not aliases:
        return data
    try:
        sender = tx.sender_address
    except (ValueError, TypeError):
        sender = ""
    data["sender_address"] = sender
    payload = tx.payload if isinstance(tx.payload, dict) else {}
    data["type"] = tx.type
    if tx.type == "vote":
        data["candidate_id"] = payload.get("candidate_id")
        data["voter_address"] = sender
        data["vote_signature"] = tx.signature
        data["election_id"] = payload.get("election_id")
        data["nullifier"] = payload.get("nullifier")
    else:
        for key in (
            "candidate_id",
            "full_name",
            "manifesto",
            "voter_id",
            "wallet_address",
            "election_id",
            "commitment",
        ):
            if key in payload:
                data[key] = payload[key]
    return data


def serialize_block(block: Any) -> dict[str, Any]:
    """Serialize a block with an ``index`` alias for the explorer UI."""
    data = block.to_dict()
    data["index"] = block.height
    data["transactions"] = [
        serialize_transaction(tx) for tx in block.transactions
    ]
    data["transaction_count"] = len(block.transactions)
    return data


def serialize_candidate(candidate_id: str, candidate: dict[str, Any], index: int = 0) -> dict[str, Any]:
    """Serialize a ledger candidate entry into the portal candidate shape."""
    return {
        "id": candidate.get("id", index),
        "candidate_id": candidate.get("candidate_id", candidate_id),
        "full_name": candidate.get("full_name", ""),
        "manifesto": candidate.get("manifesto", ""),
        "created_at": iso_timestamp(candidate.get("created_at")),
        "updated_at": iso_timestamp(candidate.get("updated_at")),
    }


__all__ = [
    "iso_timestamp",
    "portal_election_status",
    "serialize_block",
    "serialize_candidate",
    "serialize_transaction",
]
