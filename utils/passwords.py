"""Password hashing utilities (stdlib only, PBKDF2-HMAC-SHA256)."""
from __future__ import annotations

import hashlib
import hmac
import secrets

_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    """Hash a password with a random salt and return a self-describing hash."""
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _ITERATIONS
    )
    return f"{_ALGORITHM}${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(stored_hash: str, password: str) -> bool:
    """Verify a password against a stored hash.

    Supports both the current format (``pbkdf2_sha256$iters$salt$hash``) and
    the legacy ``salt$hash`` format (100k iterations) used by old voter rows.
    """
    if not isinstance(stored_hash, str) or not isinstance(password, str):
        return False
    try:
        parts = stored_hash.split("$")
        if len(parts) == 4 and parts[0] == _ALGORITHM:
            iterations = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expected = parts[3]
        elif len(parts) == 2:
            iterations = 100_000
            salt = bytes.fromhex(parts[0])
            expected = parts[1]
        else:
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, iterations
        ).hex()
        return hmac.compare_digest(candidate, expected)
    except (ValueError, TypeError):
        return False


__all__ = ["hash_password", "verify_password"]
