"""Officer portal routes backed by the on-chain ledger (Phase 3)."""
from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from http import HTTPStatus

from flask import Blueprint, Response, current_app, jsonify, redirect, render_template, request, url_for

from auth import AuthSession
from auth.decorators import login_required, roles_required
from blockchain.chain import ChainError, validate_chain
from blockchain.serialization import serialize_block, serialize_transaction
from voting_engine import GovernanceError

from .portal import (
    candidates_from_state,
    current_officer,
    election_state_payload,
    get_node,
    get_voting_engine,
)

officer_blueprint = Blueprint("officer", __name__, url_prefix="/officer")


def _verify_credentials(username: str, password: str) -> bool:
    officer_manager = current_app.config["OFFICER_MANAGER"]
    return officer_manager.authenticate(username, password) is not None


def _database():
    return current_app.config["DATABASE_MANAGER"]


def _user_to_dict(user) -> dict:
    return {
        "registration_id": user.registration_id,
        "full_name": user.full_name,
        "wallet_address": user.wallet_address,
        "registered_on": user.created_at.isoformat() if user.created_at else None,
    }


def _audit(action: str, details: str = "") -> None:
    actor = AuthSession.current_user() or "officer"
    _database().add_audit_log(actor=actor, action=action, details=details)


def _current_officer_or_error():
    officer = current_officer()
    if officer is None or not officer.private_key:
        return None, (
            jsonify({"error": "Officer signing identity is unavailable"}),
            HTTPStatus.FORBIDDEN,
        )
    return officer, None


def _ledger_candidate(state, candidate_id: str) -> dict | None:
    for candidate in candidates_from_state(state):
        if candidate["candidate_id"] == candidate_id:
            return candidate
    return None


@officer_blueprint.post("/login")
# @require_csrf_token  # Temporarily disabled for testing
def officer_login():
    payload = request.get_json(silent=True) or {}

    print(f"Officer login payload: {payload}")  # Debug log

    username = payload.get("username")
    password = payload.get("password")
    if not username or not password:
        return jsonify({"error": "username and password required"}), HTTPStatus.BAD_REQUEST

    if not _verify_credentials(username, password):
        return jsonify({"error": "Invalid officer credentials"}), HTTPStatus.UNAUTHORIZED

    AuthSession.login(username.strip().lower(), roles=["officer"])
    _audit("officer_login", "Officer signed in")
    return (
        jsonify(
            {
                "message": "Officer login successful",
                "redirect_url": url_for("officer.render_officer_portal"),
            }
        ),
        HTTPStatus.OK,
    )


@officer_blueprint.get("/portal")
def render_officer_portal():
    if "officer" not in AuthSession.current_roles():
        return redirect(url_for("registration.render_login_form"))
    return render_template("officer_dashboard.html")


@officer_blueprint.post("/logout")
@login_required
@roles_required("officer")
def officer_logout():
    _audit("officer_logout", "Officer signed out")
    AuthSession.logout()
    return jsonify({"message": "Officer logged out"}), HTTPStatus.OK


@officer_blueprint.get("/dashboard")
@login_required
@roles_required("officer")
def officer_dashboard():
    node = get_node()
    state = node.ledger_state()
    status = node.status()

    return (
        jsonify(
            {
                "total_registered_voters": len(state.voters),
                "total_votes_cast": state.total_votes,
                "pending_transactions": len(node.pending_transactions()),
                "blockchain_valid": node.is_chain_valid(),
                "height": status["height"],
                "block_count": len(node.chain.blocks),
                "tip_hash": status["tip_hash"],
                "difficulty": status["difficulty"],
                "next_difficulty": status["next_difficulty"],
                "cumulative_work": status["cumulative_work"],
                "mempool_size": status["mempool_size"],
                "peer_count": status["peer_count"],
                "peers": status["peers"],
                "node_id": status["node_id"],
                "network_id": status["network_id"],
                "miner_enabled": status["miner_enabled"],
                "running": status["running"],
            }
        ),
        HTTPStatus.OK,
    )


