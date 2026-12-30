"""Authenticated internal node API (``/node/*``) for P2P consensus."""
from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import Blueprint, abort, current_app, g, jsonify, request

from blockchain.node import NodeError, NodeValidationError, UnknownPeerError
from blockchain.p2p import NodeAuthError, verify_node_request

node_blueprint = Blueprint("node", __name__, url_prefix="/node")


def _get_node():
    node = current_app.config.get("NODE")
    if node is None:
        abort(503, description="node service is not configured")
    return node


def _request_target() -> str:
    """Return path plus query string matching what the client signed."""
    full_path = request.full_path
    if full_path.endswith("?"):
        full_path = full_path[:-1]
    return full_path


def _json_error(message: str, status: int):
    return jsonify({"error": message}), status


def require_node_auth(view: Callable[..., Any]) -> Callable[..., Any]:
    """Require a valid HMAC node request; exposes sender in ``g.node_sender``."""

    @wraps(view)
    def wrapper(*args: Any, **kwargs: Any):
        node = _get_node()
        content_length = request.content_length
        if content_length is not None and content_length > node.max_request_bytes:
            return _json_error("request body too large", 413)
        body = request.get_data(cache=True)
        if len(body) > node.max_request_bytes:
            return _json_error("request body too large", 413)
        try:
            sender = verify_node_request(
                node.network_token,
                request.method,
                _request_target(),
                body,
                request.headers,
            )
        except NodeAuthError as exc:
            return _json_error(f"unauthorized node request: {exc}", 401)
        g.node_sender = sender
        return view(*args, **kwargs)

    return wrapper


@node_blueprint.route("/status", methods=["GET"])
@require_node_auth
def node_status():
    return jsonify(_get_node().status())


@node_blueprint.route("/chain", methods=["GET"])
@require_node_auth
def node_chain():
    node = _get_node()
    raw_from = request.args.get("from", "0")
    try:
        from_height = int(raw_from)
    except (TypeError, ValueError):
        return _json_error("from must be a non-negative integer", 400)
    if from_height < 0:
        return _json_error("from must be a non-negative integer", 400)
    raw_limit = request.args.get("limit")
    limit: int | None = None
    if raw_limit is not None:
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            return _json_error("limit must be a positive integer", 400)
        if limit < 1:
            return _json_error("limit must be a positive integer", 400)
    try:
        payload = node.chain_payload(from_height, limit=limit)
    except ValueError as exc:
        return _json_error(str(exc), 400)
    return jsonify(payload)


@node_blueprint.route("/blocks", methods=["POST"])
@require_node_auth
def node_blocks():
    node = _get_node()
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _json_error("request body must be a JSON object", 400)
    try:
        result = node.ingest_blocks_payload(payload, sender_node_id=g.node_sender)
    except UnknownPeerError as exc:
        return _json_error(str(exc), 403)
    except NodeValidationError as exc:
        return _json_error(str(exc), 400)
    except NodeError as exc:
        return _json_error(str(exc), 500)
    return jsonify(result), 202 if result.get("accepted") else 200


@node_blueprint.route("/transactions", methods=["GET"])
@require_node_auth
def node_transactions_get():
    return jsonify(_get_node().mempool_payload())


@node_blueprint.route("/transactions", methods=["POST"])
@require_node_auth
def node_transactions_post():
    node = _get_node()
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _json_error("request body must be a JSON object", 400)
    transaction = payload.get("transaction", payload)
    try:
        result = node.submit_transaction(
            transaction, from_peer=True, sender_node_id=g.node_sender
        )
    except NodeValidationError as exc:
        return _json_error(str(exc), 400)
    except NodeError as exc:
        return _json_error(str(exc), 500)
    return jsonify(result), 202 if result.get("accepted") else 200


@node_blueprint.route("/peers", methods=["GET"])
@require_node_auth
def node_peers():
    return jsonify(_get_node().peers_payload())


@node_blueprint.route("/peers/register", methods=["POST"])
@require_node_auth
def node_peers_register():
    node = _get_node()
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _json_error("request body must be a JSON object", 400)
    try:
        result = node.handle_peer_registration(g.node_sender, payload)
    except NodeValidationError as exc:
        return _json_error(str(exc), 400)
    return jsonify(result), 200


__all__ = ["node_blueprint", "require_node_auth"]
