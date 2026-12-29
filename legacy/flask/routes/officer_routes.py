"""Officer portal routes."""
from __future__ import annotations

import sqlite3
from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, url_for

from auth import AuthSession
from auth.decorators import login_required, roles_required

officer_blueprint = Blueprint("officer", __name__, url_prefix="/officer")


def _verify_credentials(username: str, password: str) -> bool:
    config = current_app.config
    return (
        username == config.get("OFFICER_USERNAME")
        and password == config.get("OFFICER_PASSWORD")
    )


def _database():
    return current_app.config["DATABASE_MANAGER"]


def _candidate_to_dict(candidate) -> dict:
    return {
        "id": candidate.id,
        "candidate_id": candidate.candidate_id,
        "full_name": candidate.full_name,
        "manifesto": candidate.manifesto,
        "created_at": candidate.created_at.isoformat(),
        "updated_at": candidate.updated_at.isoformat(),
    }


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


def _election_state_to_dict(state) -> dict:
    return {"status": state.status, "updated_at": state.updated_at.isoformat()}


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

    AuthSession.login(username, roles=["officer"])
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
    blockchain = current_app.config["BLOCKCHAIN"]
    database_manager = _database()

    total_registered = database_manager.count_users()
    total_votes = sum(len(block.transactions) for block in blockchain.chain[1:])
    pending = len(blockchain.pending_transactions)

    return (
        jsonify(
            {
                "total_registered_voters": total_registered,
                "total_votes_cast": total_votes,
                "pending_transactions": pending,
                "blockchain_valid": blockchain.is_chain_valid(),
            }
        ),
        HTTPStatus.OK,
    )


@officer_blueprint.post("/election/control")
@login_required
@roles_required("officer")
def election_control():
    payload = request.get_json(silent=True) or {}
    action = payload.get("action")
    if action not in {"start", "pause", "end", "declare"}:
        return jsonify({"error": "Invalid action"}), HTTPStatus.BAD_REQUEST

    mapping = {
        "start": "in_progress",
        "pause": "paused",
        "end": "ended",
        "declare": "results_declared",
    }
    new_status = mapping[action]
    state = _database().set_election_state(new_status)
    _audit("election_state_change", f"Set election status to {new_status}")
    return (
        jsonify(
            {
                "message": f"Election status updated to {new_status}",
                "state": _election_state_to_dict(state),
            }
        ),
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

    voting_engine = current_app.config["VOTING_ENGINE"]
    block_index = voting_engine.mine_pending_transactions(minimum_transactions=minimum_int)
    mined = block_index is not None

    blockchain = voting_engine.blockchain
    response = {
        "mined": mined,
        "block_index": block_index,
        "pending_transactions": len(blockchain.pending_transactions),
    }

    status = HTTPStatus.CREATED if mined else HTTPStatus.ACCEPTED
    detail = f"Mined block #{block_index}" if mined else "No block mined"
    _audit("mine_pending", detail)
    return jsonify(response), status


@officer_blueprint.get("/election/state")
@login_required
@roles_required("officer")
def get_election_state():
    state = _database().get_election_state()
    return jsonify(_election_state_to_dict(state)), HTTPStatus.OK


@officer_blueprint.get("/candidates")
@login_required
@roles_required("officer")
def list_candidates():
    candidates = [_candidate_to_dict(candidate) for candidate in _database().list_candidates()]
    return jsonify({"candidates": candidates}), HTTPStatus.OK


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
    db = _database()
    try:
        candidate = db.add_candidate(candidate_id=candidate_id, full_name=full_name, manifesto=manifesto)
    except sqlite3.IntegrityError:
        return jsonify({"error": "Candidate with this ID already exists"}), HTTPStatus.CONFLICT
    _audit("candidate_create", f"Created candidate {candidate_id}")
    return jsonify({"candidate": _candidate_to_dict(candidate)}), HTTPStatus.CREATED


@officer_blueprint.patch("/candidates/<candidate_id>")
@login_required
@roles_required("officer")
def update_candidate(candidate_id: str):
    payload = request.get_json(silent=True) or {}
    full_name = payload.get("full_name")
    manifesto = payload.get("manifesto")
    if full_name is None and manifesto is None:
        return jsonify({"error": "Provide at least one field to update"}), HTTPStatus.BAD_REQUEST

    candidate = _database().update_candidate(candidate_id, full_name=full_name, manifesto=manifesto)
    if candidate is None:
        return jsonify({"error": "Candidate not found"}), HTTPStatus.NOT_FOUND
    _audit("candidate_update", f"Updated candidate {candidate_id}")
    return jsonify({"candidate": _candidate_to_dict(candidate)}), HTTPStatus.OK


@officer_blueprint.delete("/candidates/<candidate_id>")
@login_required
@roles_required("officer")
def delete_candidate(candidate_id: str):
    candidate = _database().get_candidate(candidate_id)
    if candidate is None:
        return jsonify({"error": "Candidate not found"}), HTTPStatus.NOT_FOUND
    _database().delete_candidate(candidate_id)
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
