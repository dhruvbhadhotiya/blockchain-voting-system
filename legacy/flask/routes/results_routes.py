"""Results-related Flask routes."""
from __future__ import annotations

from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, render_template

results_blueprint = Blueprint("results", __name__, url_prefix="/results")


def _tally_votes(blockchain) -> tuple[int, dict[str, int]]:
    tallies: dict[str, int] = {}
    total = 0
    for block in blockchain.chain[1:]:  # skip genesis block
        for transaction in block.transactions:
            candidate_id = transaction.candidate_id
            tallies[candidate_id] = tallies.get(candidate_id, 0) + 1
            total += 1
    return total, tallies


@results_blueprint.get("/dashboard")
def render_results_page():
    return render_template("results.html")


@results_blueprint.get("/summary")
def get_results_summary():
    blockchain = current_app.config["BLOCKCHAIN"]
    database_manager = current_app.config["DATABASE_MANAGER"]

    total_votes, tallies = _tally_votes(blockchain)
    pending = len(blockchain.pending_transactions)
    registered = database_manager.count_users()
    turnout = (total_votes / registered * 100) if registered else 0.0

    candidates = database_manager.list_candidates()
    results: dict[str, int] = {candidate.candidate_id: tallies.get(candidate.candidate_id, 0) for candidate in candidates}
    for candidate_id, count in tallies.items():
        results.setdefault(candidate_id, count)

    # Enhanced analytics
    analytics = calculate_voting_analytics(blockchain)

    return (
        jsonify(
            {
                "total_registered_voters": registered,
                "total_votes_cast": total_votes,
                "pending_transactions": pending,
                "turnout_percentage": round(turnout, 2),
                "results": results,
                "blockchain_valid": blockchain.is_chain_valid(),
                # New analytics data
                "peak_voting_hour": analytics.get("peak_hour"),
                "avg_block_time": analytics.get("avg_block_time"),
                "voting_timeline": analytics.get("timeline", []),
            }
        ),
        HTTPStatus.OK,
    )

def calculate_voting_analytics(blockchain):
    """Calculate enhanced voting analytics from blockchain data."""
    if len(blockchain.chain) <= 1:
        return {"peak_hour": None, "avg_block_time": None, "timeline": []}
    
    # Calculate peak voting hour
    hourly_votes = {}
    timeline_data = []
    cumulative_votes = 0
    
    # Skip genesis block
    voting_blocks = blockchain.chain[1:]
    
    for block in voting_blocks:
        block_time = block.timestamp
        hour = int((block_time % (24 * 3600)) // 3600)  # Hour of day
        votes_in_block = len(block.transactions)
        
        hourly_votes[hour] = hourly_votes.get(hour, 0) + votes_in_block
        cumulative_votes += votes_in_block
        
        timeline_data.append({
            "timestamp": block_time * 1000,  # JavaScript timestamp
            "cumulative_votes": cumulative_votes,
            "block_index": block.index
        })
    
    # Find peak hour
    peak_hour = None
    if hourly_votes:
        peak_hour_num = max(hourly_votes.keys(), key=lambda h: hourly_votes[h])
        peak_hour = f"{peak_hour_num:02d}:00"
    
    # Calculate average block time
    avg_block_time = None
    if len(voting_blocks) > 1:
        time_diffs = []
        for i in range(1, len(voting_blocks)):
            diff = voting_blocks[i].timestamp - voting_blocks[i-1].timestamp
            time_diffs.append(diff / 60)  # Convert to minutes
        avg_block_time = round(sum(time_diffs) / len(time_diffs), 1)
    
    return {
        "peak_hour": peak_hour,
        "avg_block_time": avg_block_time,
        "timeline": timeline_data[-50:],  # Last 50 data points for performance
    }

@results_blueprint.get("/trend")
def get_voting_trend():
    """Get voting trend data for the last 10 blocks."""
    blockchain = current_app.config["BLOCKCHAIN"]
    
    # Get last 10 blocks with transactions
    recent_blocks = []
    for block in reversed(blockchain.chain[-11:]):  # Last 11 to skip genesis if needed
        if block.index == 0:  # Skip genesis block
            continue
            
        vote_counts = {}
        for transaction in block.transactions:
            # Handle both dictionary and Transaction object formats
            if hasattr(transaction, 'candidate_id'):
                # Transaction object
                candidate = transaction.candidate_id
            elif isinstance(transaction, dict):
                # Dictionary format
                candidate = transaction.get('candidate_id', 'Unknown')
            else:
                # Fallback
                candidate = 'Unknown'
            
            vote_counts[candidate] = vote_counts.get(candidate, 0) + 1
        
        recent_blocks.append({
            'index': block.index,
            'timestamp': block.timestamp,
            'vote_counts': vote_counts,
            'total_votes': len(block.transactions)
        })
    
    return jsonify({
        'blocks': list(reversed(recent_blocks[-10:])),  # Most recent 10
        'message': 'Voting trend data retrieved successfully'
    }), HTTPStatus.OK
