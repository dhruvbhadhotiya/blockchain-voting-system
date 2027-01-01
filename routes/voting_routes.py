"""Voting-related Flask routes backed by the on-chain ledger (Phase 3)."""
from __future__ import annotations

from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, render_template, request, redirect, url_for

from auth import AuthSession
from auth.decorators import login_required, roles_required
from blockchain.serialization import serialize_transaction
from voting_engine import VoteError

from .portal import candidates_from_state, get_node, get_voting_engine

voting_blueprint = Blueprint("voting", __name__, url_prefix="/voting")


@voting_blueprint.get("/portal")
def render_voting_portal():
    if "voter" not in AuthSession.current_roles():
        return redirect(url_for("registration.render_login_form"))
    return render_template("voting.html")


@voting_blueprint.get("/session")
def session_info():
    user = AuthSession.current_user()
    if not user:
        return jsonify({"authenticated": False}), 200
    return jsonify({"authenticated": True, "user": user, "roles": AuthSession.current_roles()}), 200


@voting_blueprint.get("/pending")
@roles_required("voter")
def pending_transactions():
    node = get_node()
    transactions = [serialize_transaction(tx) for tx in node.pending_transactions()]
    return jsonify({"pending_transactions": transactions}), HTTPStatus.OK


@voting_blueprint.get("/candidates")
def get_candidates():
    """Get list of candidates from committed ledger state."""
    state = get_node().ledger_state()
    candidates_list = [
        {
            "candidate_id": candidate["candidate_id"],
            "full_name": candidate["full_name"],
            "manifesto": candidate["manifesto"],
        }
        for candidate in candidates_from_state(state)
    ]
    return jsonify({"candidates": candidates_list}), HTTPStatus.OK


@voting_blueprint.post("/transactions")
@login_required
@roles_required("voter")
def submit_vote():
    """Validate, sign, and submit a vote transaction to the mempool."""
    payload = request.get_json(silent=True) or {}

    raw_candidate = payload.get("candidate_id", "")
    candidate_id = raw_candidate.strip() if isinstance(raw_candidate, str) else ""

    if not candidate_id:
        return jsonify({"error": "Candidate ID is required"}), HTTPStatus.BAD_REQUEST

    user_id = AuthSession.current_user()

    if not user_id:
        return jsonify({"error": "Authentication required"}), HTTPStatus.UNAUTHORIZED

    voting_engine = get_voting_engine()
    node = get_node()

    state = node.ledger_state()
    if candidate_id not in state.candidates:
        return jsonify({"error": "Invalid candidate ID"}), HTTPStatus.BAD_REQUEST

    try:
        result = voting_engine.submit_vote(user_id, candidate_id)
        pending_count = len(node.pending_transactions())

        return jsonify({
            "message": "Vote submitted successfully",
            "status": result.status,
            "txid": result.txid,
            "transaction": serialize_transaction(result.transaction),
            "pending_count": pending_count,
            "mined": result.mined,
            "block_index": result.block_index,
        }), HTTPStatus.ACCEPTED

    except VoteError as e:
        current_app.logger.warning(f"Vote error for user {user_id}: {e}")
        return jsonify({"error": str(e)}), HTTPStatus.CONFLICT
    except Exception as e:
        current_app.logger.error(f"Vote submission error: {e}")
        return jsonify({"error": "Failed to submit vote"}), HTTPStatus.INTERNAL_SERVER_ERROR


@voting_blueprint.get("/transactions/<txid>")
@login_required
@roles_required("voter")
def vote_transaction_status(txid: str):
    """Report mempool/block inclusion status for a submitted vote txid."""
    status = get_voting_engine().transaction_status(txid)
    return jsonify(status), HTTPStatus.OK
