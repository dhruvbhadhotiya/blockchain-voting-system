"""Pure-Python secp256k1 ECDSA with RFC 6979 deterministic signatures.

This module intentionally uses only the Python standard library so the
blockchain core has no third-party cryptographic dependencies. It provides:

- key generation
- compressed public keys (33 bytes)
- wallet addresses derived as ``sha256(compressed_public_key)``
- deterministic ECDSA signing (RFC 6979, SHA-256, low-S normalised)
- ECDSA signature verification

All byte values are represented as lowercase hex strings at the module
boundary. Private keys are 64 hex characters, compressed public keys are 66
hex characters and signatures are 128 hex characters (``r || s``).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Tuple

# secp256k1 domain parameters
P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
A = 0
B = 7
GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8
G = (GX, GY)

Point = Tuple[int, int] | None


class CryptoError(ValueError):
    """Raised for malformed keys, signatures or messages."""


# ---------------------------------------------------------------------------
# Elliptic curve arithmetic
# ---------------------------------------------------------------------------

def _is_on_curve(point: Tuple[int, int]) -> bool:
    x, y = point
    if not (0 <= x < P and 0 <= y < P):
        return False
    return (y * y - (x * x * x + A * x + B)) % P == 0


def _point_add(p: Point, q: Point) -> Point:
    if p is None:
        return q
    if q is None:
        return p
    x1, y1 = p
    x2, y2 = q
    if x1 == x2:
        if (y1 + y2) % P == 0:
            return None
        lam = (3 * x1 * x1 + A) * pow(2 * y1 % P, -1, P) % P
    else:
        lam = (y2 - y1) * pow((x2 - x1) % P, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    y3 = (lam * (x1 - x3) - y1) % P
    return (x3, y3)


def _scalar_mult(k: int, point: Point) -> Point:
    if k % N == 0 or point is None:
        return None
    k %= N
    result: Point = None
    addend: Point = point
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return result


# ---------------------------------------------------------------------------
# Key handling
# ---------------------------------------------------------------------------

def _hex_to_int(value: str, *, name: str) -> int:
    if not isinstance(value, str):
        raise CryptoError(f"{name} must be a hex string")
    try:
        return int(value, 16)
    except ValueError as exc:
        raise CryptoError(f"{name} is not valid hex") from exc


def generate_private_key() -> str:
    """Generate a cryptographically secure private key as 64 hex chars."""
    return f"{secrets.randbelow(N - 1) + 1:064x}"


def parse_private_key(private_key: str) -> int:
    """Validate and parse a private key into its integer scalar."""
    if not isinstance(private_key, str) or len(private_key) != 64:
        raise CryptoError("private key must be 64 hex characters")
    value = _hex_to_int(private_key, name="private key")
    if not 1 <= value < N:
        raise CryptoError("private key is out of range")
    return value


def encode_public_key(point: Tuple[int, int]) -> str:
    """Encode a curve point as a 33-byte compressed public key (hex)."""
    x, y = point
    prefix = "02" if y % 2 == 0 else "03"
    return prefix + f"{x:064x}"


def decode_public_key(public_key: str) -> Tuple[int, int]:
    """Decode a compressed (or uncompressed) public key to a curve point."""
    if not isinstance(public_key, str):
        raise CryptoError("public key must be a hex string")
    if len(public_key) == 66 and public_key[:2] in {"02", "03"}:
        x = _hex_to_int(public_key[2:], name="public key")
        if not 0 <= x < P:
            raise CryptoError("public key x coordinate out of range")
        rhs = (pow(x, 3, P) + A * x + B) % P
        # P % 4 == 3, so sqrt(rhs) = rhs ** ((P + 1) // 4) mod P.
        y = pow(rhs, (P + 1) // 4, P)
        if y * y % P != rhs:
            raise CryptoError("public key is not on the curve")
        if y % 2 != int(public_key[:2], 16) % 2:
            y = P - y
        point = (x, y)
        if not _is_on_curve(point):
            raise CryptoError("public key is not on the curve")
        return point
    if len(public_key) == 130 and public_key[:2] == "04":
        x = _hex_to_int(public_key[2:66], name="public key")
        y = _hex_to_int(public_key[66:], name="public key")
        point = (x, y)
        if not _is_on_curve(point):
            raise CryptoError("public key is not on the curve")
        return point
    raise CryptoError("invalid public key encoding")


def private_key_to_public_key(private_key: str) -> str:
    """Derive the compressed public key (66 hex chars) for a private key."""
    scalar = parse_private_key(private_key)
    point = _scalar_mult(scalar, G)
    if point is None:
        raise CryptoError("invalid private key")
    return encode_public_key(point)


def public_key_to_address(public_key: str) -> str:
    """Derive the wallet address: sha256 of the raw public key bytes."""
    decode_public_key(public_key)  # validate first
    return hashlib.sha256(bytes.fromhex(public_key)).hexdigest()


def private_key_to_address(private_key: str) -> str:
    """Derive the wallet address directly from a private key."""
    return public_key_to_address(private_key_to_public_key(private_key))


# ---------------------------------------------------------------------------
# Signing / verification
# ---------------------------------------------------------------------------

def _message_digest(message: bytes | str) -> bytes:
    if isinstance(message, str):
        message = message.encode("utf-8")
    elif not isinstance(message, (bytes, bytearray)):
        raise CryptoError("message must be bytes or str")
    return hashlib.sha256(bytes(message)).digest()


def _rfc6979_nonce(digest: bytes, private_scalar: int) -> int:
    """Deterministic nonce generation per RFC 6979 (HMAC-SHA256)."""
    x = private_scalar.to_bytes(32, "big")
    z = int.from_bytes(digest, "big")
    h1 = (z % N).to_bytes(32, "big")

    v = b"\x01" * 32
    k = b"\x00" * 32
    k = hmac.new(k, v + b"\x00" + x + h1, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + x + h1, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()

    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        candidate = int.from_bytes(v, "big")
        if 1 <= candidate < N:
            return candidate
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def _sign_digest(digest: bytes, private_scalar: int) -> Tuple[int, int]:
    z = int.from_bytes(digest, "big")
    nonce = _rfc6979_nonce(digest, private_scalar)
    while True:
        point = _scalar_mult(nonce, G)
        if point is not None:
            r = point[0] % N
            if r != 0:
                s = (pow(nonce, -1, N) * (z + r * private_scalar)) % N
                if s != 0:
                    # Low-S normalisation prevents signature malleability.
                    if s > N // 2:
                        s = N - s
                    return r, s
        nonce = (nonce + 1) % N
        if nonce == 0:
            raise CryptoError("failed to generate signature")


def sign(message: bytes | str, private_key: str) -> str:
    """Sign ``message`` (SHA-256 hashed internally) deterministically.

    Returns a low-S ECDSA signature as 128 lowercase hex characters.
    """
    scalar = parse_private_key(private_key)
    digest = _message_digest(message)
    r, s = _sign_digest(digest, scalar)
    return f"{r:064x}{s:064x}"


def verify(message: bytes | str, signature: str, public_key: str) -> bool:
    """Verify a signature produced by :func:`sign`.

    Returns ``False`` for any malformed input or non-canonical (high-S)
    signature instead of raising, making it safe for transaction validation.
    """
    try:
        if not isinstance(signature, str) or len(signature) != 128:
            return False
        r = _hex_to_int(signature[:64], name="signature r")
        s = _hex_to_int(signature[64:], name="signature s")
        if not (1 <= r < N and 1 <= s <= N // 2):
            return False
        public_point = decode_public_key(public_key)
        digest = _message_digest(message)
        z = int.from_bytes(digest, "big")
        w = pow(s, -1, N)
        u1 = (z * w) % N
        u2 = (r * w) % N
        point = _point_add(_scalar_mult(u1, G), _scalar_mult(u2, public_point))
        if point is None:
            return False
        return point[0] % N == r
    except (CryptoError, TypeError, ValueError):
        return False


__all__ = [
    "CryptoError",
    "generate_private_key",
    "parse_private_key",
    "encode_public_key",
    "decode_public_key",
    "private_key_to_public_key",
    "public_key_to_address",
    "private_key_to_address",
    "sign",
    "verify",
    "P",
    "N",
    "G",
]
