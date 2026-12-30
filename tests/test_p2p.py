"""Tests for node identity persistence, HMAC auth and the peer manager."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.p2p import (
    HEADER_NODE_ID,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    NodeAuthError,
    NodeIdentityError,
    PeerManager,
    load_or_create_node_key,
    normalize_peer_url,
    parse_peers,
    sign_node_request,
    verify_node_request,
)


def test_node_identity_persists_and_rejects_tampering(tmp_path: Path) -> None:
    key_path = tmp_path / "node_key.json"
    first = load_or_create_node_key(key_path)
    assert key_path.is_file()
    assert len(first.private_key) == 64
    assert len(first.public_key) == 66
    assert len(first.address) == 64
    assert first.address == private_key_to_address(first.private_key)
    data = json.loads(key_path.read_text(encoding="utf-8"))
    assert data["address"] == first.address
    assert data["public_key"] == first.public_key

    # Loading again returns the same identity (restart keeps node ID).
    second = load_or_create_node_key(key_path)
    assert second == first

    # Tampered stored address/public key is rejected.
    tampered = dict(data)
    tampered["address"] = "f" * 64
    key_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(NodeIdentityError, match="address"):
        load_or_create_node_key(key_path)

    tampered = dict(data)
    tampered["public_key"] = "02" + "1" * 64
    key_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(NodeIdentityError, match="public_key"):
        load_or_create_node_key(key_path)

    key_path.write_text("not json", encoding="utf-8")
    with pytest.raises(NodeIdentityError, match="cannot read"):
        load_or_create_node_key(key_path)

    key_path.write_text(json.dumps({"address": "a" * 64}), encoding="utf-8")
    with pytest.raises(NodeIdentityError, match="private_key"):
        load_or_create_node_key(key_path)

    missing = tmp_path / "nested" / "fresh_key.json"
    identity = load_or_create_node_key(missing)
    assert missing.is_file()
    assert identity.address == private_key_to_address(identity.private_key)


def test_hmac_request_auth_signs_and_rejects_tampering() -> None:
    token = "shared-network-secret"
    node_id = "a" * 64
    body = b'{"hello":"world"}'
    path = "/node/blocks?x=1"
    headers = sign_node_request(
        token, node_id, "POST", path, body, timestamp=1_700_000_000
    )
    assert headers[HEADER_NODE_ID] == node_id
    assert headers[HEADER_TIMESTAMP] == "1700000000"

    assert (
        verify_node_request(token, "POST", path, body, headers, now=1_700_000_010)
        == node_id
    )
    # Case-insensitive header lookup.
    lowercase = {key.lower(): value for key, value in headers.items()}
    assert (
        verify_node_request(token, "post", path, body, lowercase, now=1_700_000_000)
        == node_id
    )

    with pytest.raises(NodeAuthError, match="signature"):
        verify_node_request(
            token, "POST", path, b'{"hello":"tampered"}', headers, now=1_700_000_000
        )
    with pytest.raises(NodeAuthError, match="signature"):
        verify_node_request(
            token, "POST", "/node/transactions", body, headers, now=1_700_000_000
        )
    with pytest.raises(NodeAuthError, match="signature"):
        verify_node_request(
            token, "GET", path, body, headers, now=1_700_000_000
        )
    with pytest.raises(NodeAuthError, match="signature"):
        verify_node_request(
            "wrong-token", "POST", path, body, headers, now=1_700_000_000
        )
    with pytest.raises(NodeAuthError, match="skew"):
        verify_node_request(
            token, "POST", path, body, headers, now=1_700_000_301
        )

    with pytest.raises(NodeAuthError, match="node ID"):
        verify_node_request(token, "POST", path, body, {}, now=1_700_000_000)
    bad_node = dict(headers)
    bad_node[HEADER_NODE_ID] = "not-hex"
    with pytest.raises(NodeAuthError, match="node ID"):
        verify_node_request(
            token, "POST", path, body, bad_node, now=1_700_000_000
        )
    bad_ts = dict(headers)
    bad_ts[HEADER_TIMESTAMP] = "abc"
    with pytest.raises(NodeAuthError, match="timestamp"):
        verify_node_request(token, "POST", path, body, bad_ts, now=1_700_000_000)
    missing_sig = dict(headers)
    missing_sig.pop(HEADER_SIGNATURE)
    with pytest.raises(NodeAuthError, match="signature"):
        verify_node_request(token, "POST", path, body, missing_sig, now=1_700_000_000)


def test_peer_url_parsing_and_normalization() -> None:
    assert normalize_peer_url(" HTTP://127.0.0.1:5001/ ") == "http://127.0.0.1:5001"
    assert parse_peers(
        "http://127.0.0.1:5001/, http://127.0.0.1:5002,http://127.0.0.1:5001"
    ) == ["http://127.0.0.1:5001", "http://127.0.0.1:5002"]
    assert parse_peers("") == []
    assert parse_peers(None) == []
    for bad in ["", "ftp://host:1", "127.0.0.1:5001", "http://", "http://host:1/?a=1"]:
        with pytest.raises(ValueError):
            normalize_peer_url(bad)


def test_peer_manager_tracks_known_peers_and_backoff() -> None:
    own_id = private_key_to_address(generate_private_key())
    node_url = "http://127.0.0.1:5000"
    manager = PeerManager(
        node_id=own_id,
        token="token",
        node_url=node_url,
        configured_peers=[
            "http://127.0.0.1:5001/",
            node_url,
            "http://127.0.0.1:5002",
            "http://127.0.0.1:5001",
        ],
        backoff_base=1.0,
        max_backoff=5.0,
    )
    assert manager.urls() == ["http://127.0.0.1:5001", "http://127.0.0.1:5002"]
    assert manager.peer_count == 2
    assert manager.eligible_urls(now=0) == manager.urls()
    assert manager.add_peer(node_url) is None

    p1 = "http://127.0.0.1:5001"
    p2 = "http://127.0.0.1:5002"
    peer1_id = "b" * 64
    peer2_id = "c" * 64

    # Initially configured peers are not yet identified/known by node ID.
    assert not manager.is_known_peer(peer1_id)
    manager.record_success(p1, node_id=peer1_id, now=5)
    assert manager.is_known_peer(peer1_id)
    assert manager.known_node_ids() == [peer1_id]
    assert manager.url_for_node(peer1_id) == p1
    assert manager.get(p1).node_id == peer1_id

    # Registering a new peer by node ID + URL creates both mapping and record.
    manager.register_known_peer(peer2_id, "http://127.0.0.1:5002")
    assert manager.is_known_peer(peer2_id)
    assert manager.url_for_node(peer2_id) == p2
    # Self registration is ignored.
    manager.register_known_peer(own_id, "http://127.0.0.1:9999")
    assert not manager.is_known_peer(own_id)
    assert "http://127.0.0.1:9999" not in manager.urls()

    # Exponential backoff capped at max_backoff.
    manager.record_failure(p1, "down", now=10)
    assert manager.get(p1).consecutive_failures == 1
    assert manager.get(p1).next_attempt_at == 11
    assert p1 not in manager.eligible_urls(now=10.5)
    assert p1 in manager.eligible_urls(now=11)
    manager.record_failure(p1, "still down", now=11)
    assert manager.get(p1).next_attempt_at == 13
    manager.record_failure(p1, "again", now=13)
    assert manager.get(p1).next_attempt_at == 17
    manager.record_failure(p1, "again", now=17)
    assert manager.get(p1).next_attempt_at == 22  # capped at 5s
    assert manager.get(p1).last_error == "again"

    # Success clears failures and backoff.
    manager.record_success(p1, now=18)
    record = manager.get(p1)
    assert record.consecutive_failures == 0
    assert record.next_attempt_at == 0
    assert record.last_error is None
    assert manager.eligible_urls(now=18) == [p1, p2]
    assert manager.records()[0]["url"] == p1

    manager.record_failure(p2, "x", now=20)
    manager.reset_backoff()
    assert manager.eligible_urls(now=20) == [p1, p2]

    with pytest.raises(ValueError):
        PeerManager(node_id="bad", token="token")
    with pytest.raises(ValueError):
        manager.register_known_peer("bad", p1)
