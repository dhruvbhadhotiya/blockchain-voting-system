"""Tests for the Phase 2 user registration system."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from blockchain.blockchain import hash_dict
from database import DatabaseManager
from user_manager import RegistrationError, UserManager


@pytest.fixture()
def user_manager(tmp_path: Path) -> UserManager:
    db_path = tmp_path / "voting.db"
    manager = UserManager(DatabaseManager(db_path))
    return manager


def _valid_registration_data() -> dict:
    return {
        "full_name": "Alice Voter",
        "aadhaar_number": "123456789012",
        "epic_number": "ABC1234567",
        "date_of_birth": date.today() - timedelta(days=30 * 365),
        "address": "123 Main Street",
        "mobile_number": "9876543210",
        "email": "alice@example.com",
        "password": "SecurePass123",
    }


def test_register_user_success(user_manager: UserManager) -> None:
    data = _valid_registration_data()
    result = user_manager.register_user(**data)

    assert set(result.keys()) == {"registration_id", "wallet_address", "private_key"}
    stored = user_manager.database.get_user_by_registration_id(result["registration_id"])
    assert stored is not None
    assert stored.full_name == data["full_name"]

    expected_wallet_payload = {
        "aadhaar": data["aadhaar_number"],
        "epic": data["epic_number"],
        "dob": data["date_of_birth"].isoformat(),
    }
    expected_wallet = hash_dict({**expected_wallet_payload, "salt": "BLOCKCHAIN_VOTING_SYSTEM_SALT"})
    assert result["wallet_address"] == expected_wallet

    assert user_manager.authenticate(result["registration_id"], data["password"])
    assert user_manager.verify_private_key(result["registration_id"], result["private_key"])


def test_duplicate_aadhaar_rejected(user_manager: UserManager) -> None:
    user_manager.register_user(**_valid_registration_data())
    with pytest.raises(RegistrationError):
        user_manager.register_user(**_valid_registration_data())


def test_underage_user_rejected(user_manager: UserManager) -> None:
    data = _valid_registration_data()
    data["date_of_birth"] = date.today() - timedelta(days=17 * 365)
    with pytest.raises(RegistrationError):
        user_manager.register_user(**data)


def test_invalid_identifiers_raise_error(user_manager: UserManager) -> None:
    data = _valid_registration_data()
    data["aadhaar_number"] = "123"
    with pytest.raises(RegistrationError):
        user_manager.register_user(**data)

    data = _valid_registration_data()
    data["epic_number"] = "12INVALID"
    with pytest.raises(RegistrationError):
        user_manager.register_user(**data)

    data = _valid_registration_data()
    data["mobile_number"] = "12345"
    with pytest.raises(RegistrationError):
        user_manager.register_user(**data)

    data = _valid_registration_data()
    data["email"] = "invalid-email"
    with pytest.raises(RegistrationError):
        user_manager.register_user(**data)


def test_password_length_enforced(user_manager: UserManager) -> None:
    data = _valid_registration_data()
    data["password"] = "short"
    with pytest.raises(RegistrationError):
        user_manager.register_user(**data)


def test_authentication_failure_for_wrong_credentials(user_manager: UserManager) -> None:
    result = user_manager.register_user(**_valid_registration_data())
    assert not user_manager.authenticate(result["registration_id"], "WrongPass123")
    assert not user_manager.verify_private_key(result["registration_id"], "deadbeef")
