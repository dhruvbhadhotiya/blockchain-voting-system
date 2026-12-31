"""Results-related Flask routes computed from the on-chain ledger (Phase 3)."""
from __future__ import annotations

from http import HTTPStatus
from typing import Any, Iterable

from flask import Blueprint, jsonify, render_template

from .portal import get_node

results_blueprint = Blueprint("results", __name__, url_prefix="/results")


def _blocks_from(source: Any) -> list[Any]:
    """Accept a NodeService, Chain, or iterable of blocks."""
    if hasattr(source, "chain"):
        blocks = source.chain
        return list(getattr(blocks, "blocks", blocks))
    if hasattr(source, "blocks"):
        return list(source.blocks)
    return list(source)


def _vote_counts(block: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for transaction in block.transactions:
        if getattr(transaction, "type", None) != "vote":
            continue
        payload = getattr(transaction, "payload", {}) or {}
        candidate_id = payload.get("candidate_id", "Unknown")
        counts[candidate_id] = counts.get(candidate_id, 0) + 1
    return counts


@results_blueprint.get("/dashboard")
def render_results_page():
    return render_template("results.html")


@results_blueprint.get("/summary")
def get_results_summary():
    node = get_node()
    state = node.ledger_state()

    total_votes = state.total_votes
    tallies = dict(state.tallies)
    pending = len(node.pending_transactions())
    registered = len(state.voters)
    turnout = (total_votes / registered * 100) if registered else 0.0

    results: dict[str, int] = {
        candidate_id: tallies.get(candidate_id, 0)
        for candidate_id in state.candidates
    }
    for candidate_id, count in tallies.items():
        results.setdefault(candidate_id, count)

    analytics = calculate_voting_analytics(node.chain.blocks)

    return (
        jsonify(
            {
                "election_id": state.election_id,
                "election_status": state.election_status,
                "total_registered_voters": registered,
                "total_votes_cast": total_votes,
                "pending_transactions": pending,
                "turnout_percentage": round(turnout, 2),
                "results": results,
                "blockchain_valid": node.is_chain_valid(),
                "peak_voting_hour": analytics.get("peak_hour"),
                "avg_block_time": analytics.get("avg_block_time"),
                "voting_timeline": analytics.get("timeline", []),
            }
        ),
        HTTPStatus.OK,
    )


def calculate_voting_analytics(source: Any) -> dict[str, Any]:
    """Calculate voting analytics from the committed chain's vote transactions."""
    blocks = _blocks_from(source)
    if len(blocks) <= 1:
        return {"peak_hour": None, "avg_block_time": None, "timeline": []}

    hourly_votes: dict[int, int] = {}
    timeline_data: list[dict[str, Any]] = []
    cumulative_votes = 0
    voting_blocks = blocks[1:]  # skip genesis block

    for block in voting_blocks:
        block_time = float(block.timestamp)
        hour = int((block_time % (24 * 3600)) // 3600)
        votes_in_block = sum(_vote_counts(block).values())
        hourly_votes[hour] = hourly_votes.get(hour, 0) + votes_in_block
        cumulative_votes += votes_in_block
        timeline_data.append(
            {
                "timestamp": block_time * 1000,
                "cumulative_votes": cumulative_votes,
                "block_index": block.height,
            }
        )

    peak_hour = None
    if hourly_votes:
        peak_hour_num = max(hourly_votes.keys(), key=lambda h: hourly_votes[h])
        peak_hour = f"{peak_hour_num:02d}:00"

    avg_block_time = None
    if len(voting_blocks) > 1:
        time_diffs = [
            (voting_blocks[i].timestamp - voting_blocks[i - 1].timestamp) / 60
            for i in range(1, len(voting_blocks))
        ]
        avg_block_time = round(sum(time_diffs) / len(time_diffs), 1)

    return {
        "peak_hour": peak_hour,
        "avg_block_time": avg_block_time,
        "timeline": timeline_data[-50:],
    }


@results_blueprint.get("/trend")
def get_voting_trend():
    """Get voting trend data for the last 10 blocks."""
    node = get_node()
    recent_blocks = []
    for block in reversed(node.chain.blocks[-11:]):
        if block.height == 0:
            continue
        vote_counts = _vote_counts(block)
        recent_blocks.append(
            {
                "index": block.height,
                "timestamp": block.timestamp,
                "vote_counts": vote_counts,
                "total_votes": sum(vote_counts.values()),
            }
        )

    return jsonify({
        "blocks": list(reversed(recent_blocks[-10:])),
        "message": "Voting trend data retrieved successfully",
    }), HTTPStatus.OK
