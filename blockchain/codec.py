"""Canonical JSON serialization and hashing helpers for the blockchain core."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """Return deterministic JSON: sorted keys, no whitespace, no NaN/Infinity."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_json_bytes(value: Any) -> bytes:
    return canonical_json(value).encode("utf-8")


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hash_dict(value: Any) -> str:
    """Deterministic SHA-256 hash of a JSON-serializable object."""
    return sha256_hex(canonical_json_bytes(value))


__all__ = ["canonical_json", "canonical_json_bytes", "sha256_hex", "hash_dict"]
