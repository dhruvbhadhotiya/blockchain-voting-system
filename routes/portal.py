"""Shared helpers for portal blueprints backed by the on-chain ledger."""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from flask import current_app

from auth import AuthSession
from blockchain.ledger import LedgerState
from blockchain.serialization import (
    iso_timestamp,
    portal_election_status,
    serialize_candidate,
)
from database import Officer, User

logger = logging.getLogger(__name__)


def get_database():
    return current_app.config["DATABASE_MANAGER"]


def get_node():
    return current_app.config["NODE"]


def get_voting_engine():
    return current_app.config["VOTING_ENGINE"]


def current_officer() -> Officer | None:
    """Return the database officer for the logged-in officer session."""
    username = AuthSession.current_user()
    if not username:
        return None
    manager = current_app.config["OFFICER_MANAGER"]
    officer = manager.database.get_officer_by_username(
        manager.normalize_username(username)
    )
    if officer is None:
        return None
    return manager.ensure_signing_key(officer)


def current_user_record() -> User | None:
    """Return the database voter record for the logged-in voter session."""
    registration_id = AuthSession.current_user()
    if not registration_id:
        return None
    return get_database().get_user_by_registration_id(registration_id)


def election_state_payload(state: LedgerState) -> dict[str, Any]:
    """Serialize ledger election state using portal status vocabulary."""
    updated = iso_timestamp(state.election_updated_at)
    if updated is None:
        updated = datetime.now(UTC).isoformat()
    return {
        "status": portal_election_status(state.election_status),
        "ledger_status": state.election_status,
        "election_id": state.election_id,
        "updated_at": updated,
    }


def candidates_from_state(state: LedgerState) -> list[dict[str, Any]]:
    """Serialize ledger candidates into portal candidate dictionaries."""
    items: list[dict[str, Any]] = []
    for index, (candidate_id, candidate) in enumerate(state.candidates.items(), start=1):
        items.append(serialize_candidate(candidate_id, candidate, index=index))
    return items


def set_officer_role_on_chain(
    engine: Any,
    node: Any,
    wallet_address: str,
    active: bool,
    *,
    mine: bool = True,
) -> bool:
    """Mirror an officer account's active flag into the on-chain officer set.

    Returns ``True`` when a transaction was submitted. The node's validator key
    is the genesis officer that bootstraps later officer additions/revocations.
    """
    if not wallet_address:
        return False
    state = node.ledger_state(include_pending=True)
    if active and wallet_address not in state.officers:
        engine.add_officer(node.private_key, wallet_address, mine=mine)
        return True
    if not active and wallet_address in state.officers:
        engine.revoke_officer(node.private_key, wallet_address, mine=mine)
        return True
    return False


def sync_officers_to_chain(database_manager: Any, officer_manager: Any, engine: Any, node: Any) -> None:
    """Reconcile database officer accounts with the chain's officer roles."""
    officer_manager.ensure_all_signing_keys()
    from voting_engine import GovernanceError

    for officer in database_manager.list_officers():
        if not officer.wallet_address:
            continue
        try:
            set_officer_role_on_chain(
                engine, node, officer.wallet_address, officer.is_active, mine=True
            )
        except GovernanceError as exc:
            logger.warning(
                "Unable to sync officer %s to chain: %s", officer.username, exc
            )