@officer_blueprint.get("/mempool")
@login_required
@roles_required("officer")
def officer_mempool():
    node = get_node()
    transactions = [
        serialize_transaction(transaction)
        for transaction in node.pending_transactions()
    ]
    return (
        jsonify(
            {
                "size": len(transactions),
                "next_height": node.chain.height + 1,
                "transactions": transactions,
            }
        ),
        HTTPStatus.OK,
    )


@officer_blueprint.get("/peers")
@login_required
@roles_required("officer")
def officer_peers():
    node = get_node()
    payload = node.peers_payload()
    payload["peer_count"] = len(payload.get("peers", []))
    status = node.status()
    payload["height"] = status["height"]
    payload["running"] = status["running"]
    payload["miner_enabled"] = status["miner_enabled"]
    payload["network_id"] = status["network_id"]
    return jsonify(payload), HTTPStatus.OK


def _audit_export_payload(node) -> dict:
    state = node.ledger_state()
    blocks = list(node.chain.blocks)
    serialized_blocks = []
    running_work = 0
    for block in blocks:
        running_work += block.work
        item = serialize_block(block)
        item["work"] = block.work
        item["cumulative_work"] = running_work
        serialized_blocks.append(item)

    valid = True
    error = None
    try:
        validate_chain(blocks, node.chain.config, full=True)
    except ChainError as exc:
        valid = False
        error = str(exc)

    status = node.status()
    status["chain_valid"] = valid
    pending = [
        serialize_transaction(transaction)
        for transaction in node.pending_transactions()
    ]
    return {
        "export_version": 1,
        "exported_at": datetime.now(UTC).isoformat(),
        "exported_by": AuthSession.current_user(),
        "node": status,
        "validation": {
            "valid": valid,
            "error": error,
            "total_blocks": len(blocks),
        },
        "election": {
            "state": election_state_payload(state),
            "total_registered_voters": len(state.voters),
            "total_votes_cast": state.total_votes,
            "tallies": dict(state.tallies),
            "candidates": candidates_from_state(state),
            "officers": sorted(state.officers),
            "nullifiers_count": len(state.nullifiers),
        },
        "blocks": serialized_blocks,
        "mempool": {
            "size": len(pending),
            "transactions": pending,
        },
    }


