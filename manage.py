"""Management CLI for the blockchain voting system.

Phase 3 adds ``rebuild-index`` so SQLite can be treated as a rebuildable cache
and lookup index: the chain remains the source of truth for election state.
"""
from __future__ import annotations

import argparse
import json
from typing import Sequence

from blockchain.node import NodeService
from config import load_settings
from database import DatabaseManager


def rebuild_index(settings=None) -> dict[str, object]:
    """Rebuild the SQLite candidate/election cache from the committed chain."""
    settings = settings or load_settings()
    database = DatabaseManager(settings.database_path)
    node = NodeService.from_settings(settings)
    return database.rebuild_chain_cache(node.ledger_state())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="manage.py",
        description="Blockchain voting system management commands",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    rebuild = subcommands.add_parser(
        "rebuild-index",
        help="Rebuild the SQLite candidate/election cache from the chain",
    )
    rebuild.add_argument(
        "--json",
        action="store_true",
        help="Print the rebuild summary as JSON",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "rebuild-index":
        summary = rebuild_index()
        if args.json:
            print(json.dumps(summary, sort_keys=True, default=str))
        else:
            print(
                "Rebuilt SQLite index from chain: "
                f"{summary['candidates']} candidates, "
                f"{summary['voters']} voters, "
                f"election status {summary['election_status']}"
            )
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
