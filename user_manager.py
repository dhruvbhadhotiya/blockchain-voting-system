"""User registration and authentication logic (Phase 3 server-held keys)."""
from __future__ import annotations

import secrets
import time
from datetime import UTC, date, datetime
from typing import Dict, Optional

from blockchain.codec import hash_dict
from blockchain.crypto import generate_private_key, private_key_to_address
from database import DatabaseManager, User
from utils.passwords import hash_password, verify_password


def _validate_aadhaar_number(value: str) -> bool:
    return value.isdigit() and len(value) == 12


def _validate_epic_number(value: str) -> bool:
    return len(value) == 10 and value[:3].isalpha() and value[3:].isdigit()


def _validate_mobile_number(value: str) -> bool:
    return value.isdigit() and len(value) == 10


def _validate_email(value: str) -> bool:
    return "@" in value and "." in value.split("@")[-1]


def _calculate_age(birth_date: date) -> int:
    today = date.today()
    years = today.year - birth_date.year
    if (today.month, today.day) < (birth_date.month, birth_date.day):
        years -= 1
    return years


def _generate_registration_id() -> str:
    return f"VOTER-{int(time.time())}-{secrets.token_hex(3)}"


def _generate_private_key() -> str:
    """Generate a secp256k1 private key used to sign the voter's transactions."""
    return generate_private_key()


def _wallet_address_for(private_key: str) -> str:
    """Derive the on-chain wallet address from a secp256k1 private key."""
    return private_key_to_address(private_key)


def _hash_private_key(private_key: str) -> str:
    return hash_dict({"private_key": private_key})


def _hash_password(password: str) -> str:
    return hash_password(password)


def _verify_password(stored_hash: str, password: str) -> bool:
    return verify_password(stored_hash, password)


class RegistrationError(Exception):
    """Raised when user registration fails due to validation issues."""


class UserManager:
    """Handles voter registration and authentication."""

    MINIMUM_VOTER_AGE = 18

    def __init__(self, database: Optional[DatabaseManager] = None) -> None:
        self.database = database or DatabaseManager()

    def register_user(
        self,
        *,
        full_name: str,
        aadhaar_number: str,
        epic_number: str,
        date_of_birth: date,
        address: str,
        mobile_number: str,
        email: str,
        password: str,
    ) -> Dict[str, str]:
        self._validate_inputs(
            full_name=full_name,
            aadhaar_number=aadhaar_number,
            epic_number=epic_number,
            date_of_birth=date_of_birth,
            address=address,
            mobile_number=mobile_number,
            email=email,
            password=password,
        )

        registration_id = _generate_registration_id()
        private_key = _generate_private_key()
        wallet_address = _wallet_address_for(private_key)
        private_key_hash = _hash_private_key(private_key)
        password_hash = _hash_password(password)

        duplicate_fields = [
            ("aadhaar_number", aadhaar_number),
            ("epic_number", epic_number),
            ("email", email),
            ("wallet_address", wallet_address),
        ]
        for field, value in duplicate_fields:
            if self.database.get_user_by_field(field, value):
                raise RegistrationError(f"Duplicate entry detected for {field}")

        timestamp = datetime.now(UTC)
        user = User(
            id=None,
            registration_id=registration_id,
            full_name=full_name,
            aadhaar_number=aadhaar_number,
            epic_number=epic_number,
            date_of_birth=date_of_birth,
            address=address,
            mobile_number=mobile_number,
            email=email,
            password_hash=password_hash,
            wallet_address=wallet_address,
            private_key_hash=private_key_hash,
            created_at=timestamp,
            updated_at=timestamp,
            private_key=private_key,
        )

        self.database.add_user(user)
        return {
            "registration_id": registration_id,
            "wallet_address": wallet_address,
            "private_key": private_key,
        }

    def _validate_inputs(self, **data: object) -> None:
        dob: date = data["date_of_birth"]  # type: ignore[index]
        if _calculate_age(dob) < self.MINIMUM_VOTER_AGE:
            raise RegistrationError("User must be at least 18 years old")

        if not _validate_aadhaar_number(data["aadhaar_number"]):  # type: ignore[index]
            raise RegistrationError("Invalid Aadhaar number")

        if not _validate_epic_number(data["epic_number"]):  # type: ignore[index]
            raise RegistrationError("Invalid EPIC number")

        if not _validate_mobile_number(data["mobile_number"]):  # type: ignore[index]
            raise RegistrationError("Invalid mobile number")

        if not _validate_email(data["email"]):  # type: ignore[index]
            raise RegistrationError("Invalid email address")

        password = data["password"]  # type: ignore[index]
        if not isinstance(password, str) or len(password) < 8:
            raise RegistrationError("Password must be at least 8 characters long")

    def ensure_signing_key(self, user: User) -> User:
        """Backfill a secp256k1 key for users created before Phase 3."""
        if user.private_key:
            expected = _wallet_address_for(user.private_key)
            if expected == user.wallet_address:
                return user
            # The stored key is malformed; derive a fresh consistent pair.
        private_key = _generate_private_key()
        wallet_address = _wallet_address_for(private_key)
        updated = self.database.update_user_keys(
            user.registration_id,
            wallet_address=wallet_address,
            private_key=private_key,
            private_key_hash=_hash_private_key(private_key),
        )
        return updated or user

    def authenticate(self, registration_id: str, password: str) -> bool:
        user = self.database.get_user_by_registration_id(registration_id)
        if not user:
            return False
        return _verify_password(user.password_hash, password)

    def verify_private_key(self, registration_id: str, private_key: str) -> bool:
        user = self.database.get_user_by_registration_id(registration_id)
        if not user:
            return False
        return _hash_private_key(private_key) == user.private_key_hash
