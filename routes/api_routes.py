"""Public, read-only JSON API backed by the node chain (Phase 4)."""
from __future__ import annotations

import time
from http import HTTPStatus
from typing import Any

from flask import Blueprint, jsonify, request

from blockchain.chain import ChainError, validate_chain
from blockchain.merkle import MerkleError, build_proof, verify_proof
from blockchain.serialization import iso_timestamp, serialize_block, serialize_transaction
from blockchain.transaction import is_hex64

from .portal import get_node

api_blueprint = Blueprint("api", __name__, url_prefix="/api")

_DEFAULT_BLOCK_LIMIT = 100


def _error(message: str, status: int = HTTPStatus.BAD_REQUEST):
    return jsonify({"error": message}), status


def _block_summary(block: Any) -> dict[str, Any]:
    return {
        "height": block.height,
        "index": block.height,
        "hash": block.hash,
        "timestamp": block.timestamp,
        "merkle_root": block.merkle_root,
        "difficulty": block.difficulty,
        "tx_count": len(block.transactions),
    }


def _find_transaction(node: Any, txid: str) -> tuple[Any | None, Any | None]:
    for block in node.chain.blocks:
        for transaction in block.transactions:
            if transaction.txid == txid:
                return transaction, block
    for transaction in node.pending_transactions():
        if transaction.txid == txid:
            return transaction, None
    return None, None


@api_blueprint.get("/status")
def api_status():
    node = get_node()
    payload = node.status()
    payload["chain_valid"] = node.is_chain_valid()
    payload["block_count"] = len(node.chain.blocks)
    payload["server_time"] = time.time()
    return jsonify(payload), HTTPStatus.OK


@api_blueprint.get("/blocks")
def api_blocks():
    node = get_node()
    raw_from = request.args.get("from", "0")
    try:
        from_height = int(raw_from)
    except (TypeError, ValueError):
        return _error("from must be a non-negative integer")
    if from_height < 0:
        return _error("from must be a non-negative integer")

    raw_limit = request.args.get("limit")
    if raw_limit is None or raw_limit == "":
        limit = _DEFAULT_BLOCK_LIMIT
    else:
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return _error("limit must be a positive integer")
        if limit < 1:
            return _error("limit must be a positive integer")
    limit = min(limit, node.max_blocks_per_message)

    blocks = node.chain.blocks
    selected = blocks[from_height : from_height + limit]
    running_work = sum(block.work for block in blocks[:from_height])
    serialized: list[dict[str, Any]] = []
    for block in selected:
        running_work += block.work
        item = serialize_block(block)
        item["work"] = block.work
        item["cumulative_work"] = running_work
        serialized.append(item)

    return (
        jsonify(
            {
                "node_id": node.node_id,
                "network_id": node.chain.config.network_id,
                "height": node.chain.height,
                "total_blocks": len(blocks),
                "tip_hash": node.chain.tip_hash,
                "cumulative_work": node.chain.cumulative_work,
                "from": from_height,
                "count": len(serialized),
                "limit": limit,
                "blocks": serialized,
            }
        ),
        HTTPStatus.OK,
    )


@api_blueprint.get("/blocks/<identifier>")
def api_block_detail(identifier: str):
    node = get_node()
    blocks = node.chain.blocks
    candidate = identifier.strip()
    block = None
    if len(candidate) == 64 and is_hex64(candidate.lower()):
        normalized = candidate.lower()
        for existing in blocks:
            if existing.hash == normalized:
                block = existing
                break
        if block is None:
            return _error("Block not found", HTTPStatus.NOT_FOUND)
    elif candidate.isdigit():
        height = int(candidate)
        if 0 <= height < len(blocks):
            block = blocks[height]
        if block is None:
            return _error("Block not found", HTTPStatus.NOT_FOUND)
    else:
        return _error("identifier must be a block height or 64-character block hash")

    item = serialize_block(block)
    item["work"] = block.work
    item["cumulative_work"] = sum(
        existing.work for existing in blocks[: block.height + 1]
    )
    return jsonify(item), HTTPStatus.OK


@api_blueprint.get("/tx/<txid>")
def api_transaction(txid: str):
    node = get_node()
    normalized = txid.strip().lower()
    if not is_hex64(normalized):
        return _error("txid must be 64 hex characters")
    transaction, block = _find_transaction(node, normalized)
    if transaction is None:
        return _error("Transaction not found", HTTPStatus.NOT_FOUND)
    if block is None:
        return (
            jsonify(
                {
                    "txid": normalized,
                    "status": "pending",
                    "mined": False,
                    "block_index": None,
                    "height": None,
                    "block": None,
                    "transaction": serialize_transaction(transaction),
                }
            ),
            HTTPStatus.OK,
        )
    return (
        jsonify(
            {
                "txid": normalized,
                "status": "mined",
                "mined": True,
                "block_index": block.height,
                "height": block.height,
                "block": _block_summary(block),
                "transaction": serialize_transaction(transaction),
            }
        ),
        HTTPStatus.OK,
    )


@api_blueprint.get("/tx/<txid>/proof")
def api_transaction_proof(txid: str):
    node = get_node()
    normalized = txid.strip().lower()
    if not is_hex64(normalized):
        return _error("txid must be 64 hex characters")
    transaction, block = _find_transaction(node, normalized)
    if transaction is None:
        return _error("Transaction not found", HTTPStatus.NOT_FOUND)
    if block is None:
        return _error(
            "Transaction is still pending; a Merkle proof is available after inclusion",
            HTTPStatus.CONFLICT,
        )
    try:
        proof = build_proof([tx.txid for tx in block.transactions], normalized)
        verified = verify_proof(normalized, proof, expected_root=block.merkle_root)
    except MerkleError as exc:
        return _error(f"Unable to build Merkle proof: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)
    return (
        jsonify(
            {
                "txid": normalized,
                "verified": verified,
                "block": _block_summary(block),
                "merkle_root": block.merkle_root,
                "proof": proof,
                "siblings": proof["siblings"],
                "leaf_index": proof["index"],
                "leaves_count": proof["total"],
            }
        ),
        HTTPStatus.OK,
    )


@api_blueprint.get("/mempool")
def api_mempool():
    node = get_node()
    transactions = [
        serialize_transaction(transaction)
        for transaction in node.pending_transactions()
    ]
    return (
        jsonify(
            {
                "node_id": node.node_id,
                "height": node.chain.height,
                "next_height": node.chain.height + 1,
                "size": len(transactions),
                "transactions": transactions,
            }
        ),
        HTTPStatus.OK,
    )


@api_blueprint.get("/peers")
def api_peers():
    node = get_node()
    payload = node.peers_payload()
    payload["peer_count"] = len(payload.get("peers", []))
    return jsonify(payload), HTTPStatus.OK


@api_blueprint.get("/validate")
def api_validate():
    node = get_node()
    blocks = list(node.chain.blocks)
    valid = True
    error: str | None = None
    try:
        validate_chain(blocks, node.chain.config, full=True)
    except ChainError as exc:
        valid = False
        error = str(exc)
    return (
        jsonify(
            {
                "valid": valid,
                "error": error,
                "total_blocks": len(blocks),
                "verified_blocks": len(blocks) if valid else 0,
                "height": node.chain.height,
                "tip_hash": node.chain.tip_hash,
                "cumulative_work": node.chain.cumulative_work,
                "validated_at": iso_timestamp(time.time()),
                "integrity_score": 100.0 if valid else 0.0,
            }
        ),
        HTTPStatus.OK,
    )


__all__ = ["api_blueprint"]
