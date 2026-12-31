"""Blockchain viewer routes backed by the node chain (Phase 3)."""
from __future__ import annotations

import time
from datetime import datetime
from http import HTTPStatus
from typing import Any

from flask import Blueprint, current_app, jsonify, render_template, request

from blockchain.block import BlockError
from blockchain.serialization import serialize_block, serialize_transaction

from .portal import get_node

blockchain_viewer_blueprint = Blueprint(
    "blockchain_viewer", __name__, url_prefix="/blockchain"
)


@blockchain_viewer_blueprint.get("/explorer")
def render_blockchain_page():
    return render_template("blockchain_viewer.html")


def _serialize_block(block: Any) -> dict[str, Any]:
    return serialize_block(block)


@blockchain_viewer_blueprint.get("/chain")
def chain_overview():
    node = get_node()
    chain_data = [serialize_block(block) for block in node.chain.blocks]
    return (
        jsonify(
            {
                "length": len(chain_data),
                "valid": node.is_chain_valid(),
                "blocks": chain_data,
                "pending_transactions": [
                    serialize_transaction(tx) for tx in node.pending_transactions()
                ],
            }
        ),
        HTTPStatus.OK,
    )


@blockchain_viewer_blueprint.get("/blocks/<int:index>")
def block_detail(index: int):
    node = get_node()
    if index < 0 or index >= len(node.chain.blocks):
        return jsonify({"error": "Block index out of range"}), HTTPStatus.NOT_FOUND
    block = node.chain.blocks[index]
    return jsonify(serialize_block(block)), HTTPStatus.OK


@blockchain_viewer_blueprint.get("/search")
def search_blockchain():
    """Search blockchain with advanced filters."""
    query = request.args.get("q", "").strip()
    search_type = request.args.get("type", "auto")

    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    min_transactions = request.args.get("min_transactions", type=int)
    max_transactions = request.args.get("max_transactions", type=int)
    exclude_genesis = request.args.get("exclude_genesis") == "true"
    exclude_empty = request.args.get("exclude_empty") == "true"

    if not query:
        return jsonify({"error": "Search query is required"}), HTTPStatus.BAD_REQUEST

    node = get_node()
    matches: list[dict[str, Any]] = []

    try:
        timestamp_from = None
        timestamp_to = None
        if date_from:
            timestamp_from = datetime.fromisoformat(date_from.replace("T", " ")).timestamp()
        if date_to:
            timestamp_to = datetime.fromisoformat(date_to.replace("T", " ")).timestamp()

        for block in node.chain.blocks:
            if exclude_genesis and block.height == 0:
                continue

            transaction_count = len(block.transactions) if block.transactions else 0
            if exclude_empty and transaction_count == 0:
                continue
            if min_transactions is not None and transaction_count < min_transactions:
                continue
            if max_transactions is not None and transaction_count > max_transactions:
                continue
            if timestamp_from is not None and block.timestamp < timestamp_from:
                continue
            if timestamp_to is not None and block.timestamp > timestamp_to:
                continue

            if search_type == "auto":
                if query.isdigit():
                    if block.height == int(query):
                        matches.append(
                            {
                                "type": "block",
                                "block": serialize_block(block),
                                "match_reason": f"Block number: {query}",
                            }
                        )
                elif len(query) == 64:
                    if block.hash == query or block.previous_hash == query:
                        matches.append(
                            {
                                "type": "block",
                                "block": serialize_block(block),
                                "match_reason": f"Hash match: {query[:16]}...",
                            }
                        )
                    else:
                        _search_transactions(block, query, matches)
                else:
                    _search_transactions(block, query, matches)
            elif search_type == "block" and query.isdigit():
                if block.height == int(query):
                    matches.append(
                        {
                            "type": "block",
                            "block": serialize_block(block),
                            "match_reason": f"Block number: {query}",
                        }
                    )
            elif search_type == "hash":
                if block.hash == query or block.previous_hash == query:
                    matches.append(
                        {
                            "type": "block",
                            "block": serialize_block(block),
                            "match_reason": f"Hash match: {query[:16]}...",
                        }
                    )
                else:
                    _search_transactions(block, query, matches)
            elif search_type in ["address", "candidate"]:
                _search_transactions(block, query, matches)

        return jsonify(
            {
                "matches": matches,
                "total_found": len(matches),
                "query": query,
                "search_type": search_type,
            }
        ), HTTPStatus.OK

    except Exception as e:
        current_app.logger.error(f"Search error: {e}")
        return jsonify({"error": "Search failed"}), HTTPStatus.INTERNAL_SERVER_ERROR


def _transaction_haystack(transaction: dict[str, Any]) -> list[str]:
    values: list[str] = [
        str(transaction.get("type", "")),
        str(transaction.get("sender_address", "")),
        str(transaction.get("from_pubkey", "")),
        str(transaction.get("signature", "")),
        str(transaction.get("txid", "")),
    ]
    payload = transaction.get("payload")
    if isinstance(payload, dict):
        values.extend(str(value) for value in payload.values())
    for key in (
        "candidate_id",
        "voter_address",
        "full_name",
        "manifesto",
        "wallet_address",
        "voter_id",
        "election_id",
    ):
        if transaction.get(key) is not None:
            values.append(str(transaction[key]))
    return values


def _search_transactions(block: Any, query: str, matches: list[dict[str, Any]]) -> None:
    """Search serialized transactions within a block."""
    needle = query.lower()
    for transaction in block.transactions:
        data = serialize_transaction(transaction)
        if any(needle in value.lower() for value in _transaction_haystack(data)):
            matches.append(
                {
                    "type": "transaction",
                    "block_index": block.height,
                    "transaction": data,
                    "match_reason": f"Transaction match in block #{block.height}",
                }
            )


def _block_to_dict(block: Any) -> dict[str, Any]:
    return serialize_block(block)


@blockchain_viewer_blueprint.get("/validate")
def validate_blockchain():
    """Enhanced blockchain validation with detailed integrity report."""
    node = get_node()
    chain = node.chain.blocks
    is_valid = node.is_chain_valid()
    details: dict[str, Any] = {
        "verified_blocks": 0,
        "total_blocks": len(chain),
        "invalid_blocks": [],
        "validation_timestamp": time.time(),
    }

    for index, block in enumerate(chain):
        if index == 0:
            try:
                block.verify()
            except BlockError as exc:
                details["invalid_blocks"].append(
                    {"index": index, "issue": f"Invalid genesis block: {exc}"}
                )
                continue
            details["verified_blocks"] += 1
            continue

        if block.previous_hash != chain[index - 1].hash:
            details["invalid_blocks"].append(
                {"index": index, "issue": "Invalid previous hash link"}
            )
            continue
        try:
            block.verify()
        except BlockError as exc:
            details["invalid_blocks"].append(
                {"index": index, "issue": f"Invalid block: {exc}"}
            )
            continue
        details["verified_blocks"] += 1

    details["valid_blocks"] = details["verified_blocks"]
    score = (
        (details["verified_blocks"] / details["total_blocks"]) * 100
        if details["total_blocks"]
        else 0.0
    )

    return (
        jsonify(
            {
                "valid": is_valid,
                "details": details,
                "integrity_score": score,
            }
        ),
        HTTPStatus.OK,
    )
