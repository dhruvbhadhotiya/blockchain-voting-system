"""Tests for the pure-Python secp256k1 ECDSA implementation."""
from __future__ import annotations

import hashlib

import pytest

from blockchain.crypto import (
    CryptoError,
    G,
    N,
    decode_public_key,
    encode_public_key,
    generate_private_key,
    parse_private_key,
    private_key_to_address,
    private_key_to_public_key,
    public_key_to_address,
    sign,
    verify,
)

PRIVATE_KEY_ONE = f"{1:064x}"

# Well-known secp256k1 RFC 6979 (SHA-256) test vector.
RFC6979_VECTORS = [
    (
        PRIVATE_KEY_ONE,
        "Satoshi Nakamoto",
        "934b1ea10a4b3c1757e2b0c017d0b6143ce3c9a7e6a4a49860d7a6ab210ee3d8"
        "2442ce9d2b916064108014783e923ec36b49743e2ffa1c4496f01a512aafd9e5",
    ),
]


def test_generator_compressed_public_key_and_address():
    pub = private_key_to_public_key(PRIVATE_KEY_ONE)
    assert len(pub) == 66
    assert pub.startswith("02")  # G.y is even
    assert pub == (
        "0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798"
    )
    expected_address = hashlib.sha256(bytes.fromhex(pub)).hexdigest()
    assert public_key_to_address(pub) == expected_address
    assert private_key_to_address(PRIVATE_KEY_ONE) == expected_address


def test_decode_compressed_key_round_trip():
    private_key = generate_private_key()
    pub = private_key_to_public_key(private_key)
    point = decode_public_key(pub)
    assert point is not None
    assert encode_public_key(point) == pub
    assert decode_public_key(private_key_to_public_key(PRIVATE_KEY_ONE)) == G


@pytest.mark.parametrize("private_key,message,expected", RFC6979_VECTORS)
def test_rfc6979_known_vector(private_key, message, expected):
    signature = sign(message, private_key)
    assert signature == expected
    public_key = private_key_to_public_key(private_key)
    assert verify(message, signature, public_key) is True


def test_generated_keys_are_valid_and_unique():
    keys = {generate_private_key() for _ in range(5)}
    assert len(keys) == 5
    assert all(len(key) == 64 for key in keys)
    assert all(1 <= parse_private_key(key) < N for key in keys)


def test_sign_is_deterministic_and_verifies():
    private_key = generate_private_key()
    public_key = private_key_to_public_key(private_key)
    message = b"vote:candidate-1"
    first = sign(message, private_key)
    second = sign(message, private_key)
    assert first == second
    assert len(first) == 128
    assert verify(message, first, public_key) is True
    # Signing a string must match signing its UTF-8 bytes.
    assert sign("vote:candidate-1", private_key) == first


def test_signature_is_low_s():
    private_key = generate_private_key()
    signature = sign("low-s check", private_key)
    s = int(signature[64:], 16)
    assert 1 <= s <= N // 2


def test_verify_rejects_tampered_message_signature_and_key():
    private_key = generate_private_key()
    other_key = generate_private_key()
    public_key = private_key_to_public_key(private_key)
    signature = sign("original message", private_key)

    assert verify("tampered message", signature, public_key) is False
    assert verify("original message", signature, private_key_to_public_key(other_key)) is False

    # Flip a bit in r.
    bad_r = f"{int(signature[:64], 16) ^ 1:064x}" + signature[64:]
    assert verify("original message", bad_r, public_key) is False

    # Flip a bit in s.
    bad_s = signature[:64] + f"{int(signature[64:], 16) ^ 1:064x}"
    assert verify("original message", bad_s, public_key) is False


def test_verify_rejects_malleated_high_s_signature():
    private_key = generate_private_key()
    public_key = private_key_to_public_key(private_key)
    signature = sign("malleability", private_key)
    r = int(signature[:64], 16)
    s = int(signature[64:], 16)
    high_s_signature = f"{r:064x}{N - s:064x}"
    assert verify("malleability", high_s_signature, public_key) is False


@pytest.mark.parametrize(
    "bad_signature",
    ["", "zz", "00" * 64, "ff" * 64, "1" * 127, "1" * 129],
)
def test_verify_returns_false_for_malformed_signatures(bad_signature):
    public_key = private_key_to_public_key(generate_private_key())
    assert verify("message", bad_signature, public_key) is False


def test_invalid_private_keys_rejected():
    with pytest.raises(CryptoError):
        parse_private_key("00" * 32)
    with pytest.raises(CryptoError):
        parse_private_key("ff" * 32)
    with pytest.raises(CryptoError):
        parse_private_key("not-hex")
    with pytest.raises(CryptoError):
        parse_private_key("1")


def test_invalid_public_keys_rejected():
    with pytest.raises(CryptoError):
        decode_public_key("")
    with pytest.raises(CryptoError):
        decode_public_key("05" + "00" * 32)
    # x = 5 has no square-root point on secp256k1? Use an off-curve 04 point.
    with pytest.raises(CryptoError):
        decode_public_key("04" + "01" * 32 + "02" * 32)
    assert verify("message", "00" * 64, "02" + "00" * 32) is False
