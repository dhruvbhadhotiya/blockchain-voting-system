"""Officer account management (multiple officers, managed by the single admin)."""
from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime
from typing import Optional

from blockchain.crypto import generate_private_key, private_key_to_address
from database import DatabaseManager, Officer
from utils.passwords import hash_password, verify_password

_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class OfficerError(ValueError):
    """Raised when officer account validation or management fails."""


class OfficerManager:
    """Handles creation, authentication, and management of officer accounts.

    Every officer owns a secp256k1 signing keypair; the derived wallet address
    is the officer's on-chain governance identity.
    """

    MIN_PASSWORD_LENGTH = 8

    def __init__(self, database: DatabaseManager) -> None:
        self.database = database

    @staticmethod
    def normalize_username(username: str) -> str:
        return username.strip().lower()

    def _validate_username(self, username: str) -> str:
        normalized = self.normalize_username(username)
        if not _USERNAME_PATTERN.fullmatch(normalized):
            raise OfficerError(
                "Username must be 3-32 characters using letters, digits, '_', '-' or '.'"
            )
        return normalized

    def _validate_password(self, password: str) -> None:
        if not isinstance(password, str) or len(password) < self.MIN_PASSWORD_LENGTH:
            raise OfficerError(
                f"Password must be at least {self.MIN_PASSWORD_LENGTH} characters long"
            )

    def create_officer(
        self, *, username: str, full_name: str, password: str
    ) -> Officer:
        clean_username = self._validate_username(username or "")
        clean_name = (full_name or "").strip()
        if not clean_name:
            raise OfficerError("Full name is required")
        self._validate_password(password)
        if self.database.get_officer_by_username(clean_username):
            raise OfficerError("Officer username already exists")

        now = datetime.now(UTC)
        private_key = generate_private_key()
        officer = Officer(
            id=None,
            username=clean_username,
            full_name=clean_name,
            password_hash=hash_password(password),
            is_active=True,
            created_at=now,
            updated_at=now,
            wallet_address=private_key_to_address(private_key),
            private_key=private_key,
        )
        try:
            return self.database.add_officer(officer)
        except sqlite3.IntegrityError as exc:
            raise OfficerError("Officer username already exists") from exc

    def ensure_signing_key(self, officer: Officer) -> Officer:
        """Backfill/repair a secp256k1 keypair for an officer account."""
        if officer.private_key:
            try:
                expected = private_key_to_address(officer.private_key)
            except Exception:
                expected = ""
            if expected and expected == officer.wallet_address:
                return officer
        private_key = generate_private_key()
        wallet_address = private_key_to_address(private_key)
        updated = self.database.update_officer(
            officer.username,
            wallet_address=wallet_address,
            private_key=private_key,
        )
        return updated or officer

    def ensure_all_signing_keys(self) -> list[Officer]:
        officers = []
        for officer in self.list_officers():
            officers.append(self.ensure_signing_key(officer))
        return officers

    def authenticate(self, username: str, password: str) -> Optional[Officer]:
        if not username or not password:
            return None
        officer = self.database.get_officer_by_username(
            self.normalize_username(username)
        )
        if officer is None or not officer.is_active:
            return None
        if not verify_password(officer.password_hash, password):
            return None
        return officer

    def set_password(self, username: str, password: str) -> Optional[Officer]:
        self._validate_password(password)
        normalized = self.normalize_username(username)
        if self.database.get_officer_by_username(normalized) is None:
            return None
        return self.database.update_officer(
            normalized, password_hash=hash_password(password)
        )

    def set_active(self, username: str, is_active: bool) -> Optional[Officer]:
        normalized = self.normalize_username(username)
        if self.database.get_officer_by_username(normalized) is None:
            return None
        return self.database.update_officer(normalized, is_active=is_active)

    def update_full_name(self, username: str, full_name: str) -> Optional[Officer]:
        clean_name = (full_name or "").strip()
        if not clean_name:
            raise OfficerError("Full name is required")
        normalized = self.normalize_username(username)
        if self.database.get_officer_by_username(normalized) is None:
            return None
        return self.database.update_officer(normalized, full_name=clean_name)

    def delete_officer(self, username: str) -> bool:
        return self.database.delete_officer(self.normalize_username(username))

    def list_officers(self) -> list[Officer]:
        return self.database.list_officers()


__all__ = ["OfficerManager", "OfficerError"]
