"""Voting-related Flask routes."""
from __future__ import annotations

from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, render_template, request, redirect, url_for

from auth import AuthSession
from auth.decorators import login_required, roles_required
from voting_engine import VoteError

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
    blockchain = current_app.config["BLOCKCHAIN"]
    transactions = [txn.to_dict() for txn in blockchain.pending_transactions]
    return jsonify({"pending_transactions": transactions}), HTTPStatus.OK


@voting_blueprint.get("/candidates")
def get_candidates():
    """Get list of available candidates for voting."""
    database_manager = current_app.config["DATABASE_MANAGER"]
    candidates = database_manager.list_candidates()
    
    candidates_list = [{
        "candidate_id": c.candidate_id,
        "full_name": c.full_name,
        "manifesto": c.manifesto
    } for c in candidates]
    
    return jsonify({"candidates": candidates_list}), HTTPStatus.OK


@voting_blueprint.post("/transactions")
@login_required
@roles_required("voter")
def submit_vote():
    """Submit a vote with validation."""
    payload = request.get_json(silent=True) or {}
    
    candidate_id = payload.get('candidate_id', '').strip()
    
    if not candidate_id:
        return jsonify({"error": "Candidate ID is required"}), HTTPStatus.BAD_REQUEST
    
    user_id = AuthSession.current_user()
    
    if not user_id:
        return jsonify({"error": "Authentication required"}), HTTPStatus.UNAUTHORIZED

    voting_engine = current_app.config["VOTING_ENGINE"]
    database_manager = current_app.config["DATABASE_MANAGER"]
    blockchain = current_app.config["BLOCKCHAIN"]

    try:
        # Verify candidate exists
        candidate = database_manager.get_candidate(candidate_id)
        if not candidate:
            return jsonify({"error": "Invalid candidate ID"}), HTTPStatus.BAD_REQUEST
        
        # Submit the vote
        result = voting_engine.submit_vote(user_id, candidate_id)
        
        # Get updated pending count
        pending_count = len(blockchain.pending_transactions)
        
        return jsonify({
            "message": "Vote submitted successfully",
            "status": result.status,
            "transaction": result.transaction.to_dict(),
            "pending_count": pending_count,
            "mined": result.mined,
            "block_index": result.block_index
        }), HTTPStatus.ACCEPTED

    except VoteError as e:
        current_app.logger.warning(f"Vote error for user {user_id}: {e}")
        return jsonify({"error": str(e)}), HTTPStatus.CONFLICT
    except Exception as e:
        current_app.logger.error(f"Vote submission error: {e}")
        return jsonify({"error": "Failed to submit vote"}), HTTPStatus.INTERNAL_SERVER_ERROR
