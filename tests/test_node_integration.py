"""In-process multi-node integration tests over real localhost HTTP."""
from __future__ import annotations

import contextlib
import socket
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest
from flask import Flask
from werkzeug.serving import WSGIRequestHandler, make_server

from blockchain.block import mine_block as build_block
from blockchain.chain import Chain, ChainConfig
from blockchain.crypto import generate_private_key, private_key_to_address
from blockchain.node import NodeService
from blockchain.p2p import HttpPeerClient, PeerProtocolError
from blockchain.store import ChainStore
from blockchain.transaction import Transaction
from routes.node_routes import node_blueprint

TOKEN = "integration-network-token"


class _QuietHandler(WSGIRequestHandler):
    def log(self, type, message, *args):  # noqa: A002 - werkzeug signature
        pass


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _config(network_id: str = "integration-net") -> ChainConfig:
    return ChainConfig(
        network_id=network_id,
        initial_difficulty=0,
        retarget_interval=100,
        target_block_time=10.0,
        min_difficulty=0,
        max_difficulty=4,
    )


def _tx(key: str, nonce: int, tx_type: str, payload: dict, ts: float = 100.0):
    return Transaction.create(
        tx_type, private_key=key, nonce=nonce, payload=payload, timestamp=ts
    )


@contextmanager
def _running_node(
    tmp_path: Path,
    name: str,
    *,
    port: int,
    peers: list[str] | tuple[str, ...] = (),
    token: str = TOKEN,
    miner_enabled: bool = False,
    sync_interval: float = 0.1,
    mining_interval: float = 0.02,
    chain_config: ChainConfig | None = None,
    shared_chain: Chain | None = None,
):
    data_dir = tmp_path / name
    if shared_chain is not None:
        ChainStore(data_dir / "chain").initialize(shared_chain)
    url = f"http://127.0.0.1:{port}"
    node = NodeService(
        data_dir,
        chain_config=chain_config or _config(),
        peers=peers,
        network_token=token,
        node_url=url,
        miner_enabled=miner_enabled,
        sync_interval=sync_interval,
        mining_interval=mining_interval,
        peer_timeout=0.5,
    )
    flask_app = Flask(name)
    flask_app.config["NODE"] = node
    flask_app.register_blueprint(node_blueprint)
    server = make_server(
        "127.0.0.1",
        port,
        flask_app,
        threaded=True,
        request_handler=_QuietHandler,
    )
    thread = threading.Thread(
        target=server.serve_forever, name=f"server-{name}", daemon=True
    )
    thread.start()
    holder = {"node": node, "server": server, "thread": thread, "url": url}
    try:
        yield holder
    finally:
        node.stop(timeout=2.0)
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


@contextmanager
def _cluster(
    tmp_path: Path,
    count: int = 3,
    *,
    miner_enabled: list[bool] | None = None,
):
    ports = [_free_port() for _ in range(count)]
    urls = [f"http://127.0.0.1:{port}" for port in ports]
    flags = miner_enabled or [False] * count
    with ExitStack() as stack:
        live = []
        for index in range(count):
            peers = [url for other, url in enumerate(urls) if other != index]
            live.append(
                stack.enter_context(
                    _running_node(
                        tmp_path,
                        f"node{index}",
                        port=ports[index],
                        peers=peers,
                        miner_enabled=flags[index],
                    )
                )
            )
        yield live, urls


def _converge(live: list[dict], rounds: int = 4) -> None:
    for _ in range(rounds):
        for holder in live:
            holder["node"].announce()
        for holder in live:
            holder["node"].sync_once()
    tips = {holder["node"].chain.tip_hash for holder in live}
    assert len(tips) == 1, "nodes did not converge to a shared genesis"


def _wait_for(predicate, *, timeout: float = 6.0, message: str = "condition") -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {message}")


def _genesis_officer_node(live: list[dict]) -> NodeService:
    genesis_tx = live[0]["node"].chain.blocks[0].transactions[0]
    sender = genesis_tx.sender_address
    for holder in live:
        if holder["node"].node_id == sender:
            return holder["node"]
    raise AssertionError("genesis officer not found in cluster")