def _audit_export_csv(node) -> str:
    columns = [
        "block_height",
        "block_hash",
        "block_timestamp",
        "block_merkle_root",
        "block_difficulty",
        "block_nonce",
        "block_work",
        "cumulative_work",
        "tx_index",
        "txid",
        "tx_type",
        "sender_address",
        "tx_nonce",
        "tx_timestamp",
        "candidate_id",
        "tx_payload_json",
        "tx_signature",
        "tx_valid_signature",
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    running_work = 0
    for block in node.chain.blocks:
        running_work += block.work
        base_row = {
            "block_height": block.height,
            "block_hash": block.hash,
            "block_timestamp": block.timestamp,
            "block_merkle_root": block.merkle_root,
            "block_difficulty": block.difficulty,
            "block_nonce": block.nonce,
            "block_work": block.work,
            "cumulative_work": running_work,
        }
        if not block.transactions:
            writer.writerow(
                {
                    **base_row,
                    "tx_index": "",
                    "txid": "",
                    "tx_type": "",
                    "sender_address": "",
                    "tx_nonce": "",
                    "tx_timestamp": "",
                    "candidate_id": "",
                    "tx_payload_json": "",
                    "tx_signature": "",
                    "tx_valid_signature": "",
                }
            )
            continue
        for index, transaction in enumerate(block.transactions):
            serialized = serialize_transaction(transaction)
            payload = transaction.payload if isinstance(transaction.payload, dict) else {}
            writer.writerow(
                {
                    **base_row,
                    "tx_index": index,
                    "txid": transaction.txid,
                    "tx_type": transaction.type,
                    "sender_address": serialized.get("sender_address", ""),
                    "tx_nonce": transaction.nonce,
                    "tx_timestamp": transaction.timestamp,
                    "candidate_id": payload.get("candidate_id", ""),
                    "tx_payload_json": json.dumps(
                        payload, sort_keys=True, separators=(",", ":")
                    ),
                    "tx_signature": transaction.signature,
                    "tx_valid_signature": str(transaction.verify_signature()).lower(),
                }
            )
    return output.getvalue()


@officer_blueprint.get("/audit/export")
@login_required
@roles_required("officer")
def export_chain_audit():
    export_format = (request.args.get("format") or "json").strip().lower()
    if export_format not in {"json", "csv"}:
        return (
            jsonify({"error": "format must be 'json' or 'csv'"}),
            HTTPStatus.BAD_REQUEST,
        )
    node = get_node()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    if export_format == "json":
        body = json.dumps(_audit_export_payload(node), indent=2, sort_keys=True)
        filename = f"chain-audit-{stamp}.json"
        mimetype = "application/json"
    else:
        body = _audit_export_csv(node)
        filename = f"chain-audit-{stamp}.csv"
        mimetype = "text/csv"
    _audit("audit_export", f"Exported chain audit as {export_format.upper()}")
    response = Response(body, mimetype=mimetype)
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "no-store"
    return response


@officer_blueprint.post("/election/control")
@login_required
@roles_required("officer")
def election_control():
    payload = request.get_json(silent=True) or {}
    action = payload.get("action")
    if action not in {"start", "pause", "end", "declare"}:
        return jsonify({"error": "Invalid action"}), HTTPStatus.BAD_REQUEST

    officer, error = _current_officer_or_error()
    if error is not None:
        return error

    node = get_node()
    engine = get_voting_engine()

    try:
        if action == "declare":
            current = node.ledger_state()
            if current.election_status == "not_started":
                return (
                    jsonify({"error": "Cannot declare results before election starts"}),
                    HTTPStatus.CONFLICT,
                )
            if current.election_status in {"active", "paused"}:
                engine.election_action(officer.private_key, "end", mine=True)
        else:
            engine.election_action(officer.private_key, action, mine=True)
    except GovernanceError as exc:
        return jsonify({"error": str(exc)}), HTTPStatus.CONFLICT

    state = node.ledger_state()
    serialized = election_state_payload(state)
    _audit("election_state_change", f"Set election status to {serialized['status']}")
    message = (
        "Election results declared"
        if action == "declare"
        else f"Election status updated to {serialized['status']}"
    )
    return (
        jsonify({"message": message, "state": serialized}),
        HTTPStatus.OK,
    )


@officer_blueprint.post("/mine")
@login_required
@roles_required("officer")
def mine_pending_transactions():
    payload = request.get_json(silent=True) or {}
    minimum = payload.get("minimum_transactions", 1)
    try:
        minimum_int = int(minimum)
        if minimum_int < 1:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "minimum_transactions must be a positive integer"}), HTTPStatus.BAD_REQUEST

    voting_engine = get_voting_engine()
    node = get_node()
    block_index = voting_engine.mine_pending_transactions(minimum_transactions=minimum_int)
    mined = block_index is not None

    response = {
        "mined": mined,
        "block_index": block_index,
        "pending_transactions": len(node.pending_transactions()),
    }

    status = HTTPStatus.CREATED if mined else HTTPStatus.ACCEPTED
    detail = f"Mined block #{block_index}" if mined else "No block mined"
    _audit("mine_pending", detail)
    return jsonify(response), status


@officer_blueprint.get("/election/state")
@login_required
@roles_required("officer")
def get_election_state():
    state = get_node().ledger_state()
    return jsonify(election_state_payload(state)), HTTPStatus.OK


@officer_blueprint.get("/candidates")
@login_required
@roles_required("officer")
def list_candidates():
    state = get_node().ledger_state()
    return jsonify({"candidates": candidates_from_state(state)}), HTTPStatus.OK


