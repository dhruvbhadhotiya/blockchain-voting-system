# Public REST API (Phase 4)

The public API is read-only, unauthenticated JSON served by the Flask node at
`/api/*`. Every response is derived from the node's committed chain and mempool
(`NodeService`), so the explorer, CLI and external audit tools all observe the
same ledger state.

Base URL example: `http://127.0.0.1:5000`

Internal peer-to-peer endpoints live under `/node/*` and require HMAC node
authentication; they are not part of this public API. See
[`ARCHITECTURE.md`](../ARCHITECTURE.md#internal-node-api-routesnode_routesp) for
the P2P protocol.

## Endpoint summary

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/status` | Node identity, height, tip, cumulative work, difficulty, mempool size, peer count, miner/running flags, config, stats, chain validity |
| `GET` | `/api/blocks?from=0&limit=100` | Serialized blocks in height order with per-block and cumulative work |
| `GET` | `/api/blocks/<height-or-hash>` | One block by non-negative height or 64-character block hash |
| `GET` | `/api/tx/<txid>` | Transaction lookup with `pending`/`mined` status and containing block |
| `GET` | `/api/tx/<txid>/proof` | Merkle inclusion proof for a mined transaction |
| `GET` | `/api/mempool` | Pending transactions waiting for the next block |
| `GET` | `/api/peers` | Configured peers, known node IDs and peer health records |
| `GET` | `/api/validate` | Full chain + ledger validation report |

## `GET /api/status`

Returns `200 OK` with the node status payload. `chain_valid` is computed with
full chain and ledger validation; `block_count` includes the genesis block.

```json
{
  "node_id": "64-hex-address",
  "node_url": "http://127.0.0.1:5000",
  "network_id": "voting-network",
  "height": 4,
  "tip_hash": "64-hex-tip-hash",
  "cumulative_work": 20,
  "difficulty": 1,
  "next_difficulty": 1,
  "mempool_size": 1,
  "peer_count": 2,
  "peers": ["http://127.0.0.1:5001", "http://127.0.0.1:5002"],
  "miner_enabled": false,
  "running": true,
  "chain_valid": true,
  "block_count": 5,
  "config": {
    "network_id": "voting-network",
    "initial_difficulty": 2,
    "retarget_interval": 5,
    "target_block_time": 10.0,
    "min_difficulty": 1,
    "max_difficulty": 6
  },
  "stats": {
    "mined_blocks": 4,
    "blocks_received": 0,
    "transactions_accepted": 3,
    "transactions_rejected": 0,
    "reorgs": 0,
    "bootstrap_adoptions": 0
  },
  "server_time": 1798700000.0
}
```

## `GET /api/blocks`

Query parameters:

- `from` (default `0`): non-negative start height. Values beyond the tip return
  an empty `blocks` list.
- `limit` (default `100`): positive page size, capped at the node's
  `max_blocks_per_message` (500 by default).

Invalid `from`/`limit` values return `400 Bad Request` with
`{"error": "..."}`.

Each block is the portal-serialized block shape (`index` alias for `height`,
`transaction_count`, and transaction aliases such as `candidate_id` and
`voter_address`) plus:

- `work`: expected work of the block (`16 ** difficulty`).
- `cumulative_work`: running total up to and including that block.

Response `200 OK`:

```json
{
  "node_id": "64-hex-address",
  "network_id": "voting-network",
  "height": 1,
  "total_blocks": 2,
  "tip_hash": "64-hex-tip-hash",
  "cumulative_work": 17,
  "from": 0,
  "count": 2,
  "limit": 100,
  "blocks": [
    {
      "version": 1,
      "height": 0,
      "index": 0,
      "timestamp": 1798700000.0,
      "previous_hash": "0000000000000000000000000000000000000000000000000000000000000000",
      "merkle_root": "64-hex-merkle-root",
      "tx_count": 1,
      "transaction_count": 1,
      "difficulty": 0,
      "nonce": 0,
      "miner": "64-hex-address",
      "miner_pubkey": "66-hex-compressed-pubkey",
      "signature": "128-hex-ecdsa-signature",
      "hash": "64-hex-block-hash",
      "transactions": [],
      "work": 1,
      "cumulative_work": 1
    }
  ]
}
```

## `GET /api/blocks/<identifier>`

`<identifier>` is either a non-negative integer height or a 64-character block
hash (case-insensitive).

- Found: `200 OK` with one serialized block including `work` and
  `cumulative_work`.
- Invalid identifier: `400 Bad Request` with `{"error": "..."}`.
- Height out of range or unknown hash: `404 Not Found`.

## `GET /api/tx/<txid>`

`<txid>` must be 64 hexadecimal characters (case-insensitive); otherwise `400`.

Mined transaction (`200 OK`):

```json
{
  "txid": "64-hex-txid",
  "status": "mined",
  "mined": true,
  "block_index": 2,
  "height": 2,
  "block": {
    "height": 2,
    "index": 2,
    "hash": "64-hex-block-hash",
    "timestamp": 1798700012.0,
    "merkle_root": "64-hex-merkle-root",
    "difficulty": 0,
    "tx_count": 1
  },
  "transaction": {
    "type": "vote",
    "from_pubkey": "66-hex-pubkey",
    "nonce": 0,
    "timestamp": 1798700011.0,
    "payload": {"election_id": "default", "candidate_id": "candidate-1"},
    "signature": "128-hex-signature",
    "txid": "64-hex-txid",
    "sender_address": "64-hex-sender",
    "candidate_id": "candidate-1",
    "voter_address": "64-hex-sender",
    "vote_signature": "128-hex-signature",
    "election_id": "default",
    "nullifier": "64-hex-nullifier"
  }
}
```

Pending transaction in the mempool (`200 OK`): `status` is `"pending"`,
`mined` is `false`, `block_index`/`height`/`block` are `null`, and
`transaction` is serialized as above.

Unknown transaction: `404 Not Found` with `{"error": "Transaction not found"}`.

## `GET /api/tx/<txid>/proof`

Returns a Merkle inclusion proof for a mined transaction. The proof uses the
`blockchain.merkle.build_proof` shape and is re-verified against the block's
`merkle_root` before responding.

`200 OK`:

```json
{
  "txid": "64-hex-txid",
  "verified": true,
  "block": {
    "height": 2,
    "index": 2,
    "hash": "64-hex-block-hash",
    "timestamp": 1798700012.0,
    "merkle_root": "64-hex-merkle-root",
    "difficulty": 0,
    "tx_count": 1
  },
  "merkle_root": "64-hex-merkle-root",
  "proof": {
    "txid": "64-hex-txid",
    "index": 0,
    "total": 1,
    "root": "64-hex-merkle-root",
    "siblings": []
  },
  "siblings": [],
  "leaf_index": 0,
  "leaves_count": 1
}
```

Errors:

- Invalid txid format: `400 Bad Request`.
- Transaction not found: `404 Not Found`.
- Transaction is still pending in the mempool: `409 Conflict` with
  `{"error": "Transaction is still pending; a Merkle proof is available after inclusion"}`.

The explorer's proof drawer re-computes the root in the browser with
SHA-256 over each `siblings` step (`position` is `"left"` or `"right"`).

## `GET /api/mempool`

`200 OK`:

```json
{
  "node_id": "64-hex-address",
  "height": 4,
  "next_height": 5,
  "size": 1,
  "transactions": [
    {
      "type": "vote",
      "from_pubkey": "66-hex-pubkey",
      "nonce": 0,
      "timestamp": 1798700011.0,
      "payload": {"election_id": "default", "candidate_id": "candidate-1"},
      "signature": "128-hex-signature",
      "txid": "64-hex-txid",
      "sender_address": "64-hex-sender",
      "candidate_id": "candidate-1",
      "voter_address": "64-hex-sender",
      "vote_signature": "128-hex-signature",
      "election_id": "default",
      "nullifier": "64-hex-nullifier"
    }
  ]
}
```

## `GET /api/peers`

`peer_count` is the number of records in `peers`. Each record contains the URL,
optional learned `node_id`, consecutive failure count, last error and
success/failure timestamps, and the next retry time used by the backoff logic.

```json
{
  "node_id": "64-hex-address",
  "node_url": "http://127.0.0.1:5000",
  "peers": [
    {
      "url": "http://127.0.0.1:5001",
      "node_id": "64-hex-peer-node-id",
      "consecutive_failures": 0,
      "last_error": null,
      "last_success_at": 1798700005.0,
      "last_failure_at": null,
      "next_attempt_at": 0.0
    }
  ],
  "known_peers": ["64-hex-peer-node-id"],
  "peer_count": 1
}
```

## `GET /api/validate`

Runs full chain validation (structures, PoW, difficulty schedule, signatures,
ledger replay). `valid` is `true` only when no `ChainError` is raised.

```json
{
  "valid": true,
  "error": null,
  "total_blocks": 5,
  "verified_blocks": 5,
  "height": 4,
  "tip_hash": "64-hex-tip-hash",
  "cumulative_work": 20,
  "validated_at": "2026-12-30T12:00:00+00:00",
  "integrity_score": 100.0
}
```

When invalid, `valid` is `false`, `error` contains the validation message, and
`verified_blocks`/`integrity_score` are `0`/`0.0`. The endpoint still returns
`200 OK` so clients can render the report.

## Authenticated vote submission polling (portal API)

The voter portal submits signed votes with the session-authenticated endpoint:

- `POST /voting/transactions` with JSON `{"candidate_id": "..."}` returns
  `202 Accepted` and includes `txid`, `status` (`"pending"` or `"mined"`),
  `mined`, `block_index`, and `transaction`.
- `GET /voting/transactions/<txid>` (voter session required) returns the
  inclusion status used by `static/js/voting.js`:
  `{"txid": "...", "status": "pending"|"mined"|"unknown", "mined": false, "block_index": null, "height": null}`.

The browser polls the status endpoint until the vote is mined into a block.

## Error format

All API errors use:

```json
{"error": "Human-readable message"}
```

with an appropriate `400`, `404` or `409` HTTP status.

## Quick checks

```bash
curl http://127.0.0.1:5000/api/status
curl "http://127.0.0.1:5000/api/blocks?from=0&limit=10"
curl http://127.0.0.1:5000/api/blocks/0
curl http://127.0.0.1:5000/api/mempool
curl http://127.0.0.1:5000/api/peers
curl http://127.0.0.1:5000/api/validate
```
