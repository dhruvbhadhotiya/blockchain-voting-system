"""Tests for the authenticated ``/node/*`` Flask API."""
from __future__ import annotations

import time
from datetime import date

import pytest

from app import create_app
from blockchain.block import mine_block as build_block
from blockchain.codec import canonical_json_bytes
from blockchain.p2p import sign_node_request
from blockchain.transaction import Transaction


@pytest.fixture()
def app(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("DEMO_ACCOUNTS", "false")
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-secret")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("BLOCKCHAIN_PATH", str(tmp_path / "data" / "blockchain.json"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("NODE_DATA_DIR", str(tmp_path / "node-data"))
    monkeypatch.setenv("NETWORK_TOKEN", "route-test-token")
    monkeypatch.setenv("MINING_DIFFICULTY", "0")
    monkeypatch.setenv("MINER_ENABLED", "false")
    monkeypatch.setenv("PEERS", "")
    application = create_app()
    application.config.update(TESTING=True)
    yield application
    node = application.config.get("NODE")
    if node is not None:
        node.stop(timeout=1.0)


def _call(
    client,
    node,
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    sender_id: str | None = None,
    token: str = "route-test-token",
    timestamp: int | None = None,
):
    body = b"" if payload is None else canonical_json_bytes(payload)
    headers = sign_node_request(
        token,
        sender_id or node.node_id,
        method,
        path,
        body,
        timestamp=timestamp,
    )
    if payload is not None:
        headers["Content-Type"] = "application/json"
    return client.open(
        path,
        method=method,
        data=body if body else None,
        headers=headers,
    )


def test_node_api_requires_valid_hmac_and_serves_status_chain(app) -> None:
    node = app.config["NODE"]
    client = app.test_client()

    assert client.get("/node/status").status_code == 401
    wrong_token = _call(client, node, "GET", "/node/status", token="wrong-token")
    assert wrong_token.status_code == 401

    tampered_body = b"{}"
    headers = sign_node_request(
        "route-test-token", node.node_id, "POST", "/node/transactions", b"{}"
    )
    headers["Content-Type"] = "application/json"
    response = client.post("/node/transactions", data=tampered_body, headers=headers)
    # Same body here means valid auth; use a different body to test tampering.
    assert response.status_code in {200, 400, 202}
    tampered_headers = dict(headers)
    tampered_headers["X-Node-Signature"] = "0" * 64
    assert (
        client.post(
            "/node/transactions", data=tampered_body, headers=tampered_headers
        ).status_code
        == 401
    )

    stale = _call(
        client,
        node,
        "GET",
        "/node/status",
        timestamp=int(time.time()) - 1000,
    )
    assert stale.status_code == 401

    status_response = _call(client, node, "GET", "/node/status")
    assert status_response.status_code == 200
    payload = status_response.get_json()
    assert payload["node_id"] == node.node_id
    assert payload["network_id"] == "voting-network"
    assert payload["height"] == 0
    assert payload["tip_hash"] == node.chain.tip_hash
    assert payload["chain_valid"] is True
    assert payload["config"]["network_id"] == "voting-network"

    chain_response = _call(client, node, "GET", "/node/chain?from=0")
    assert chain_response.status_code == 200
    chain_payload = chain_response.get_json()
    assert chain_payload["height"] == 0
    assert len(chain_payload["blocks"]) == 1
    assert chain_payload["blocks"][0]["hash"] == node.chain.tip_hash

    # A signature over a different query string does not authorize the request.
    bad_query_headers = sign_node_request(
        "route-test-token", node.node_id, "GET", "/node/chain"
    )
    assert (
        client.get("/node/chain?from=0", headers=bad_query_headers).status_code == 401
    )
    assert _call(client, node, "GET", "/node/chain?from=-1").status_code == 400
    assert _call(client, node, "GET", "/node/chain?from=abc").status_code == 400
    assert _call(client, node, "GET", "/node/chain?from=0&limit=0").status_code == 400


def test_node_api_peers_blocks_transactions_and_size_limit(app) -> None:
    node = app.config["NODE"]
    client = app.test_client()
    peer_id = "a" * 64
    unknown_id = "b" * 64

    register = _call(
        client,
        node,
        "POST",
        "/node/peers/register",
        {"node_id": peer_id, "url": "http://127.0.0.1:5002/"},
        sender_id=peer_id,
    )
    assert register.status_code == 200
    assert register.get_json()["node_id"] == node.node_id
    assert node.peers.is_known_peer(peer_id)
    assert node.peers.url_for_node(peer_id) == "http://127.0.0.1:5002"

    mismatch = _call(
        client,
        node,
        "POST",
        "/node/peers/register",
        {"node_id": "c" * 64, "url": "http://127.0.0.1:5003"},
        sender_id=peer_id,
    )
    assert mismatch.status_code == 400

    # Blocks are only accepted from known peers.
    unknown_block = _call(
        client,
        node,
        "POST",
        "/node/blocks",
        {"block": {}},
        sender_id=unknown_id,
    )
    assert unknown_block.status_code == 403
    invalid_block = _call(
        client,
        node,
        "POST",
        "/node/blocks",
        {"block": {}},
        sender_id=peer_id,
    )
    assert invalid_block.status_code == 400

    bad_tx = _call(
        client,
        node,
        "POST",
        "/node/transactions",
        {"transaction": {}},
        sender_id=peer_id,
    )
    assert bad_tx.status_code == 400

    # The node's genesis transaction consumes nonce 0 for its own sender key.
    tx = Transaction.create(
        "add_candidate",
        private_key=node.private_key,
        nonce=1,
        payload={"candidate_id": "c1", "full_name": "One"},
        timestamp=500.0,
    )
    accepted = _call(
        client,
        node,
        "POST",
        "/node/transactions",
        {"transaction": tx.to_dict()},
        sender_id=peer_id,
    )
    assert accepted.status_code == 202
    assert accepted.get_json()["accepted"] is True
    duplicate = _call(
        client,
        node,
        "POST",
        "/node/transactions",
        {"transaction": tx.to_dict()},
        sender_id=peer_id,
    )
    assert duplicate.status_code == 200
    assert duplicate.get_json()["duplicate"] is True

    mempool = _call(client, node, "GET", "/node/transactions")
    assert mempool.status_code == 200
    assert mempool.get_json()["size"] == 1
    assert mempool.get_json()["transactions"][0]["txid"] == tx.txid

    peers = _call(client, node, "GET", "/node/peers")
    assert peers.status_code == 200
    assert peers.get_json()["peers"][0]["node_id"] == peer_id

    # Submit a valid block carrying the pending transaction from the peer.
    block = build_block(
        height=1,
        previous_hash=node.chain.tip_hash,
        transactions=[tx],
        difficulty=node.chain.next_difficulty,
        miner_private_key=node.private_key,
        timestamp=501.0,
    )
    block_response = _call(
        client,
        node,
        "POST",
        "/node/blocks",
        {"block": block.to_dict()},
        sender_id=peer_id,
    )
    assert block_response.status_code == 202
    assert block_response.get_json()["accepted"] is True
    assert node.chain.height == 1
    assert node.chain.tip_hash == block.hash
    assert node.status()["mempool_size"] == 0

    # Oversized request bodies are rejected before parsing.
    original_limit = node.max_request_bytes
    try:
        node.max_request_bytes = 64
        too_large = _call(
            client,
            node,
            "POST",
            "/node/transactions",
            {"transaction": tx.to_dict(), "padding": "x" * 200},
            sender_id=peer_id,
        )
        assert too_large.status_code == 413
    finally:
        node.max_request_bytes = original_limit


def test_create_app_wires_node_service_and_legacy_routes_still_work(app) -> None:
    node = app.config["NODE"]
    assert node is not None
    assert node.chain.height == 0
    assert node.chain_config.network_id == "voting-network"
    # Existing web routes remain available alongside the node API.
    client = app.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/voting/candidates").status_code in {200, 404}