def test_three_node_cluster_bootstraps_gossips_votes_and_reaches_consensus(
    tmp_path: Path,
) -> None:
    with _cluster(tmp_path, 3) as (live, _urls):
        nodes = [holder["node"] for holder in live]
        assert len({node.node_id for node in nodes}) == 3
        for holder in live:
            assert (tmp_path / f"node{live.index(holder)}" / "node_key.json").is_file()

        # Fresh nodes each have their own genesis; sync converges on one chain.
        assert len({node.chain.tip_hash for node in nodes}) == 3
        _converge(live)
        assert len({node.chain.tip_hash for node in nodes}) == 1
        assert all(node.chain.height == 0 for node in nodes)
        for node in nodes:
            assert len(node.peers.known_node_ids()) == 2

        officer = _genesis_officer_node(live)
        # The genesis sender is an officer; its genesis tx consumed nonce 0.
        tx = _tx(
            officer.private_key,
            1,
            "add_candidate",
            {"candidate_id": "c1", "full_name": "Candidate One"},
            ts=200.0,
        )

        # Submit on node 0: transaction gossips to both peers.
        submitter = nodes[0]
        result = submitter.submit_transaction(tx)
        assert result["accepted"] is True
        for node in nodes:
            assert tx.txid in node.mempool
            assert node.status()["mempool_size"] == 1

        # Duplicate gossip is deduped by txid everywhere.
        duplicate = submitter.submit_transaction(tx)
        assert duplicate["accepted"] is False and duplicate["duplicate"] is True
        for node in nodes:
            assert node.status()["mempool_size"] == 1

        # Mine on node 0; block broadcasts and all nodes converge.
        block = submitter.mine_once(timestamp=201.0)
        assert block is not None and block.height == 1
        assert [tx.txid for tx in block.transactions] == [tx.txid]
        for node in nodes:
            assert node.chain.height == 1
            assert node.chain.tip_hash == block.hash
            assert node.status()["mempool_size"] == 0
            assert "c1" in node.chain.replay_state().candidates
            assert node.chain.replay_state().tallies == {"c1": 0}

        # Persisted stores survive on disk for each node.
        for index, node in enumerate(nodes):
            assert (tmp_path / f"node{index}" / "chain" / "blocks.jsonl").is_file()
            assert node.store.load().tip_hash == block.hash


def test_late_joining_node_syncs_to_tip(tmp_path: Path) -> None:
    with _cluster(tmp_path, 2) as (live, urls):
        nodes = [holder["node"] for holder in live]
        _converge(live)
        officer = _genesis_officer_node(live)

        tx1 = _tx(
            officer.private_key,
            1,
            "add_candidate",
            {"candidate_id": "c1", "full_name": "One"},
            ts=300.0,
        )
        tx2 = _tx(
            officer.private_key,
            2,
            "add_candidate",
            {"candidate_id": "c2", "full_name": "Two"},
            ts=302.0,
        )
        assert nodes[0].submit_transaction(tx1)["accepted"] is True
        assert nodes[0].mine_once(timestamp=301.0) is not None
        assert nodes[0].submit_transaction(tx2)["accepted"] is True
        assert nodes[0].mine_once(timestamp=303.0) is not None
        _converge(live)
        tip_hash = nodes[0].chain.tip_hash
        assert nodes[1].chain.tip_hash == tip_hash
        assert nodes[0].chain.height == 2

        late_port = _free_port()
        with _running_node(
            tmp_path,
            "late",
            port=late_port,
            peers=(urls[0], urls[1]),
        ) as late_holder:
            late = late_holder["node"]
            assert late.chain.height == 0
            assert late.chain.tip_hash != tip_hash
            late.announce()
            summary = late.sync_once()
            assert summary["adopted"] == 1
            assert late.chain.height == 2
            assert late.chain.tip_hash == tip_hash
            assert late.store.load().tip_hash == tip_hash
            assert set(late.chain.replay_state().candidates) == {"c1", "c2"}
            assert late.peers.is_known_peer(nodes[0].node_id)
            assert late.peers.is_known_peer(nodes[1].node_id)


def test_miner_worker_mines_broadcasts_and_stops_cleanly(tmp_path: Path) -> None:
    with _cluster(tmp_path, 3, miner_enabled=[True, False, False]) as (live, _):
        nodes = [holder["node"] for holder in live]
        _converge(live)
        officer = _genesis_officer_node(live)
        miner_node = nodes[0]

        # Start workers only after the cluster shares a genesis. Node 0 runs the
        # miner thread; its sync thread also announces peers periodically.
        miner_node.start()
        assert miner_node.started is True

        tx1 = _tx(
            officer.private_key,
            1,
            "add_candidate",
            {"candidate_id": "c1", "full_name": "One"},
            ts=400.0,
        )
        # Submit on a non-miner node: gossip wakes the miner worker on node 0.
        assert nodes[1].submit_transaction(tx1)["accepted"] is True
        _wait_for(
            lambda: all(node.chain.height == 1 for node in nodes),
            message="miner worker block broadcast",
        )
        block_hash = miner_node.chain.tip_hash
        for node in nodes:
            assert node.chain.tip_hash == block_hash
            assert node.chain.height == 1
            assert node.status()["mempool_size"] == 0
            assert "c1" in node.chain.replay_state().candidates
        assert miner_node.status()["stats"]["mined_blocks"] >= 1

        # Stopping the worker stops further mining but gossip/mempool still works.
        miner_node.stop()
        assert miner_node.started is False
        tx2 = _tx(
            officer.private_key,
            2,
            "add_candidate",
            {"candidate_id": "c2", "full_name": "Two"},
            ts=402.0,
        )
        assert nodes[1].submit_transaction(tx2)["accepted"] is True
        assert tx2.txid in miner_node.mempool
        time.sleep(0.25)
        assert all(node.chain.height == 1 for node in nodes)


