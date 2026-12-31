"""Database models using dataclasses for the voting system."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Optional


@dataclass(slots=True)
class User:
    """Represents a registered voter."""

    id: Optional[int]
    registration_id: str
    full_name: str
    aadhaar_number: str
    epic_number: str
    date_of_birth: date
    address: str
    mobile_number: str
    email: str
    password_hash: str
    wallet_address: str
    private_key_hash: str
    created_at: datetime
    updated_at: datetime
    private_key: str = ""


@dataclass(slots=True)
class Candidate:
    """Represents a candidate managed by an electoral officer."""

    id: Optional[int]
    candidate_id: str
    full_name: str
    manifesto: str
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class Officer:
    """Represents an election officer account managed by the admin."""

    id: Optional[int]
    username: str
    full_name: str
    password_hash: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    wallet_address: str = ""
    private_key: str = ""


@dataclass(slots=True)
class ElectionState:
    """Stores the global election state."""

    status: str
    updated_at: datetime


@dataclass(slots=True)
class AuditLog:
    """Represents an officer action audit record."""

    id: Optional[int]
    actor: str
    action: str
    details: str
    created_at: datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


__all__ = ["User", "Officer", "Candidate", "ElectionState", "AuditLog", "utcnow"]
