"""User registration and authentication logic for Phase 2."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import UTC, date, datetime
from typing import Dict, Optional

from blockchain.blockchain import hash_dict
from database import DatabaseManager, User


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


_WALLET_SALT = "BLOCKCHAIN_VOTING_SYSTEM_SALT"


def _generate_wallet_address(payload: Dict[str, str]) -> str:
    seeded_payload = {**payload, "salt": _WALLET_SALT}
    return hash_dict(seeded_payload)


def _generate_private_key() -> str:
    return secrets.token_hex(32)


def _hash_private_key(private_key: str) -> str:
    return hash_dict({"private_key": private_key})


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 100_000
    )
    return f"{salt}${derived.hex()}"


def _verify_password(stored_hash: str, password: str) -> bool:
    try:
        salt, hex_digest = stored_hash.split("$", 1)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 100_000
    ).hex()
    return hmac.compare_digest(candidate, hex_digest)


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
        wallet_payload = {
            "aadhaar": aadhaar_number,
            "epic": epic_number,
            "dob": date_of_birth.isoformat(),
        }
        wallet_address = _generate_wallet_address(wallet_payload)
        private_key = _generate_private_key()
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
