"""Tests for canonical encoding, Merkle proofs, and signed transactions."""
from __future__ import annotations

import dataclasses

import pytest

from blockchain.codec import canonical_json, hash_dict
from blockchain.crypto import (
    generate_private_key,
    private_key_to_address,
    private_key_to_public_key,
)
from blockchain.merkle import (
    EMPTY_MERKLE_ROOT,
    MerkleError,
    build_proof,
    merkle_root,
    verify_proof,
)
from blockchain.transaction import (
    Transaction,
    TransactionError,
    create_genesis_transaction,
    vote_nullifier,
)


def _leaf(label: str) -> str:
    return hash_dict({"leaf": label})


def test_canonical_json_is_deterministic_and_sorted() -> None:
    first = canonical_json({"b": 1, "a": {"z": True, "y": None}})
    second = canonical_json({"a": {"y": None, "z": True}, "b": 1})
    assert first == second == '{"a":{"y":null,"z":true},"b":1}'
    with pytest.raises(ValueError):
        canonical_json({"bad": float("nan")})


@pytest.mark.parametrize("count", [1, 2, 3, 4, 5, 8])
def test_merkle_proofs_verify_for_odd_and_even_counts(count: int) -> None:
    leaves = [_leaf(str(index)) for index in range(count)]
    root = merkle_root(leaves)
    assert len(root) == 64
    for leaf in leaves:
        proof = build_proof(leaves, leaf)
        assert proof["root"] == root
        assert verify_proof(leaf, proof) is True
        assert verify_proof(leaf, proof, root) is True


def test_empty_merkle_root_and_invalid_leaves() -> None:
    assert merkle_root([]) == EMPTY_MERKLE_ROOT
    with pytest.raises(MerkleError):
        merkle_root(["not-a-hash"])
    with pytest.raises(MerkleError):
        build_proof([_leaf("a")], _leaf("missing"))


def test_merkle_proof_rejects_tampering() -> None:
    leaves = [_leaf("a"), _leaf("b"), _leaf("c")]
    root = merkle_root(leaves)
    proof = build_proof(leaves, leaves[1])

    bad_sibling = {
        **proof,
        "siblings": [
            {**proof["siblings"][0], "hash": _leaf("evil")},
            *proof["siblings"][1:],
        ],
    }
    assert verify_proof(leaves[1], bad_sibling) is False
    assert verify_proof(leaves[1], proof, expected_root=_leaf("wrong")) is False
    assert verify_proof(leaves[0], proof) is False
    assert verify_proof(leaves[1], {**proof, "root": "bad"}) is False
    assert verify_proof(leaves[1], {**proof, "siblings": "nope"}) is False
    assert root == proof["root"]


def test_transaction_roundtrip_and_deterministic_id() -> None:
    private_key = generate_private_key()
    tx = Transaction.create(
        "vote",
        private_key=private_key,
        nonce=0,
        payload={"candidate_id": "c1", "election_id": "default"},
        timestamp=1700000000.0,
    )
    assert tx.verify_signature() is True
    assert len(tx.txid) == 64

    # Same unsigned fields -> same deterministic signature/txid (RFC 6979).
    again = Transaction.create(
        "vote",
        private_key=private_key,
        nonce=0,
        payload={"candidate_id": "c1", "election_id": "default"},
        timestamp=1700000000.0,
    )
    assert again.txid == tx.txid
    assert again.signature == tx.signature

    restored = Transaction.from_dict(tx.to_dict())
    assert restored == tx
    assert restored.to_dict()["txid"] == tx.txid
    assert len(tx.sender_address) == 64
    assert tx.sender_address == private_key_to_address(private_key)
    assert tx.from_pubkey == private_key_to_public_key(private_key)


def test_transaction_tampering_is_rejected() -> None:
    private_key = generate_private_key()
    tx = Transaction.create(
        "vote",
        private_key=private_key,
        nonce=1,
        payload={"candidate_id": "c1"},
        timestamp=1700000000.0,
    )

    tampered_payload = dataclasses.replace(tx, payload={"candidate_id": "c2"})
    assert tampered_payload.verify_signature() is False
    assert tampered_payload.txid != tx.txid

    tampered_nonce = dataclasses.replace(tx, nonce=2)
    assert tampered_nonce.verify_signature() is False

    tampered_sig = dataclasses.replace(tx, signature="0" * 128)
    assert tampered_sig.verify_signature() is False

    wrong_type = dataclasses.replace(tx, type="not_a_type")
    assert wrong_type.verify_signature() is False

    duplicate_dict = tx.to_dict()
    duplicate_dict["payload"] = {"candidate_id": "c2"}
    with pytest.raises(TransactionError, match="transaction ID"):
        Transaction.from_dict(duplicate_dict)


@pytest.mark.parametrize("bad_nonce", [-1, True, "0", 1.5])
def test_transaction_verify_rejects_bad_nonce(bad_nonce) -> None:
    tx = Transaction.create(
        "vote",
        private_key=generate_private_key(),
        nonce=0,
        payload={},
        timestamp=1.0,
    )
    bad = dataclasses.replace(tx, nonce=bad_nonce)
    assert bad.verify_signature() is False


def test_transaction_create_validates_arguments() -> None:
    key = generate_private_key()
    with pytest.raises(TransactionError):
        Transaction.create("unknown", private_key=key, nonce=0, payload={})
    with pytest.raises(TransactionError):
        Transaction.create("vote", private_key=key, nonce=-1, payload={})
    with pytest.raises(TransactionError):
        Transaction.create("vote", private_key=key, nonce=0, payload=[])  # type: ignore[arg-type]
    with pytest.raises(TransactionError):
        Transaction.create("vote", private_key=key, nonce=0, payload={}, timestamp=float("inf"))


def test_genesis_transaction_and_nullifier() -> None:
    key = generate_private_key()
    tx = create_genesis_transaction(
        "net-1", key, officers=["a" * 64], election_id="2026", timestamp=0.0
    )
    assert tx.type == "genesis"
    assert tx.nonce == 0
    assert tx.payload == {
        "network_id": "net-1",
        "officers": ["a" * 64],
        "election_id": "2026",
    }
    assert tx.verify_signature() is True

    wallet = "b" * 64
    first = vote_nullifier("election-1", wallet)
    assert first == vote_nullifier("election-1", wallet)
    assert first != vote_nullifier("election-2", wallet)
    assert first != vote_nullifier("election-1", "c" * 64)
