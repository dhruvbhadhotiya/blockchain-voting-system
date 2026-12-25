"""Tests for password hashing and multi-officer account management."""
from __future__ import annotations

import hashlib
import secrets

import pytest

from database import DatabaseManager
from officer_manager import OfficerError, OfficerManager
from utils.passwords import hash_password, verify_password


def test_password_hash_round_trip():
    hashed = hash_password("StrongPass123!")
    assert hashed != "StrongPass123!"
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password(hashed, "StrongPass123!") is True
    assert verify_password(hashed, "WrongPass123!") is False
    assert verify_password("not-a-valid-hash", "StrongPass123!") is False


def test_password_verifier_accepts_legacy_format():
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", b"LegacyPass123", salt, 100_000).hex()
    legacy = f"{salt.hex()}${digest}"
    assert verify_password(legacy, "LegacyPass123") is True
    assert verify_password(legacy, "Wrong") is False


@pytest.fixture()
def manager(tmp_path):
    database = DatabaseManager(tmp_path / "voting.db")
    return OfficerManager(database)


def test_multiple_officers_created_and_authenticated(manager: OfficerManager):
    first = manager.create_officer(
        username="Alice.Officer", full_name="Alice", password="Password123!"
    )
    second = manager.create_officer(
        username="bob_officer", full_name="Bob", password="Password456!"
    )
    assert first.username == "alice.officer"
    assert second.username == "bob_officer"
    assert first.id != second.id
    assert len(manager.list_officers()) == 2

    assert manager.authenticate("ALICE.OFFICER", "Password123!") is not None
    assert manager.authenticate("alice.officer", "Password123!") is not None
    assert manager.authenticate("alice.officer", "Password456!") is None
    assert manager.authenticate("unknown", "Password123!") is None


def test_officer_validation_errors(manager: OfficerManager):
    with pytest.raises(OfficerError):
        manager.create_officer(username="ab", full_name="Short", password="Password123!")
    with pytest.raises(OfficerError):
        manager.create_officer(username="bad name", full_name="Bad", password="Password123!")
    with pytest.raises(OfficerError):
        manager.create_officer(username="valid_name", full_name="", password="Password123!")
    with pytest.raises(OfficerError):
        manager.create_officer(username="valid_name", full_name="Valid", password="short")
    manager.create_officer(
        username="valid_name", full_name="Valid", password="Password123!"
    )
    with pytest.raises(OfficerError):
        manager.create_officer(
            username="valid_name", full_name="Duplicate", password="Password123!"
        )


def test_deactivate_reset_and_delete_officer(manager: OfficerManager):
    manager.create_officer(
        username="officer1", full_name="Officer One", password="OldPassword123!"
    )
    assert manager.set_active("officer1", False) is not None
    assert manager.authenticate("officer1", "OldPassword123!") is None
    assert manager.set_active("officer1", True) is not None
    assert manager.authenticate("officer1", "OldPassword123!") is not None

    assert manager.set_password("officer1", "NewPassword123!") is not None
    assert manager.authenticate("officer1", "OldPassword123!") is None
    assert manager.authenticate("officer1", "NewPassword123!") is not None

    assert manager.delete_officer("officer1") is True
    assert manager.delete_officer("officer1") is False
    assert manager.list_officers() == []
