"""Deterministic ledger state derived purely from replaying the chain.

The ledger validates and applies signed transactions in block order. It is a
pure function of the chain: replaying the same blocks always produces the same
state (voter registry, candidates, election lifecycle, tallies, nullifiers,
officer roles and sender nonces). Election results and eligibility are read
from this state, not from SQLite.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

from .transaction import (
    TX_TYPES,
    Transaction,
    is_hex64,
    vote_nullifier,
    voter_commitment,
)

GENESIS = "genesis"
REGISTER_VOTER = "register_voter"
ADD_CANDIDATE = "add_candidate"
UPDATE_CANDIDATE = "update_candidate"
DELETE_CANDIDATE = "delete_candidate"
ELECTION_START = "election_start"
ELECTION_PAUSE = "election_pause"
ELECTION_END = "election_end"
VOTE = "vote"
ADD_OFFICER = "add_officer"
REVOKE_OFFICER = "revoke_officer"

ELECTION_STATUSES = frozenset({"not_started", "active", "paused", "ended"})


class LedgerError(ValueError):
    """Raised when a transaction violates ledger/state-transition rules."""


@dataclass
class LedgerState:
    """Derived election state after replaying a prefix of the chain."""

    network_id: str | None = None
    election_id: str = "default"
    officers: set[str] = field(default_factory=set)
    voters: dict[str, str] = field(default_factory=dict)  # voter_id -> wallet
    wallets: dict[str, str] = field(default_factory=dict)  # wallet -> voter_id
    voter_commitments: dict[str, str] = field(default_factory=dict)  # voter_id -> commitment
    candidates: dict[str, dict[str, Any]] = field(default_factory=dict)
    election_status: str = "not_started"
    election_updated_at: float | None = None
    tallies: dict[str, int] = field(default_factory=dict)
    nullifiers: set[str] = field(default_factory=set)
    votes: list[dict[str, Any]] = field(default_factory=list)
    nonces: dict[str, int] = field(default_factory=dict)  # address -> next nonce
    total_votes: int = 0

    def copy(self) -> "LedgerState":
        return LedgerState(
            network_id=self.network_id,
            election_id=self.election_id,
            officers=set(self.officers),
            voters=dict(self.voters),
            wallets=dict(self.wallets),
            voter_commitments=dict(self.voter_commitments),
            candidates={key: dict(value) for key, value in self.candidates.items()},
            election_status=self.election_status,
            election_updated_at=self.election_updated_at,
            tallies=dict(self.tallies),
            nullifiers=set(self.nullifiers),
            votes=[dict(vote) for vote in self.votes],
            nonces=dict(self.nonces),
            total_votes=self.total_votes,
        )

    def results(self) -> dict[str, Any]:
        return {
            "election_id": self.election_id,
            "status": self.election_status,
            "total_votes": self.total_votes,
            "tallies": dict(self.tallies),
        }


def _require_non_empty_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LedgerError(f"payload.{key} must be a non-empty string")
    return value.strip()


def _require_hex_address(payload: dict[str, Any], key: str = "wallet_address") -> str:
    value = payload.get(key)
    if not is_hex64(value):
        raise LedgerError(f"payload.{key} must be a 64-hex address")
    return value


def _require_officer(state: LedgerState, sender: str, tx_type: str) -> None:
    if sender not in state.officers:
        raise LedgerError(f"{tx_type} requires an authorized officer key")


def _check_nonce(state: LedgerState, sender: str, nonce: int) -> None:
    expected = state.nonces.get(sender, 0)
    if nonce != expected:
        raise LedgerError(
            f"invalid nonce for {sender}: expected {expected}, got {nonce}"
        )


def _payload_matches_election(
    state: LedgerState, payload: dict[str, Any], tx_type: str
) -> None:
    if "election_id" in payload and payload["election_id"] != state.election_id:
        raise LedgerError(f"{tx_type} references unknown election")


def _apply_genesis(
    state: LedgerState, tx: Transaction, sender: str, height: int
) -> None:
    if height != 0 or state.network_id is not None:
        raise LedgerError("genesis transaction is only allowed at height 0")
    payload = tx.payload
    network_id = _require_non_empty_string(payload, "network_id")
    officers_payload = payload.get("officers", [])
    if not isinstance(officers_payload, (list, tuple)):
        raise LedgerError("payload.officers must be a list of addresses")
    officers = set()
    for address in officers_payload:
        if not is_hex64(address):
            raise LedgerError("payload.officers entries must be 64-hex addresses")
        officers.add(address)
    election_id = payload.get("election_id", "default")
    if not isinstance(election_id, str) or not election_id.strip():
        raise LedgerError("payload.election_id must be a non-empty string")

    state.network_id = network_id
    state.election_id = election_id.strip()
    state.officers = officers | {sender}
    state.election_updated_at = float(tx.timestamp)


def _apply_register_voter(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
    tx: Transaction,
) -> None:
    _require_officer(state, sender, REGISTER_VOTER)
    if state.election_status == "ended":
        raise LedgerError("cannot register voters after election ended")
    _payload_matches_election(state, payload, REGISTER_VOTER)
    voter_id = payload.get("voter_id", payload.get("registration_id"))
    if not isinstance(voter_id, str) or not voter_id.strip():
        raise LedgerError("payload.voter_id must be a non-empty string")
    voter_id = voter_id.strip()
    wallet_address = _require_hex_address(payload, "wallet_address")
    if voter_id in state.voters:
        raise LedgerError(f"voter already registered: {voter_id}")
    if wallet_address in state.wallets:
        raise LedgerError("wallet address already registered to another voter")

    expected_commitment = voter_commitment(
        state.election_id, voter_id, wallet_address
    )
    supplied_commitment = payload.get("commitment")
    if supplied_commitment is not None:
        if not isinstance(supplied_commitment, str):
            raise LedgerError("payload.commitment must be a string")
        if supplied_commitment != expected_commitment:
            raise LedgerError("voter commitment does not match wallet")

    state.voters[voter_id] = wallet_address
    state.wallets[wallet_address] = voter_id
    state.voter_commitments[voter_id] = expected_commitment


def _apply_add_candidate(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
    tx: Transaction,
) -> None:
    _require_officer(state, sender, ADD_CANDIDATE)
    if state.election_status != "not_started":
        raise LedgerError("candidates are locked once the election has started")
    _payload_matches_election(state, payload, ADD_CANDIDATE)
    candidate_id = _require_non_empty_string(payload, "candidate_id")
    full_name = _require_non_empty_string(payload, "full_name")
    manifesto = payload.get("manifesto", "")
    if not isinstance(manifesto, str):
        raise LedgerError("payload.manifesto must be a string")
    if candidate_id in state.candidates:
        raise LedgerError(f"candidate already exists: {candidate_id}")
    timestamp = float(tx.timestamp)
    state.candidates[candidate_id] = {
        "candidate_id": candidate_id,
        "full_name": full_name,
        "manifesto": manifesto,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    state.tallies[candidate_id] = 0


def _apply_update_candidate(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
    tx: Transaction,
) -> None:
    _require_officer(state, sender, UPDATE_CANDIDATE)
    if state.election_status != "not_started":
        raise LedgerError("candidates are locked once the election has started")
    _payload_matches_election(state, payload, UPDATE_CANDIDATE)
    candidate_id = _require_non_empty_string(payload, "candidate_id")
    if candidate_id not in state.candidates:
        raise LedgerError(f"unknown candidate: {candidate_id}")
    if "full_name" not in payload and "manifesto" not in payload:
        raise LedgerError("payload must contain full_name or manifesto to update")

    existing = state.candidates[candidate_id]
    updated = dict(existing)
    if "full_name" in payload:
        updated["full_name"] = _require_non_empty_string(payload, "full_name")
    if "manifesto" in payload:
        manifesto = payload["manifesto"]
        if not isinstance(manifesto, str):
            raise LedgerError("payload.manifesto must be a string")
        updated["manifesto"] = manifesto
    updated["updated_at"] = float(tx.timestamp)
    state.candidates[candidate_id] = updated


def _apply_delete_candidate(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
) -> None:
    _require_officer(state, sender, DELETE_CANDIDATE)
    if state.election_status != "not_started":
        raise LedgerError("candidates are locked once the election has started")
    _payload_matches_election(state, payload, DELETE_CANDIDATE)
    candidate_id = _require_non_empty_string(payload, "candidate_id")
    if candidate_id not in state.candidates:
        raise LedgerError(f"unknown candidate: {candidate_id}")
    del state.candidates[candidate_id]
    state.tallies.pop(candidate_id, None)


def _apply_election_start(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
    tx: Transaction,
) -> None:
    _require_officer(state, sender, ELECTION_START)
    _payload_matches_election(state, payload, ELECTION_START)
    if state.election_status not in {"not_started", "paused"}:
        raise LedgerError(
            f"cannot start election from status {state.election_status}"
        )
    state.election_status = "active"
    state.election_updated_at = float(tx.timestamp)


def _apply_election_pause(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
    tx: Transaction,
) -> None:
    _require_officer(state, sender, ELECTION_PAUSE)
    _payload_matches_election(state, payload, ELECTION_PAUSE)
    if state.election_status != "active":
        raise LedgerError(
            f"cannot pause election from status {state.election_status}"
        )
    state.election_status = "paused"
    state.election_updated_at = float(tx.timestamp)


def _apply_election_end(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
    tx: Transaction,
) -> None:
    _require_officer(state, sender, ELECTION_END)
    _payload_matches_election(state, payload, ELECTION_END)
    if state.election_status not in {"active", "paused"}:
        raise LedgerError(f"cannot end election from status {state.election_status}")
    state.election_status = "ended"
    state.election_updated_at = float(tx.timestamp)


def _apply_vote(
    state: LedgerState,
    tx: Transaction,
    sender: str,
    payload: dict[str, Any],
    height: int,
) -> None:
    if state.election_status != "active":
        raise LedgerError(
            f"votes are only accepted while election is active (status: {state.election_status})"
        )
    if sender not in state.wallets:
        raise LedgerError("vote sender is not a registered voter wallet")
    candidate_id = _require_non_empty_string(payload, "candidate_id")
    if candidate_id not in state.candidates:
        raise LedgerError(f"unknown candidate: {candidate_id}")
    _payload_matches_election(state, payload, VOTE)
    election_id = payload.get("election_id", state.election_id)
    nullifier = vote_nullifier(election_id, sender)
    supplied_nullifier = payload.get("nullifier")
    if supplied_nullifier is not None and supplied_nullifier != nullifier:
        raise LedgerError("vote nullifier does not match voter wallet")
    if nullifier in state.nullifiers:
        raise LedgerError("voter has already voted in this election")

    state.nullifiers.add(nullifier)
    state.tallies[candidate_id] += 1
    state.total_votes += 1
    state.votes.append(
        {
            "nullifier": nullifier,
            "wallet_address": sender,
            "voter_id": state.wallets.get(sender),
            "candidate_id": candidate_id,
            "election_id": election_id,
            "txid": tx.txid,
            "height": height,
        }
    )


def _apply_add_officer(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
) -> None:
    _require_officer(state, sender, ADD_OFFICER)
    _payload_matches_election(state, payload, ADD_OFFICER)
    wallet_address = _require_hex_address(payload, "wallet_address")
    if wallet_address in state.officers:
        raise LedgerError("address is already an active officer")
    state.officers.add(wallet_address)


def _apply_revoke_officer(
    state: LedgerState,
    sender: str,
    payload: dict[str, Any],
) -> None:
    _require_officer(state, sender, REVOKE_OFFICER)
    _payload_matches_election(state, payload, REVOKE_OFFICER)
    wallet_address = _require_hex_address(payload, "wallet_address")
    if wallet_address not in state.officers:
        raise LedgerError("address is not an active officer")
    if len(state.officers) <= 1:
        raise LedgerError("cannot revoke the last active officer")
    state.officers.remove(wallet_address)


def apply_transaction(
    state: LedgerState, tx: Transaction, *, height: int = 0
) -> LedgerState:
    """Validate and apply one transaction to ``state`` in place."""
    if not isinstance(tx, Transaction):
        raise LedgerError("expected a Transaction")
    if tx.type not in TX_TYPES:
        raise LedgerError(f"unknown transaction type: {tx.type}")
    if not tx.verify_signature():
        raise LedgerError("invalid transaction signature or shape")
    try:
        sender = tx.sender_address
    except (ValueError, TypeError) as exc:
        raise LedgerError(f"invalid sender public key: {exc}") from exc

    _check_nonce(state, sender, tx.nonce)

    if tx.type == GENESIS:
        _apply_genesis(state, tx, sender, height)
    elif tx.type == REGISTER_VOTER:
        _apply_register_voter(state, sender, tx.payload, tx)
    elif tx.type == ADD_CANDIDATE:
        _apply_add_candidate(state, sender, tx.payload, tx)
    elif tx.type == UPDATE_CANDIDATE:
        _apply_update_candidate(state, sender, tx.payload, tx)
    elif tx.type == DELETE_CANDIDATE:
        _apply_delete_candidate(state, sender, tx.payload)
    elif tx.type == ELECTION_START:
        _apply_election_start(state, sender, tx.payload, tx)
    elif tx.type == ELECTION_PAUSE:
        _apply_election_pause(state, sender, tx.payload, tx)
    elif tx.type == ELECTION_END:
        _apply_election_end(state, sender, tx.payload, tx)
    elif tx.type == VOTE:
        _apply_vote(state, tx, sender, tx.payload, height)
    elif tx.type == ADD_OFFICER:
        _apply_add_officer(state, sender, tx.payload)
    elif tx.type == REVOKE_OFFICER:
        _apply_revoke_officer(state, sender, tx.payload)
    else:  # pragma: no cover - guarded above
        raise LedgerError(f"unsupported transaction type: {tx.type}")

    state.nonces[sender] = tx.nonce + 1
    return state


def apply_block(state: LedgerState, block: Any) -> LedgerState:
    """Apply all transactions in a block in order."""
    height = block.height
    for tx in block.transactions:
        apply_transaction(state, tx, height=height)
    return state


def replay_chain(
    blocks: Sequence[Any],
    *,
    expected_network_id: str | None = None,
) -> LedgerState:
    """Replay a chain from genesis and return the derived ledger state."""
    if not blocks:
        raise LedgerError("cannot replay an empty chain")
    state = LedgerState()
    for index, block in enumerate(blocks):
        if block.height != index:
            raise LedgerError(f"block at index {index} has height {block.height}")
        for tx_index, tx in enumerate(block.transactions):
            if index == 0 and tx_index == 0 and tx.type != GENESIS:
                raise LedgerError("first transaction of genesis block must be genesis")
            apply_transaction(state, tx, height=index)
        if index == 0 and state.network_id is None:
            raise LedgerError("genesis block must contain a genesis transaction")
    if state.network_id is None:
        raise LedgerError("chain has no genesis transaction")
    if expected_network_id is not None and state.network_id != expected_network_id:
        raise LedgerError(
            f"network id mismatch: expected {expected_network_id}, got {state.network_id}"
        )
    return state


__all__ = [
    "ADD_CANDIDATE",
    "ADD_OFFICER",
    "DELETE_CANDIDATE",
    "ELECTION_END",
    "ELECTION_PAUSE",
    "ELECTION_START",
    "ELECTION_STATUSES",
    "GENESIS",
    "LedgerError",
    "LedgerState",
    "REGISTER_VOTER",
    "REVOKE_OFFICER",
    "UPDATE_CANDIDATE",
    "VOTE",
    "apply_block",
    "apply_transaction",
    "replay_chain",
]