@officer_blueprint.post("/candidates")
@login_required
@roles_required("officer")
def add_candidate():
    payload = request.get_json(silent=True) or {}
    candidate_id = (payload.get("candidate_id") or "").strip()
    full_name = (payload.get("full_name") or "").strip()
    manifesto = (payload.get("manifesto") or "").strip()
    if not candidate_id or not full_name or not manifesto:
        return jsonify({"error": "candidate_id, full_name, and manifesto are required"}), HTTPStatus.BAD_REQUEST

    officer, error = _current_officer_or_error()
    if error is not None:
        return error

    engine = get_voting_engine()
    node = get_node()
    try:
        engine.add_candidate(
            officer.private_key,
            candidate_id=candidate_id,
            full_name=full_name,
            manifesto=manifesto,
            mine=True,
        )
    except GovernanceError as exc:
        message = str(exc)
        if "already exists" in message:
            return jsonify({"error": "Candidate with this ID already exists"}), HTTPStatus.CONFLICT
        status = HTTPStatus.CONFLICT if "locked" in message else HTTPStatus.BAD_REQUEST
        return jsonify({"error": message}), status

    candidate = _ledger_candidate(node.ledger_state(), candidate_id)
    _audit("candidate_create", f"Created candidate {candidate_id}")
    return jsonify({"candidate": candidate}), HTTPStatus.CREATED


@officer_blueprint.patch("/candidates/<candidate_id>")
@login_required
@roles_required("officer")
def update_candidate(candidate_id: str):
    payload = request.get_json(silent=True) or {}
    full_name = payload.get("full_name")
    manifesto = payload.get("manifesto")
    if full_name is None and manifesto is None:
        return jsonify({"error": "Provide at least one field to update"}), HTTPStatus.BAD_REQUEST

    officer, error = _current_officer_or_error()
    if error is not None:
        return error

    node = get_node()
    state = node.ledger_state()
    if candidate_id not in state.candidates:
        return jsonify({"error": "Candidate not found"}), HTTPStatus.NOT_FOUND

    try:
        get_voting_engine().update_candidate(
            officer.private_key,
            candidate_id,
            full_name=full_name,
            manifesto=manifesto,
            mine=True,
        )
    except GovernanceError as exc:
        message = str(exc)
        status = HTTPStatus.CONFLICT if "locked" in message else HTTPStatus.BAD_REQUEST
        return jsonify({"error": message}), status

    candidate = _ledger_candidate(node.ledger_state(), candidate_id)
    _audit("candidate_update", f"Updated candidate {candidate_id}")
    return jsonify({"candidate": candidate}), HTTPStatus.OK


@officer_blueprint.delete("/candidates/<candidate_id>")
@login_required
@roles_required("officer")
def delete_candidate(candidate_id: str):
    officer, error = _current_officer_or_error()
    if error is not None:
        return error

    node = get_node()
    if candidate_id not in node.ledger_state().candidates:
        return jsonify({"error": "Candidate not found"}), HTTPStatus.NOT_FOUND

    try:
        get_voting_engine().delete_candidate(
            officer.private_key, candidate_id, mine=True
        )
    except GovernanceError as exc:
        message = str(exc)
        status = HTTPStatus.CONFLICT if "locked" in message else HTTPStatus.BAD_REQUEST
        return jsonify({"error": message}), status

    _audit("candidate_delete", f"Deleted candidate {candidate_id}")
    return "", HTTPStatus.NO_CONTENT


@officer_blueprint.get("/logs")
@login_required
@roles_required("officer")
def list_audit_logs():
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        limit = 20
    logs = [
        {
            "id": log.id,
            "actor": log.actor,
            "action": log.action,
            "details": log.details,
            "created_at": log.created_at.isoformat(),
        }
        for log in _database().list_audit_logs(limit=limit)
    ]
    return jsonify({"logs": logs}), HTTPStatus.OK


@officer_blueprint.get("/voters")
@login_required
@roles_required("officer")
def list_voters():
    voters = [_user_to_dict(user) for user in _database().list_users()]
    return jsonify({"voters": voters}), HTTPStatus.OK
