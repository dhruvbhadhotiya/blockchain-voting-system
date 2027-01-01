"""Management CLI for the blockchain voting system.

Commands:
- ``init``: initialise the chain, node key, SQLite database and derived cache.
- ``node-key``: show (or create) the node's validator identity.
- ``mine``: mine pending mempool transactions into a block.
- ``validate``: run full chain + ledger validation.
- ``peers``: show configured peers and gossip health.
- ``rebuild-index``: rebuild SQLite candidate/election cache from the chain.
- ``simulate-fork``: run a safe, temporary fork/reorg demonstration.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any, Sequence

from blockchain.chain import Chain, ChainConfig, ChainError, validate_chain
from blockchain.crypto import generate_private_key
from blockchain.node import NodeService
from blockchain.p2p import NODE_KEY_FILENAME, load_or_create_node_key
from blockchain.store import ChainStore
from config import Settings, load_settings
from database import DatabaseManager
from voting_engine import VotingEngine


def rebuild_index(settings: Settings | None = None) -> dict[str, object]:
    """Rebuild the SQLite candidate/election cache from the committed chain."""
    settings = settings or load_settings()
    database = DatabaseManager(settings.database_path)
    node = NodeService.from_settings(settings)
    return database.rebuild_chain_cache(node.ledger_state())


def init_storage(settings: Settings | None = None) -> dict[str, object]:
    """Initialise node data directory, genesis chain, node key and SQLite cache."""
    settings = settings or load_settings()
    chain_dir = settings.node_data_dir / "chain"
    chain_existed = (
        (chain_dir / "chain_meta.json").is_file()
        and (chain_dir / "blocks.jsonl").is_file()
    )
    database = DatabaseManager(settings.database_path)
    node = NodeService.from_settings(settings)
    cache = database.rebuild_chain_cache(node.ledger_state())
    return {
        "initialized": True,
        "created_chain": not chain_existed,
        "database_path": str(settings.database_path),
        "node_data_dir": str(settings.node_data_dir),
        "node_key_path": str(node.key_path),
        "node_id": node.node_id,
        "network_id": node.chain.config.network_id,
        "height": node.chain.height,
        "tip_hash": node.chain.tip_hash,
        "cumulative_work": node.chain.cumulative_work,
        "difficulty": node.chain.tip.difficulty,
        "next_difficulty": node.chain.next_difficulty,
        **cache,
    }


def node_key_info(settings: Settings | None = None) -> dict[str, object]:
    """Load or create the node validator key and return public identity fields."""
    settings = settings or load_settings()
    key_path = settings.node_data_dir / NODE_KEY_FILENAME
    existed = key_path.is_file()
    identity = load_or_create_node_key(key_path)
    return {
        "node_id": identity.address,
        "public_key": identity.public_key,
        "key_path": str(key_path),
        "created": not existed,
    }


def mine_pending(
    settings: Settings | None = None, *, minimum_transactions: int = 1
) -> dict[str, object]:
    """Mine pending transactions using the same path as the officer dashboard."""
    if minimum_transactions < 1:
        raise ValueError("minimum_transactions must be a positive integer")
    settings = settings or load_settings()
    database = DatabaseManager(settings.database_path)
    node = NodeService.from_settings(settings)
    pending_before = len(node.pending_transactions())
    engine = VotingEngine(node, database)
    block_index = engine.mine_pending_transactions(
        minimum_transactions=minimum_transactions
    )
    mined = block_index is not None
    block = node.chain.tip if mined else None
    return {
        "mined": mined,
        "block_index": block_index,
        "block_hash": block.hash if block is not None else None,
        "transaction_count": len(block.transactions) if block is not None else 0,
        "pending_before": pending_before,
        "pending_after": len(node.pending_transactions()),
        "height": node.chain.height,
        "tip_hash": node.chain.tip_hash,
        "cumulative_work": node.chain.cumulative_work,
    }


def validate_storage(settings: Settings | None = None) -> dict[str, object]:
    """Run full validation of the persisted chain (structure + ledger rules)."""
    settings = settings or load_settings()
    node = NodeService.from_settings(settings)
    blocks = list(node.chain.blocks)
    valid = True
    error: str | None = None
    try:
        validate_chain(blocks, node.chain.config, full=True)
    except ChainError as exc:
        valid = False
        error = str(exc)
    return {
        "valid": valid,
        "error": error,
        "total_blocks": len(blocks),
        "verified_blocks": len(blocks) if valid else 0,
        "height": node.chain.height,
        "tip_hash": node.chain.tip_hash,
        "cumulative_work": node.chain.cumulative_work,
        "difficulty": node.chain.tip.difficulty,
        "next_difficulty": node.chain.next_difficulty,
        "network_id": node.chain.config.network_id,
    }


def peers_status(settings: Settings | None = None) -> dict[str, object]:
    """Return configured peers, known node IDs and current health details."""
    settings = settings or load_settings()
    node = NodeService.from_settings(settings)
    payload = node.peers_payload()
    payload["peer_count"] = len(payload.get("peers", []))
    payload["network_id"] = node.chain.config.network_id
    return payload


def simulate_fork() -> dict[str, object]:
    """Simulate two competing forks in a temp store and verify heavy-chain reorg.

    This never touches the configured production data directory. A node is
    seeded with a shorter fork (one block) and then asked to adopt a valid,
    heavier fork (two blocks) that shares the same genesis block.
    """
    config = ChainConfig(
        network_id="simulate-fork",
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )
    miner_key = generate_private_key()
    genesis_ts = 1_700_000_000.0

    base = Chain.genesis(config, miner_key, timestamp=genesis_ts)
    genesis = base.blocks[0]

    fork_a = Chain([genesis], config, validate=False)
    fork_a.mine_block(miner_key, (), timestamp=genesis_ts + 10.0)

    fork_b = Chain([genesis], config, validate=False)
    fork_b.mine_block(miner_key, (), timestamp=genesis_ts + 11.0)
    fork_b.mine_block(miner_key, (), timestamp=genesis_ts + 12.0)

    with tempfile.TemporaryDirectory(prefix="voting-fork-") as temp_dir:
        data_dir = Path(temp_dir) / "node"
        ChainStore(data_dir / "chain").initialize(fork_a)
        node = NodeService(
            data_dir,
            chain_config=config,
            network_token="simulate-fork-token",
        )
        before = {
            "height": node.chain.height,
            "tip_hash": node.chain.tip_hash,
            "cumulative_work": node.chain.cumulative_work,
            "blocks": [block.hash for block in node.chain.blocks],
        }
        result = node.adopt_chain_blocks(
            list(fork_b.blocks), source="simulated-peer"
        )
        after = {
            "height": node.chain.height,
            "tip_hash": node.chain.tip_hash,
            "cumulative_work": node.chain.cumulative_work,
            "blocks": [block.hash for block in node.chain.blocks],
        }

    return {
        "genesis_hash": genesis.hash,
        "fork_a": {
            "height": fork_a.height,
            "tip_hash": fork_a.tip_hash,
            "cumulative_work": fork_a.cumulative_work,
        },
        "fork_b": {
            "height": fork_b.height,
            "tip_hash": fork_b.tip_hash,
            "cumulative_work": fork_b.cumulative_work,
        },
        "reorg_accepted": bool(result.get("accepted") and result.get("reorg")),
        "common_ancestor_height": result.get("common_ancestor_height"),
        "result": result,
        "before": before,
        "after": after,
    }


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="manage.py",
        description="Blockchain voting system management commands",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    init = subcommands.add_parser(
        "init",
        help="Initialise node storage, genesis chain, node key and SQLite cache",
    )
    init.add_argument("--json", action="store_true", help="Print the summary as JSON")

    node_key = subcommands.add_parser(
        "node-key",
        help="Create (if needed) and display the node validator identity",
    )
    node_key.add_argument("--json", action="store_true", help="Print identity as JSON")

    mine = subcommands.add_parser(
        "mine",
        help="Mine currently pending transactions into a block",
    )
    mine.add_argument(
        "--minimum-transactions",
        type=int,
        default=1,
        help="Only mine when at least this many transactions are pending (default: 1)",
    )
    mine.add_argument("--json", action="store_true", help="Print mining result as JSON")

    validate = subcommands.add_parser(
        "validate",
        help="Validate the persisted chain and ledger state",
    )
    validate.add_argument("--json", action="store_true", help="Print report as JSON")

    peers = subcommands.add_parser(
        "peers",
        help="Show configured peers and latest gossip health",
    )
    peers.add_argument("--json", action="store_true", help="Print peer status as JSON")

    rebuild = subcommands.add_parser(
        "rebuild-index",
        help="Rebuild the SQLite candidate/election cache from the chain",
    )
    rebuild.add_argument(
        "--json",
        action="store_true",
        help="Print the rebuild summary as JSON",
    )

    simulate = subcommands.add_parser(
        "simulate-fork",
        help="Run a temporary fork/reorg demonstration (does not touch real data)",
    )
    simulate.add_argument("--json", action="store_true", help="Print simulation as JSON")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "init":
        summary = init_storage()
        if args.json:
            _print_json(summary)
        else:
            state = "created" if summary["created_chain"] else "loaded"
            print(
                f"Initialised storage ({state} chain): node {summary['node_id']}, "
                f"height {summary['height']}, tip {summary['tip_hash']}, "
                f"{summary['candidates']} candidates, {summary['voters']} voters, "
                f"election status {summary['election_status']}"
            )
        return 0

    if args.command == "node-key":
        info = node_key_info()
        if args.json:
            _print_json(info)
        else:
            state = "created" if info["created"] else "loaded"
            print(
                f"Node key {state}: node_id {info['node_id']}\n"
                f"Public key: {info['public_key']}\n"
                f"Key file: {info['key_path']}"
            )
        return 0

    if args.command == "mine":
        result = mine_pending(minimum_transactions=args.minimum_transactions)
        if args.json:
            _print_json(result)
        elif result["mined"]:
            print(
                f"Mined block #{result['block_index']} with "
                f"{result['transaction_count']} transaction(s): {result['block_hash']}\n"
                f"Pending transactions: {result['pending_after']}"
            )
        else:
            print(
                "No block mined: "
                f"{result['pending_before']} pending transaction(s), "
                f"minimum required {args.minimum_transactions}"
            )
        return 0

    if args.command == "validate":
        report = validate_storage()
        if args.json:
            _print_json(report)
        elif report["valid"]:
            print(
                f"Chain valid: {report['total_blocks']} blocks, height {report['height']}, "
                f"tip {report['tip_hash']}, cumulative work {report['cumulative_work']}"
            )
        else:
            print(f"Chain INVALID: {report['error']}")
        return 0 if report["valid"] else 1

    if args.command == "peers":
        payload = peers_status()
        if args.json:
            _print_json(payload)
        else:
            print(
                f"Node {payload['node_id']} ({payload.get('node_url') or 'no node URL'}): "
                f"{payload['peer_count']} configured peer(s)"
            )
            records = payload.get("peers", [])
            if not records:
                print("  No peers configured (single-node mode).")
            for peer in records:
                health = (
                    "degraded"
                    if peer.get("consecutive_failures", 0) > 0
                    else ("healthy" if peer.get("last_success_at") else "unseen")
                )
                print(
                    f"  - {peer.get('url')} [{health}] node_id={peer.get('node_id') or '—'} "
                    f"failures={peer.get('consecutive_failures', 0)} "
                    f"last_error={peer.get('last_error') or '—'}"
                )
        return 0

    if args.command == "rebuild-index":
        summary = rebuild_index()
        if args.json:
            _print_json(summary)
        else:
            print(
                "Rebuilt SQLite index from chain: "
                f"{summary['candidates']} candidates, "
                f"{summary['voters']} voters, "
                f"election status {summary['election_status']}"
            )
        return 0

    if args.command == "simulate-fork":
        report = simulate_fork()
        if args.json:
            _print_json(report)
        else:
            outcome = "accepted" if report["reorg_accepted"] else "rejected"
            print(
                f"Fork A: height {report['fork_a']['height']} "
                f"(work {report['fork_a']['cumulative_work']}, tip {report['fork_a']['tip_hash']})\n"
                f"Fork B: height {report['fork_b']['height']} "
                f"(work {report['fork_b']['cumulative_work']}, tip {report['fork_b']['tip_hash']})\n"
                f"Heavier valid chain reorg {outcome}: "
                f"height {report['after']['height']}, tip {report['after']['tip_hash']}, "
                f"cumulative work {report['after']['cumulative_work']}"
            )
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
