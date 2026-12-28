"""Merkle tree utilities with SPV-style inclusion proofs."""
from __future__ import annotations

import hashlib
from typing import Any, Sequence

EMPTY_MERKLE_ROOT = hashlib.sha256(b"").hexdigest()


class MerkleError(ValueError):
    """Raised for invalid Merkle tree input or proofs."""


def hash_pair(left: str, right: str) -> str:
    """Hash two 64-hex child hashes into a parent hash."""
    if len(left) != 64 or len(right) != 64:
        raise MerkleError("Merkle node hashes must be 64 hex characters")
    try:
        combined = bytes.fromhex(left) + bytes.fromhex(right)
    except ValueError as exc:
        raise MerkleError("Merkle node hashes must be valid hex") from exc
    return hashlib.sha256(combined).hexdigest()


def _validate_leaves(leaves: Sequence[str]) -> list[str]:
    result: list[str] = []
    for leaf in leaves:
        if not isinstance(leaf, str) or len(leaf) != 64:
            raise MerkleError("Merkle leaves must be 64 hex characters")
        try:
            bytes.fromhex(leaf)
        except ValueError as exc:
            raise MerkleError("Merkle leaves must be valid hex") from exc
        result.append(leaf.lower())
    return result


def merkle_root(leaves: Sequence[str]) -> str:
    """Compute the Merkle root of a list of hex leaves (e.g. transaction IDs)."""
    layer = _validate_leaves(leaves)
    if not layer:
        return EMPTY_MERKLE_ROOT
    while len(layer) > 1:
        if len(layer) % 2 == 1:
            layer = layer + [layer[-1]]
        layer = [
            hash_pair(layer[index], layer[index + 1])
            for index in range(0, len(layer), 2)
        ]
    return layer[0]


def build_proof(leaves: Sequence[str], target_txid: str) -> dict[str, Any]:
    """Build an inclusion proof for ``target_txid`` in the given leaf list."""
    layer = _validate_leaves(leaves)
    if target_txid not in layer:
        raise MerkleError("Target transaction not found in leaves")
    index = layer.index(target_txid)
    total = len(layer)
    siblings: list[dict[str, str]] = []

    while len(layer) > 1:
        if len(layer) % 2 == 1:
            layer = layer + [layer[-1]]
        if index % 2 == 0:
            sibling_index = index + 1
            position = "right"
        else:
            sibling_index = index - 1
            position = "left"
        siblings.append({"position": position, "hash": layer[sibling_index]})
        layer = [
            hash_pair(layer[i], layer[i + 1]) for i in range(0, len(layer), 2)
        ]
        index //= 2

    return {
        "txid": target_txid,
        "index": leaves.index(target_txid),
        "total": total,
        "root": layer[0],
        "siblings": siblings,
    }


def verify_proof(
    txid: str,
    proof: dict[str, Any],
    expected_root: str | None = None,
) -> bool:
    """Verify an inclusion proof produced by :func:`build_proof`."""
    try:
        if not isinstance(proof, dict):
            return False
        if proof.get("txid") != txid:
            return False
        root = proof.get("root")
        if not isinstance(root, str) or len(root) != 64:
            return False
        if expected_root is not None and root != expected_root:
            return False
        siblings = proof.get("siblings")
        if not isinstance(siblings, list):
            return False
        current = txid.lower()
        for step in siblings:
            if not isinstance(step, dict):
                return False
            sibling = step.get("hash")
            position = step.get("position")
            if not isinstance(sibling, str) or len(sibling) != 64:
                return False
            if position == "left":
                current = hash_pair(sibling, current)
            elif position == "right":
                current = hash_pair(current, sibling)
            else:
                return False
        return current == root
    except (MerkleError, ValueError, TypeError):
        return False


__all__ = [
    "EMPTY_MERKLE_ROOT",
    "MerkleError",
    "hash_pair",
    "merkle_root",
    "build_proof",
    "verify_proof",
]