def _shared_active_chain():
    miner_key = generate_private_key()
    officer_key = generate_private_key()
    voter1 = generate_private_key()
    voter2 = generate_private_key()
    chain = Chain.genesis(
        _config("fork-http-net"),
        miner_key,
        officers=[private_key_to_address(officer_key)],
        timestamp=10.0,
    )
    setup = [
        _tx(officer_key, 0, "add_candidate", {"candidate_id": "c1", "full_name": "One"}, 11.0),
        _tx(officer_key, 1, "add_candidate", {"candidate_id": "c2", "full_name": "Two"}, 11.0),
        _tx(
            officer_key,
            2,
            "register_voter",
            {"voter_id": "v1", "wallet_address": private_key_to_address(voter1)},
            11.0,
        ),
        _tx(
            officer_key,
            3,
            "register_voter",
            {"voter_id": "v2", "wallet_address": private_key_to_address(voter2)},
            11.0,
        ),
        _tx(officer_key, 4, "election_start", {}, 11.0),
    ]
    chain.mine_block(miner_key, setup, timestamp=11.0)
    return chain, {"officer": officer_key, "voter1": voter1, "voter2": voter2}


def test_http_rejects_invalid_longest_chain_and_unknown_peer(tmp_path: Path) -> None:
    shared_chain, keys = _shared_active_chain()
    honest_port = _free_port()
    attacker_port = _free_port()
    with _running_node(
        tmp_path,
        "honest",
        port=honest_port,
        shared_chain=shared_chain,
        chain_config=shared_chain.config,
    ) as honest, _running_node(
        tmp_path,
        "attacker",
        port=attacker_port,
        shared_chain=shared_chain,
        chain_config=shared_chain.config,
    ) as attacker:
        honest_node = honest["node"]
        attacker_node = attacker["node"]
        original_tip = honest_node.chain.tip_hash
        original_height = honest_node.chain.height

        # Attacker registers as a known peer over HTTP.
        attacker_client = HttpPeerClient(
            honest["url"], node_id=attacker_node.node_id, token=TOKEN, timeout=2.0
        )
        registered = attacker_client.register_peer(attacker_node.node_id, attacker["url"])
        assert registered["node_id"] == honest_node.node_id
        assert honest_node.peers.is_known_peer(attacker_node.node_id)

        # Build a longer fork whose second block contains a duplicate vote
        # (valid PoW/signature/merkle but invalid ledger transition).
        vote1 = _tx(
            keys["voter1"], 0, "vote", {"candidate_id": "c1", "election_id": "default"}, 20.0
        )
        assert attacker_node.submit_transaction(vote1, broadcast=False)["accepted"] is True
        block1 = attacker_node.mine_once(broadcast=False, timestamp=20.0)
        assert block1 is not None
        duplicate_vote = _tx(
            keys["voter1"], 1, "vote", {"candidate_id": "c2", "election_id": "default"}, 21.0
        )
        bad_block = build_block(
            height=block1.height + 1,
            previous_hash=block1.hash,
            transactions=[duplicate_vote],
            difficulty=attacker_node.chain.next_difficulty,
            miner_private_key=attacker_node.private_key,
            timestamp=21.0,
        )
        candidate_blocks = [
            block.to_dict() for block in attacker_node.chain.blocks
        ] + [bad_block.to_dict()]
        assert len(candidate_blocks) > original_height + 1

        with pytest.raises(PeerProtocolError) as known_error:
            attacker_client.submit_blocks(candidate_blocks)
        assert known_error.value.status == 400
        assert honest_node.chain.tip_hash == original_tip
        assert honest_node.chain.height == original_height

        # An authenticated node that never registered as a peer is rejected
        # before any block parsing, even if it sends the same valid-format data.
        stranger_id = "f" * 64
        stranger_client = HttpPeerClient(
            honest["url"], node_id=stranger_id, token=TOKEN, timeout=2.0
        )
        with pytest.raises(PeerProtocolError) as unknown_error:
            stranger_client.submit_block(bad_block.to_dict())
        assert unknown_error.value.status == 403
        assert honest_node.chain.tip_hash == original_tip
