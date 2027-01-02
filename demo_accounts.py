"""Single source of truth for local development/testing demo accounts.

Demo accounts are seeded into SQLite (and, for voters/officers, the on-chain
ledger) only when the app runs in development/testing with demo mode enabled
(``DEMO_ACCOUNTS=true`` by default). They are never enabled in production.
"""
from __future__ import annotations

import hmac
import logging
import sqlite3
from datetime import UTC, date, datetime
from typing import Any

from blockchain.codec import hash_dict
from blockchain.crypto import private_key_to_address
from database import DatabaseManager, User
from officer_manager import OfficerError
from utils.passwords import hash_password, verify_password

logger = logging.getLogger(__name__)

DEMO_ENVIRONMENTS = frozenset({"development", "testing"})

DEMO_ACCOUNTS: dict[str, Any] = {
    "admin": {
        "role": "admin",
        "role_label": "Administrator",
        "label": "Demo Administrator",
        "username": "demo_admin",
        "password": "DemoAdmin123!",
        "full_name": "Demo Administrator",
    },
    "officers": (
        {
            "role": "officer",
            "role_label": "Electoral Officer",
            "label": "Demo Electoral Officer",
            "username": "demo_officer",
            "full_name": "Demo Electoral Officer",
            "password": "DemoOfficer123!",
        },
    ),
    "voters": (
        {
            "role": "voter",
            "role_label": "Voter",
            "label": "Demo Voter 1",
            "registration_id": "VOTER-DEMO-0001",
            "password": "DemoVoter123!",
            # Fixed secp256k1 test key so click-to-fill credentials stay stable.
            "private_key": "1" * 64,
            "full_name": "Demo Voter One",
            "aadhaar_number": "100000000001",
            "epic_number": "DEM0000001",
            "date_of_birth": "1990-01-01",
            "address": "1 Demo Street, Demo City",
            "mobile_number": "9000000001",
            "email": "demo.voter1@example.com",
        },
        {
            "role": "voter",
            "role_label": "Voter",
            "label": "Demo Voter 2",
            "registration_id": "VOTER-DEMO-0002",
            "password": "DemoVoter123!",
            "private_key": "2" * 64,
            "full_name": "Demo Voter Two",
            "aadhaar_number": "200000000002",
            "epic_number": "VOT0000002",
            "date_of_birth": "1992-02-02",
            "address": "2 Demo Street, Demo City",
            "mobile_number": "9000000002",
            "email": "demo.voter2@example.com",
        },
    ),
}

_PUBLIC_FIELDS = (
    "role",
    "role_label",
    "label",
    "username",
    "registration_id",
    "password",
    "private_key",
)


def login_demo_accounts() -> list[dict[str, str]]:
    """Return the frontend-safe demo credential list for the login page."""
    accounts: list[dict[str, str]] = []
    admin = DEMO_ACCOUNTS["admin"]
    accounts.append({key: str(admin[key]) for key in _PUBLIC_FIELDS if key in admin})
    for group in ("officers", "voters"):
        for account in DEMO_ACCOUNTS[group]:
            accounts.append(
                {key: str(account[key]) for key in _PUBLIC_FIELDS if key in account}
            )
    return accounts


def is_demo_admin(username: Any, password: Any) -> bool:
    """Return True when the supplied credentials match the demo admin."""
    if not isinstance(username, str) or not isinstance(password, str):
        return False
    admin = DEMO_ACCOUNTS["admin"]
    return hmac.compare_digest(
        username.encode("utf-8"), str(admin["username"]).encode("utf-8")
    ) and hmac.compare_digest(
        password.encode("utf-8"), str(admin["password"]).encode("utf-8")
    )


