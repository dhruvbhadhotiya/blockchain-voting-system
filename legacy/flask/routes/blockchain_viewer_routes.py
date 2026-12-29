"""Blockchain viewer routes."""
from __future__ import annotations

import time
from datetime import datetime
from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, render_template, request

blockchain_viewer_blueprint = Blueprint(
    "blockchain_viewer", __name__, url_prefix="/blockchain"
)


@blockchain_viewer_blueprint.get("/explorer")
def render_blockchain_page():
    return render_template("blockchain_viewer.html")


def _serialize_block(block) -> dict:
    data = block.to_dict()
    data["transaction_count"] = len(block.transactions)
    return data


@blockchain_viewer_blueprint.get("/chain")
def chain_overview():
    blockchain = current_app.config["BLOCKCHAIN"]
    chain_data = [_serialize_block(block) for block in blockchain.chain]
    return (
        jsonify(
            {
                "length": len(chain_data),
                "valid": blockchain.is_chain_valid(),
                "blocks": chain_data,
                "pending_transactions": [txn.to_dict() for txn in blockchain.pending_transactions],
            }
        ),
        HTTPStatus.OK,
    )


@blockchain_viewer_blueprint.get("/blocks/<int:index>")
def block_detail(index: int):
    blockchain = current_app.config["BLOCKCHAIN"]
    if index < 0 or index >= len(blockchain.chain):
        return jsonify({"error": "Block index out of range"}), HTTPStatus.NOT_FOUND
    block = blockchain.chain[index]
    return jsonify(_serialize_block(block)), HTTPStatus.OK


@blockchain_viewer_blueprint.get("/search")
def search_blockchain():
    """Search blockchain with advanced filters."""
    query = request.args.get("q", "").strip()
    search_type = request.args.get("type", "auto")
    
    # Advanced filters
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    min_transactions = request.args.get("min_transactions", type=int)
    max_transactions = request.args.get("max_transactions", type=int)
    exclude_genesis = request.args.get("exclude_genesis") == "true"
    exclude_empty = request.args.get("exclude_empty") == "true"
    
    if not query:
        return jsonify({"error": "Search query is required"}), HTTPStatus.BAD_REQUEST

    blockchain = current_app.config["BLOCKCHAIN"]
    matches = []

    try:
        # Convert date strings to timestamps if provided
        timestamp_from = None
        timestamp_to = None
        if date_from:
            timestamp_from = datetime.fromisoformat(date_from.replace('T', ' ')).timestamp()
        if date_to:
            timestamp_to = datetime.fromisoformat(date_to.replace('T', ' ')).timestamp()

        for block in blockchain.chain:
            # Apply filters
            if exclude_genesis and block.index == 0:
                continue
                
            transaction_count = len(block.transactions) if block.transactions else 0
            
            if exclude_empty and transaction_count == 0:
                continue
                
            if min_transactions is not None and transaction_count < min_transactions:
                continue
                
            if max_transactions is not None and transaction_count > max_transactions:
                continue
                
            if timestamp_from and block.timestamp < timestamp_from:
                continue
                
            if timestamp_to and block.timestamp > timestamp_to:
                continue

            # Search logic based on type
            if search_type == "auto":
                # Auto-detect search type
                if query.isdigit():
                    # Block number search
                    if block.index == int(query):
                        matches.append({
                            "type": "block",
                            "block": _block_to_dict(block),
                            "match_reason": f"Block number: {query}"
                        })
                elif len(query) == 64:  # Likely a hash
                    # Hash search
                    if block.hash == query or block.previous_hash == query:
                        matches.append({
                            "type": "block",
                            "block": _block_to_dict(block),
                            "match_reason": f"Hash match: {query[:16]}..."
                        })
                else:
                    # Search in transactions for wallet address or candidate
                    _search_transactions(block, query, matches)
            elif search_type == "block" and query.isdigit():
                if block.index == int(query):
                    matches.append({
                        "type": "block",
                        "block": _block_to_dict(block),
                        "match_reason": f"Block number: {query}"
                    })
            elif search_type == "hash":
                if block.hash == query or block.previous_hash == query:
                    matches.append({
                        "type": "block",
                        "block": _block_to_dict(block),
                        "match_reason": f"Hash match: {query[:16]}..."
                    })
            elif search_type in ["address", "candidate"]:
                _search_transactions(block, query, matches)

        return jsonify({
            "matches": matches,
            "total_found": len(matches),
            "query": query,
            "search_type": search_type
        }), HTTPStatus.OK

    except Exception as e:
        current_app.logger.error(f"Search error: {e}")
        return jsonify({"error": "Search failed"}), HTTPStatus.INTERNAL_SERVER_ERROR


def _search_transactions(block, query, matches):
    """Search transactions within a block."""
    for transaction in block.transactions:
        if (query in transaction.get("voter_address", "") or 
            query in transaction.get("candidate_id", "") or
            query in transaction.get("vote_signature", "")):
            
            matches.append({
                "type": "transaction",
                "block_index": block.index,
                "transaction": transaction,
                "match_reason": f"Transaction match in block #{block.index}"
            })


def _block_to_dict(block):
    """Convert block object to dictionary."""
    return {
        "index": block.index,
        "timestamp": block.timestamp,
        "transactions": block.transactions,
        "previous_hash": block.previous_hash,
        "hash": block.hash,
        "nonce": block.nonce,
        "transaction_count": len(block.transactions) if block.transactions else 0
    }


@blockchain_viewer_blueprint.get("/validate")
def validate_blockchain():
    """Enhanced blockchain validation with detailed integrity report."""
    blockchain = current_app.config["BLOCKCHAIN"]
    
    is_valid = blockchain.is_chain_valid()
    details = {
        "verified_blocks": 0,
        "total_blocks": len(blockchain.chain),
        "invalid_blocks": [],
        "validation_timestamp": time.time()
    }
    
    # Detailed validation
    for i, block in enumerate(blockchain.chain):
        if i == 0:  # Genesis block
            details["verified_blocks"] += 1
            continue
            
        # Verify previous hash link
        if block.previous_hash != blockchain.chain[i - 1].hash:
            details["invalid_blocks"].append({
                "index": i,
                "issue": "Invalid previous hash link"
            })
            continue
            
        # Verify block hash
        if block.hash != block.calculate_hash():
            details["invalid_blocks"].append({
                "index": i,
                "issue": "Invalid block hash"
            })
            continue
            
        details["verified_blocks"] += 1
    
    details["valid_blocks"] = details["verified_blocks"]
    
    return (
        jsonify({
            "valid": is_valid,
            "details": details,
            "integrity_score": (details["verified_blocks"] / details["total_blocks"]) * 100
        }),
        HTTPStatus.OK,
    )
