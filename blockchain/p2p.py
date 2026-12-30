"""Peer-to-peer plumbing: node identity, HMAC auth, HTTP client and peers.

Only the Python standard library is used. Nodes authenticate internal
``/node/*`` requests with an HMAC-SHA256 signature over the method, request
target, timestamp and body hash using a shared network token. Every request
also identifies the sending node (``X-Node-Id``), which lets receivers reject
unsolicited blocks from nodes they have not registered as peers.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .codec import canonical_json_bytes, sha256_hex
from .crypto import (
    CryptoError,
    generate_private_key,
    private_key_to_address,
    private_key_to_public_key,
)
from .transaction import is_hex64

NODE_KEY_FILENAME = "node_key.json"
DEFAULT_AUTH_MAX_SKEW_SECONDS = 300

HEADER_NODE_ID = "X-Node-Id"
HEADER_TIMESTAMP = "X-Node-Timestamp"
HEADER_SIGNATURE = "X-Node-Signature"


class PeerError(RuntimeError):
    """Base class for P2P transport/peer errors."""


class PeerUnavailableError(PeerError):
    """Raised when a peer cannot be reached."""


class PeerProtocolError(PeerError):
    """Raised when a peer returns an error or malformed response."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.payload = payload


class NodeAuthError(ValueError):
    """Raised when an authenticated node request fails verification."""


class NodeIdentityError(ValueError):
    """Raised when a persisted node identity file is invalid."""


# ---------------------------------------------------------------------------
# Node identity
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NodeIdentity:
    private_key: str
    public_key: str
    address: str

    @classmethod
    def from_private_key(cls, private_key: str) -> "NodeIdentity":
        try:
            public_key = private_key_to_public_key(private_key)
            address = private_key_to_address(private_key)
        except (CryptoError, TypeError, ValueError) as exc:
            raise NodeIdentityError(f"invalid node private key: {exc}") from exc
        return cls(private_key=private_key, public_key=public_key, address=address)

    def to_dict(self) -> dict[str, Any]:
        return {
            "private_key": self.private_key,
            "public_key": self.public_key,
            "address": self.address,
            "created_at": time.time(),
        }