def seed_demo_accounts(
    *,
    database: DatabaseManager,
    officer_manager: Any,
    voting_engine: Any,
    node: Any,
) -> dict[str, int]:
    """Ensure demo officers/voters exist in SQLite and on the ledger."""
    created_officers = 0
    for account in DEMO_ACCOUNTS["officers"]:
        if _ensure_officer(officer_manager, account):
            created_officers += 1

    created_voters = 0
    for account in DEMO_ACCOUNTS["voters"]:
        _ensure_voter_record(database, account)
        if _ensure_voter_on_chain(voting_engine, node, account):
            created_voters += 1

    return {"officers": created_officers, "voters": created_voters}


def _ensure_officer(officer_manager: Any, account: dict[str, Any]) -> bool:
    username = officer_manager.normalize_username(account["username"])
    existing = officer_manager.database.get_officer_by_username(username)
    if existing is None:
        try:
            officer = officer_manager.create_officer(
                username=username,
                full_name=account["full_name"],
                password=account["password"],
            )
        except (OfficerError, sqlite3.Error) as exc:
            logger.warning("Unable to seed demo officer %s: %s", username, exc)
            return False
        officer_manager.ensure_signing_key(officer)
        return True

    officer = existing
    if not officer.is_active:
        officer = officer_manager.set_active(username, True) or officer
    if not verify_password(officer.password_hash, account["password"]):
        officer = officer_manager.set_password(username, account["password"]) or officer
    officer_manager.ensure_signing_key(officer)
    return False


def _ensure_voter_record(database: DatabaseManager, account: dict[str, Any]) -> None:
    registration_id = account["registration_id"]
    private_key = account["private_key"]
    wallet_address = private_key_to_address(private_key)
    private_key_hash = hash_dict({"private_key": private_key})

    existing = database.get_user_by_registration_id(registration_id)
    if existing is None:
        timestamp = datetime.now(UTC)
        user = User(
            id=None,
            registration_id=registration_id,
            full_name=account["full_name"],
            aadhaar_number=account["aadhaar_number"],
            epic_number=account["epic_number"],
            date_of_birth=date.fromisoformat(account["date_of_birth"]),
            address=account["address"],
            mobile_number=account["mobile_number"],
            email=account["email"],
            password_hash=hash_password(account["password"]),
            wallet_address=wallet_address,
            private_key_hash=private_key_hash,
            created_at=timestamp,
            updated_at=timestamp,
            private_key=private_key,
        )
        try:
            database.add_user(user)
        except sqlite3.IntegrityError as exc:
            logger.warning("Unable to seed demo voter %s: %s", registration_id, exc)
        return

    if (
        existing.wallet_address != wallet_address
        or existing.private_key != private_key
        or existing.private_key_hash != private_key_hash
    ):
        database.update_user_keys(
            registration_id,
            wallet_address=wallet_address,
            private_key=private_key,
            private_key_hash=private_key_hash,
        )
    if not verify_password(existing.password_hash, account["password"]):
        database.update_user_password(
            registration_id, hash_password(account["password"])
        )


def _ensure_voter_on_chain(
    voting_engine: Any, node: Any, account: dict[str, Any]
) -> bool:
    registration_id = account["registration_id"]
    wallet_address = private_key_to_address(account["private_key"])
    state = node.ledger_state()
    existing_wallet = state.voters.get(registration_id)
    if existing_wallet == wallet_address:
        return False
    if existing_wallet is not None:
        logger.warning(
            "Demo voter %s is registered on-chain with a different wallet",
            registration_id,
        )
        return False
    try:
        voting_engine.register_voter(
            voter_id=registration_id,
            wallet_address=wallet_address,
            signer_private_key=node.private_key,
            mine=True,
        )
    except Exception as exc:  # startup reconciliation should stay best effort
        logger.warning(
            "Unable to register demo voter %s on-chain: %s", registration_id, exc
        )
        return False
    return True


__all__ = [
    "DEMO_ACCOUNTS",
    "DEMO_ENVIRONMENTS",
    "is_demo_admin",
    "login_demo_accounts",
    "seed_demo_accounts",
]