def load_or_create_node_key(path: Path | str) -> NodeIdentity:
    """Load a node's validator keypair, generating and persisting one if absent.

    The key file is written atomically with ``0600`` permissions where the
    platform supports them. The node ID is the derived wallet address.
    """
    key_path = Path(path)
    if key_path.is_file():
        try:
            data = json.loads(key_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise NodeIdentityError(f"cannot read node key {key_path}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("private_key"), str):
            raise NodeIdentityError("node key file must contain a private_key string")
        identity = NodeIdentity.from_private_key(data["private_key"])
        if data.get("address") not in (None, identity.address):
            raise NodeIdentityError("node key file address does not match private key")
        if data.get("public_key") not in (None, identity.public_key):
            raise NodeIdentityError("node key file public_key does not match private key")
        return identity

    identity = NodeIdentity.from_private_key(generate_private_key())
    key_path.parent.mkdir(parents=True, exist_ok=True)
    payload = identity.to_dict()
    temp_path = key_path.with_name(f".{key_path.name}.{os.getpid()}.tmp")
    data = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
    try:
        with open(temp_path, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        os.replace(temp_path, key_path)
    except BaseException:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise
    return identity


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------


def normalize_peer_url(url: str) -> str:
    """Validate and normalize a peer base URL (no trailing slash)."""
    if not isinstance(url, str):
        raise ValueError("peer URL must be a string")
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("peer URL must not be empty")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("peer URL must be http(s)://host[:port]")
    if parsed.query or parsed.fragment:
        raise ValueError("peer URL must not contain a query or fragment")
    if not parsed.hostname:
        raise ValueError("peer URL must include a host")
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunparse(
        (parsed.scheme, parsed.netloc, path, "", "", "")
    )


def parse_peers(raw: str | Iterable[str] | None) -> list[str]:
    """Parse a comma-separated string or iterable of peer URLs."""
    if raw is None:
        return []
    if isinstance(raw, str):
        candidates = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        candidates = [str(part).strip() for part in raw if str(part).strip()]
    peers: list[str] = []
    for candidate in candidates:
        normalized = normalize_peer_url(candidate)
        if normalized not in peers:
            peers.append(normalized)
    return peers


# ---------------------------------------------------------------------------
# HMAC request authentication
# ---------------------------------------------------------------------------


def _header_value(headers: Mapping[str, Any] | Any, name: str) -> str | None:
    if hasattr(headers, "get"):
        value = headers.get(name)
        if value is not None:
            return value
    target = name.lower()
    try:
        items = headers.items()
    except AttributeError:
        return None
    for key, value in items:
        if str(key).lower() == target:
            return value
    return None


def _signing_message(method: str, path: str, timestamp: int, body: bytes) -> bytes:
    message = (
        f"{method.upper()}\n{path}\n{timestamp}\n{sha256_hex(body)}"
    ).encode("utf-8")
    return message


def sign_node_request(
    token: str,
    node_id: str,
    method: str,
    path: str,
    body: bytes = b"",
    *,
    timestamp: int | None = None,
) -> dict[str, str]:
    """Build authentication headers for an internal node request."""
    ts = int(time.time() if timestamp is None else timestamp)
    signature = hmac.new(
        token.encode("utf-8"),
        _signing_message(method, path, ts, body),
        hashlib.sha256,
    ).hexdigest()
    return {
        HEADER_NODE_ID: node_id,
        HEADER_TIMESTAMP: str(ts),
        HEADER_SIGNATURE: signature,
    }


def verify_node_request(
    token: str,
    method: str,
    path: str,
    body: bytes,
    headers: Mapping[str, Any] | Any,
    *,
    now: float | None = None,
    max_skew: int = DEFAULT_AUTH_MAX_SKEW_SECONDS,
) -> str:
    """Verify an authenticated node request and return the sender node ID."""
    node_id = _header_value(headers, HEADER_NODE_ID)
    raw_timestamp = _header_value(headers, HEADER_TIMESTAMP)
    signature = _header_value(headers, HEADER_SIGNATURE)
    if not isinstance(node_id, str) or not is_hex64(node_id):
        raise NodeAuthError("missing or invalid node ID header")
    if not isinstance(raw_timestamp, str):
        raise NodeAuthError("missing node timestamp header")
    try:
        timestamp = int(raw_timestamp)
    except (TypeError, ValueError) as exc:
        raise NodeAuthError("invalid node timestamp header") from exc
    if not isinstance(signature, str) or len(signature) != 64:
        raise NodeAuthError("missing or invalid node signature header")
    current = time.time() if now is None else now
    if abs(current - timestamp) > max_skew:
        raise NodeAuthError("node request timestamp is outside the allowed skew")
    expected = hmac.new(
        token.encode("utf-8"),
        _signing_message(method, path, timestamp, body),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise NodeAuthError("invalid node request signature")
    return node_id


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------


def _parse_json_body(raw: bytes, *, status: int) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PeerProtocolError(
            f"peer returned invalid JSON (HTTP {status})", status=status
        ) from exc
    if not isinstance(data, dict):
        raise PeerProtocolError("peer response must be a JSON object", status=status)
    return data


class HttpPeerClient:
    """Small stdlib HTTP client for the internal node API."""

    def __init__(
        self,
        base_url: str,
        *,
        node_id: str,
        token: str,
        timeout: float = 3.0,
    ) -> None:
        self.base_url = normalize_peer_url(base_url)
        self.node_id = node_id
        self.token = token
        self.timeout = float(timeout)

    def request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if not path.startswith("/"):
            raise ValueError("node API path must start with '/'")
        body = b"" if payload is None else canonical_json_bytes(payload)
        headers = sign_node_request(self.token, self.node_id, method, path, body)
        headers["Accept"] = "application/json"
        if body:
            headers["Content-Type"] = "application/json"
        url = self.base_url + path
        request = urllib.request.Request(
            url,
            data=body if method.upper() not in {"GET", "HEAD"} else None,
            headers=headers,
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = response.status
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                error_payload = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                error_payload = None
            message = "peer returned an error"
            if isinstance(error_payload, dict) and error_payload.get("error"):
                message = str(error_payload["error"])
            raise PeerProtocolError(
                f"{message} (HTTP {exc.code})", status=exc.code, payload=error_payload
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise PeerUnavailableError(f"cannot reach peer {self.base_url}: {exc}") from exc
        return _parse_json_body(raw, status=status)

    # -- endpoint helpers ---------------------------------------------------

    def status(self) -> dict[str, Any]:
        return self.request("GET", "/node/status")

    def get_chain(self, from_height: int = 0) -> dict[str, Any]:
        return self.request("GET", f"/node/chain?from={int(from_height)}")

    def submit_block(self, block: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", "/node/blocks", {"block": block})

    def submit_blocks(self, blocks: list[dict[str, Any]]) -> dict[str, Any]:
        return self.request("POST", "/node/blocks", {"blocks": blocks})

    def get_transactions(self) -> dict[str, Any]:
        return self.request("GET", "/node/transactions")

    def submit_transaction(self, transaction: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", "/node/transactions", {"transaction": transaction})

    def get_peers(self) -> dict[str, Any]:
        return self.request("GET", "/node/peers")

    def register_peer(self, node_id: str, url: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"node_id": node_id}
        if url:
            payload["url"] = url
        return self.request("POST", "/node/peers/register", payload)


# ---------------------------------------------------------------------------
# Peer manager
# ---------------------------------------------------------------------------


@dataclass
class PeerRecord:
    url: str
    node_id: str | None = None
    consecutive_failures: int = 0
    last_error: str | None = None
    last_success_at: float | None = None
    last_failure_at: float | None = None
    next_attempt_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PeerManager:
    """Tracks configured/registered peers, their identity and health."""

    def __init__(
        self,
        *,
        node_id: str,
        token: str,
        node_url: str | None = None,
        configured_peers: Iterable[str] = (),
        timeout: float = 3.0,
        clock: Callable[[], float] = time.time,
        backoff_base: float = 0.5,
        max_backoff: float = 30.0,
    ) -> None:
        if not is_hex64(node_id):
            raise ValueError("node_id must be a 64-hex address")
        self.node_id = node_id
        self.token = token
        self.timeout = float(timeout)
        self._clock = clock
        self.backoff_base = float(backoff_base)
        self.max_backoff = float(max_backoff)
        if self.backoff_base <= 0 or self.max_backoff < self.backoff_base:
            raise ValueError("invalid peer backoff bounds")
        self.node_url = normalize_peer_url(node_url) if node_url else None
        self._lock = threading.RLock()
        self._records: dict[str, PeerRecord] = {}
        self._known_node_ids: set[str] = set()
        self._node_to_url: dict[str, str] = {}
        for peer_url in configured_peers:
            self.add_peer(peer_url)

    # -- peer registry ------------------------------------------------------

    def add_peer(self, url: str) -> str | None:
        """Add a peer URL, ignoring our own advertised URL."""
        normalized = normalize_peer_url(url)
        if normalized == self.node_url:
            return None
        with self._lock:
            if normalized not in self._records:
                self._records[normalized] = PeerRecord(url=normalized)
        return normalized

    def register_known_peer(self, node_id: str, url: str | None = None) -> None:
        """Remember a peer's node ID and optionally map it to a URL."""
        if not is_hex64(node_id):
            raise ValueError("peer node_id must be a 64-hex address")
        if node_id == self.node_id:
            return
        normalized: str | None = None
        if url:
            normalized = normalize_peer_url(url)
            if normalized == self.node_url:
                return
        with self._lock:
            self._known_node_ids.add(node_id)
            if normalized:
                record = self._records.get(normalized)
                if record is None:
                    record = PeerRecord(url=normalized)
                    self._records[normalized] = record
                record.node_id = node_id
                self._node_to_url[node_id] = normalized

    def is_known_peer(self, node_id: str) -> bool:
        with self._lock:
            return node_id in self._known_node_ids

    def known_node_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._known_node_ids)

    def url_for_node(self, node_id: str) -> str | None:
        with self._lock:
            return self._node_to_url.get(node_id)

    def urls(self) -> list[str]:
        with self._lock:
            return list(self._records)

    def all_urls(self) -> list[str]:
        return self.urls()

    def eligible_urls(self, now: float | None = None) -> list[str]:
        current = self._clock() if now is None else now
        with self._lock:
            return [
                url
                for url, record in self._records.items()
                if record.next_attempt_at <= current
            ]

    def records(self) -> list[dict[str, Any]]:
        with self._lock:
            return [record.to_dict() for record in self._records.values()]

    def get(self, url: str) -> PeerRecord | None:
        normalized = normalize_peer_url(url)
        with self._lock:
            return self._records.get(normalized)

    @property
    def peer_count(self) -> int:
        with self._lock:
            return len(self._records)

    def client(self, url: str) -> HttpPeerClient:
        return HttpPeerClient(
            url, node_id=self.node_id, token=self.token, timeout=self.timeout
        )

    # -- health tracking ----------------------------------------------------

    def record_success(
        self, url: str, *, node_id: str | None = None, now: float | None = None
    ) -> None:
        normalized = normalize_peer_url(url)
        current = self._clock() if now is None else now
        with self._lock:
            record = self._records.get(normalized)
            if record is None:
                record = PeerRecord(url=normalized)
                self._records[normalized] = record
            record.consecutive_failures = 0
            record.last_error = None
            record.last_success_at = current
            record.next_attempt_at = 0.0
            if node_id and is_hex64(node_id) and node_id != self.node_id:
                record.node_id = node_id
                self._known_node_ids.add(node_id)
                self._node_to_url[node_id] = normalized

    def record_failure(
        self, url: str, error: BaseException | str, *, now: float | None = None
    ) -> None:
        normalized = normalize_peer_url(url)
        current = self._clock() if now is None else now
        with self._lock:
            record = self._records.get(normalized)
            if record is None:
                record = PeerRecord(url=normalized)
                self._records[normalized] = record
            record.consecutive_failures += 1
            record.last_error = str(error)
            record.last_failure_at = current
            delay = min(
                self.max_backoff,
                self.backoff_base * (2 ** (record.consecutive_failures - 1)),
            )
            record.next_attempt_at = current + delay

    def reset_backoff(self) -> None:
        """Make all peers immediately eligible (used after network changes)."""
        with self._lock:
            for record in self._records.values():
                record.next_attempt_at = 0.0


__all__ = [
    "DEFAULT_AUTH_MAX_SKEW_SECONDS",
    "HEADER_NODE_ID",
    "HEADER_SIGNATURE",
    "HEADER_TIMESTAMP",
    "HttpPeerClient",
    "NODE_KEY_FILENAME",
    "NodeAuthError",
    "NodeIdentity",
    "NodeIdentityError",
    "PeerError",
    "PeerManager",
    "PeerProtocolError",
    "PeerRecord",
    "PeerUnavailableError",
    "load_or_create_node_key",
    "normalize_peer_url",
    "parse_peers",
    "sign_node_request",
    "verify_node_request",
]
