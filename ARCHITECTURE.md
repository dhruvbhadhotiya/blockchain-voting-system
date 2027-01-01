# Architecture

This document describes the target architecture for the production-grade
version of the Blockchain Voting System. The guiding rule is that **the
blockchain is the source of truth** for election state; the Flask app and
SQLite database are interfaces and caches around it.

The blockchain core is implemented with the Python standard library only
(`hashlib`, `hmac`, `secrets`, `json`, `sqlite3`, `threading`, `http.client`,
`urllib`). Flask remains the web and node HTTP server. No external blockchain
network, web3 library, or third-party crypto library is used.

---

## 1. High-Level Components

```
                     ┌──────────────────────────────────────────┐
                     │             Browser (UI)                 │
                     │  Registration • Voting • Results •       │
                     │  Blockchain Viewer • Officer • Admin     │
                     └───────────────────┬──────────────────────┘
                                         │ HTML / JSON API
┌────────────────────────────────────────▼──────────────────────────────────┐
│                          Node (Flask process)                             │
│                                                                           │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │ Web routes   │  │ Node P2P API │  │  Mempool     │  │ Miner worker │  │
│  │ (portals)    │  │ (/node/*)    │  │ (validated   │  │ (PoW thread) │  │
│  │              │  │              │  │  pending tx) │  │              │  │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  │
│         │                 │                 │                 │          │
│  ┌──────▼─────────────────▼─────────────────▼─────────────────▼───────┐  │
│  │                Blockchain Core (stdlib only)                       │  │
│  │  crypto.py → transactions → merkle → blocks → chain validation     │  │
│  │  ledger.py (state replay) → consensus / fork choice                │  │
│  └───────────────────────────────┬────────────────────────────────────┘  │
│                                  │                                       │
│  ┌───────────────────────────────▼────────────────────────────────────┐  │
│  │ ChainStore: append-only blocks.jsonl + chain_meta.json             │  │
│  └────────────────────────────────────────────────────────────────────┘  │
│                                                                           │
│  ┌────────────────────────────────────────────────────────────────────┐  │
│  │ SQLite (cache/index only): users, sessions, audit index, settings  │  │
│  └────────────────────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────────────────────┘
                                         ▲
                                         │ HTTP/JSON gossip + chain sync
                          ┌──────────────┴──────────────┐
                     ┌────▼────┐                   ┌────▼────┐
                     │ Node B  │ ◄───────────────► │ Node C  │
                     └─────────┘                   └─────────┘
```

A node can run alone (zero peers, "single-node demo mode") or as part of a
cluster of nodes connected over HTTP.

---

## 2. Cryptographic Model (`blockchain/crypto.py`)

- **Curve:** secp256k1 (same curve family used by Bitcoin/Ethereum).
- **Private key:** 32-byte scalar in `[1, n-1]`, represented as 64 hex chars.
- **Public key:** 33-byte compressed point (`02`/`03` prefix + x), 66 hex chars.
- **Address / wallet:** `sha256(compressed_public_key_bytes)` as 64 hex chars.
  Wallet addresses are pseudonymous identifiers, not account balances.
- **Signing:** ECDSA over `sha256(message)` with **RFC 6979** deterministic
  nonces (HMAC-SHA256), normalised to **low-S** to prevent signature
  malleability. Signatures are 128 hex chars (`r || s`).
- **Verification:** rejects malformed encodings, off-curve points, out-of-range
  values, and high-S signatures (returns `False` rather than raising).

Voter wallets and node/validator identities are both secp256k1 keypairs.
For v1, voter keys are held server-side and votes are signed through a
**server round-trip** after session authentication; the signature scheme keeps
a clean upgrade path to client-side signing later.

**Account model:** there is exactly **one administrator account**, bootstrapped
from environment variables (`ADMIN_USERNAME` / `ADMIN_PASSWORD`). There can be
**many election officers**; officer accounts are created, deactivated, reset,
and deleted by the administrator, stored in SQLite (`officers` table) with
PBKDF2-HMAC-SHA256 password hashes. Each officer account also owns a
server-held secp256k1 signing keypair (wallet = `sha256(pubkey)`) so on-chain
actions (voter registration, candidate changes, election lifecycle) are
attributed to an authorized active officer key. Active officers are mirrored
into the on-chain `officers` set via `add_officer` / `revoke_officer`
transactions; the node's own validator key is the bootstrap officer. Voter
accounts likewise store a server-held secp256k1 key so votes can be signed on
their behalf after session authentication.

> Security note: this is a pure-Python educational implementation. It is not
> constant-time and must not be used to custody real funds.

---

## 3. Transaction Model (`blockchain/transaction.py`)

All election state changes are explicit signed transactions:

```json
{
  "type": "vote",
  "from_pubkey": "<66 hex compressed pubkey>",
  "nonce": 3,
  "timestamp": 1700000000.123,
  "payload": { "election_id": "default", "candidate_id": "CAND-001" },
  "signature": "<128 hex>",
  "txid": "<sha256 of canonical unsigned fields>"
}
```

| Type | Purpose | Signer authority |
|---|---|---|
| `genesis` | Seed `network_id`, `election_id`, genesis officer wallets | Genesis node key |
| `register_voter` | Register a voter commitment + wallet address | Active officer key |
| `add_candidate` / `update_candidate` / `delete_candidate` | Candidate metadata CRUD (locked once election starts) | Active officer key |
| `election_start` / `election_pause` / `election_end` | Election lifecycle transitions | Active officer key |
| `add_officer` / `revoke_officer` | Grant/revoke on-chain officer role (cannot revoke last officer) | Active officer key |
| `vote` | Cast a vote for a candidate in an active election | Registered voter wallet key |

Rules:
- `txid` is deterministic: canonical JSON (sorted keys, no whitespace) of the
  unsigned transaction fields, hashed with SHA-256.
- `nonce` is per-sender monotonically increasing to prevent replay.
- `from_pubkey` must match the signer; wallet address is derived from it.
- A vote also commits a **nullifier** (`hash(election_id || wallet_address)`)
  so a voter cannot vote twice even across competing forks.
- Transactions failing signature, nonce, schema, or business rules are
  rejected at mempool admission and again during block/ledger validation.

---

## 4. Blocks, Merkle Tree, and PoW

### Block header
```json
{
  "version": 1,
  "height": 12,
  "timestamp": 1700000100.0,
  "previous_hash": "<64 hex>",
  "merkle_root": "<64 hex>",
  "tx_count": 4,
  "difficulty": 3,
  "nonce": 192837,
  "miner": "<wallet address of miner validator>",
  "miner_pubkey": "<66 hex compressed pubkey>"
}
```
The block hash is `sha256(canonical_json({"domain": "block-header", ...header}))`.
A block is valid if its hash has `difficulty` leading zero **hex digits**
(each unit = 4 bits, expected work = `16**difficulty`). The block body also
carries `transactions` and `signature`; the miner signs the block hash with
their secp256k1 key and `miner` must equal `sha256(miner_pubkey)`.

### Merkle tree
- Leaves are transaction `txid`s.
- Odd nodes are duplicated at each level.
- `merkle_root` is stored in the header.
- `get_proof(txid)` produces a sibling path; `verify_proof(txid, proof,
  merkle_root)` enables SPV-style inclusion checks exposed in the viewer API.

### Proof of Work
- Miners search `nonce` until the header hash has `difficulty` leading zero hex
  digits.
- **Cumulative work** is the sum of `16**difficulty` over all blocks; fork
  choice uses highest cumulative work, not merely block count.
- **Difficulty retarget** every `retarget_interval` blocks using the medians of
  the recent and previous timestamp windows (`target_block_time`), adjusting by
  at most ±1 per retarget and clamped to `[min_difficulty, max_difficulty]`.
- On-chain work is cheap in a demo; difficulty remains configurable via
  `ChainConfig` / environment.

---

## 5. Ledger / State Replay (`blockchain/ledger.py`)

The ledger is a pure function `state = replay(chain)`:

- Validates genesis hash and every block.
- The first transaction of the genesis block is a signed `genesis` transaction
  whose payload seeds `network_id`, `election_id`, and the initial officer
  wallet addresses (the genesis sender is also an officer).
- Applies transactions in block order to derive:
  - registered voters and their wallet addresses/commitments
  - candidate registry
  - election status (`not_started` → `active` ↔ `paused` → `ended`; the
    portal maps ledger `active` to the legacy UI label `in_progress`)
  - per-candidate tallies
  - spent nullifiers and sender nonces
  - validator/officer role registry (genesis/config commitments)
- Results, eligibility, and audit data are read **from this derived state**,
  not from SQLite tables.
- Determinism is required: replaying the same chain always yields identical
  state. Tests compare incremental state updates against full replay.

SQLite is demoted to a rebuildable index/cache for sessions, registration
lookups, and UI speed; a `rebuild-index` command regenerates it from chain.

---

## 6. Network & Consensus (`blockchain/p2p.py`, `blockchain/node.py`, `blockchain/mempool.py`)

### Node identity (`blockchain/p2p.py`) — Phase 2 ✓
- Each node has a persistent validator keypair at `<NODE_DATA_DIR>/node_key.json`
  (gitignored, written atomically with restricted permissions where supported).
  `NODE_DATA_DIR` defaults to the parent of `BLOCKCHAIN_PATH` (`data/`).
- `node_id` is the wallet address (`sha256(compressed pubkey)`). On restart the
  stored key is validated against its address/public key and reused, so the
  identity survives restarts. Node chain state lives in
  `<NODE_DATA_DIR>/chain/` (`blocks.jsonl` + `chain_meta.json`).
- Peers are configured via the `PEERS` env var (`http://host:port,...`).
- **Request auth:** every `/node/*` request is HMAC-SHA256 signed with the
  shared `NETWORK_TOKEN` over `METHOD \n path?query \n timestamp \n
  sha256(body)`. Headers: `X-Node-Id`, `X-Node-Timestamp`,
  `X-Node-Signature`. Signatures use constant-time comparison; timestamps
  outside a 300 s skew window are rejected with `401`. If `NETWORK_TOKEN` is
  omitted, a random ephemeral token is generated for single-node dev use
  (logged as a warning); cluster nodes must set the same token.

### Internal node API (`routes/node_routes.py`) — Phase 2 ✓
| Endpoint | Direction | Purpose |
|---|---|---|
| `GET /node/status` | peer → node | node id, network id, tip hash, height, cumulative work, difficulty, mempool size, peers, stats |
| `GET /node/chain?from=N&limit=M` | peer → node | paginated blocks from height `N` (capped by `max_blocks_per_message`) |
| `POST /node/blocks` | peer → node | submit `{"block": ...}` or `{"blocks": [...]}` (full chain or contiguous segment); known peers only |
| `POST /node/transactions` | peer → node | submit a signed transaction (`{"transaction": ...}` or bare tx object) |
| `GET /node/transactions` | peer → node | fetch mempool contents |
| `GET /node/peers` | peer → node | peer records, backoff state, known node IDs |
| `POST /node/peers/register` | peer → node | exchange peer identity/address (`node_id` must match authenticated sender) |

All endpoints require valid node HMAC auth; request bodies are rejected with
`413` above `max_request_bytes` (2 MiB default). `/node/blocks` returns `403`
for authenticated nodes that are not known peers, `400` for malformed/invalid
data, and `202` when accepted.

### Peer manager, gossip and sync
- `PeerManager` tracks configured peers plus dynamically registered ones with
  per-peer health (`consecutive_failures`, `next_attempt_at` exponential
  backoff, `last_error`), and maps peer node IDs to URLs so block submissions
  are accepted only from known peers.
- On sync ticks the node announces itself (`POST /node/peers/register`,
  best-effort) and calls `GET /node/status` on eligible peers. If a peer has
  higher cumulative work (or equal work with a lexicographically smaller tip),
  the node fetches the chain in pages via `GET /node/chain`, validates it
  fully, and adopts it.
- New valid transactions are admitted to the mempool then broadcast to peers
  (`POST /node/transactions`), excluding the sender; duplicates are deduped by
  `txid` and gossiped transactions are re-broadcast only if newly accepted.
- Mined blocks are broadcast immediately via `POST /node/blocks`; receiving
  nodes validate (shape, PoW, signatures, merkle, ledger), persist, then relay
  to other peers, excluding the sender.
- A fresh node (height 0) may bootstrap onto a different-genesis candidate
  chain only if that chain fully validates against the local chain config and
  wins fork choice by cumulative work (tie-break tip hash); once the node has
  any non-genesis blocks, different-genesis candidates are rejected.
- Static `PEERS` drives background sync thread (`SYNC_INTERVAL_SECONDS`);
  worker threads start only when peers are configured or `MINER_ENABLED=true`.

### Fork choice / reorgs
- Highest cumulative work wins; equal-work ties broken by lexicographically
  smaller tip hash (deterministic).
- A candidate chain is accepted only if every block, signature, merkle root,
  PoW target, difficulty schedule, genesis linkage, and ledger rule validates
  (`validate_chain(..., full=True)`).
- Hardening limits: max transactions per block (`MAX_TX_PER_BLOCK`, default
  200), max blocks per message/chain page (500), max chain length (10,000),
  max request body (2 MiB).
- Transactions from orphaned blocks that remain valid are re-admitted to the
  mempool in order; transactions invalid under the new canonical state (e.g.
  conflicting nullifiers/votes) are dropped. Chain persistence is written via
  `ChainStore.reset()` before the in-memory chain is swapped; if persistence
  fails, memory state is not switched.

### Mempool (`blockchain/mempool.py`) — Phase 2 ✓
- Validates transactions on admission against the current ledger state plus a
  projection of already-pending transactions (signature/shape, genesis
  rejection, nonce ordering, duplicate-vote/nullifier rules, election state).
- FIFO order preserved for block selection; duplicates and full-pool (size
  cap) admissions rejected; TTL eviction on access and explicit `purge()`.
- Re-validated on every block/reorg (`revalidate()` drops invalid entries while
  preserving order); mined txids removed after applying a block.

### Miner worker (`blockchain/node.py`) — Phase 2 ✓
- Background thread (enabled via `MINER_ENABLED`) wakes on new mempool
  transactions or `MINING_INTERVAL_SECONDS`, selects up to `MAX_TX_PER_BLOCK`
  pending transactions, mines at `chain.next_difficulty`, persists, broadcasts
  to peers, and prunes the mempool.
- `NodeService.stop()` joins sync/miner threads cleanly on shutdown (`atexit`
  in `app.py`). In single-node mode (no peers, miner off) no threads start.
  Manual mining remains available through `node.mine_once()` / future CLI.
- `MINING_DIFFICULTY` sets `initial_difficulty`/`max_difficulty` in the node's
  `ChainConfig`; retarget bounds are `min_difficulty=0`, `max_difficulty =
  max(6, initial)`.

---

## 7. Persistence (`blockchain/store.py`) — Phase 1 ✓

- **`<NODE_DATA_DIR>/chain/blocks.jsonl`** — append-only, one canonical block
  JSON per line.
- **`<NODE_DATA_DIR>/chain/chain_meta.json`** — genesis hash, chain config
  (difficulty schedule, network id), schema version.
- `ChainStore` also maintains a derived index for fast tail/block lookup.
  Writes use temp file + `fsync` + atomic rename (or append with `fsync`),
  with startup recovery that truncates/ignores an incomplete trailing line.
- Loading validates the chain; corruption is surfaced, never silently ignored.
- `ChainStore.reset()` atomically rewrites the store for chain adoption/reorg.
- `<NODE_DATA_DIR>/node_key.json` stores node identity (gitignored, restricted
  perms). `NODE_DATA_DIR` defaults to the parent directory of
  `BLOCKCHAIN_PATH` (`data/` in development).
- SQLite remains in `database/voting_system.db` for accounts, sessions, audit
  logs, settings, and a rebuildable candidate/election cache. Portal routes and
  results read election state from the node ledger; `python manage.py
  rebuild-index` regenerates the SQLite cache from committed chain state.
- `BLOCKCHAIN_PATH` is retained in configuration only to derive the default
  `NODE_DATA_DIR` (its parent directory); the live chain is stored under
  `<NODE_DATA_DIR>/chain/`.

---

## 8. Flask Application Integration

- `create_app()` wires Settings (env-driven, fail-fast validation in
  production), blueprints, security headers, rate limiting, CSRF, and the
  node/mempool/miner/engine services. `app.config["NODE"]` exposes the
  `NodeService` and `app.config["VOTING_ENGINE"]` exposes the `VotingEngine`;
  the `/node/*` blueprint is registered. On startup, database accounts receive
  secp256k1 keys if missing, active officers are seeded into genesis/on-chain
  roles, and the SQLite cache is reconciled with ledger state. Background
  sync/miner threads start automatically only when `PEERS` is non-empty or
  `MINER_ENABLED=true`, and stop via `atexit`; single-node tests keep zero
  workers.
- Phase 3 portal routes all use `NodeService`/ledger state and submit signed
  transactions through `VotingEngine`; legacy `Blockchain` JSON state is no
  longer used by the application.
- Existing portals are preserved:
  - `/registration/*` — voter registration/login; registration records the
    voter wallet on-chain via `register_voter`
  - `/voting/*` — ledger candidates, vote submission (202 Accepted + status
    polling), pending mempool view
  - `/results/*` — tallies, turnout, analytics, and trend computed from ledger
    state and committed chain blocks
  - `/blockchain/*` — chain explorer backed by the node chain with serializers
    preserving legacy UI fields
  - `/officer/*` — candidate CRUD, lifecycle control, mining, audit; each
    officer signs governance transactions with their own key (each officer logs
    in with their own DB-backed account)
  - `/admin/*` — single administrator: officer account management synced to
    on-chain officer roles, users, settings, backup/restore, chain reset and
    health
- Public JSON API under `/api/*` for blocks, transactions, mempool, peers,
  status, validation, and Merkle proofs.
- Write path for a vote (server round-trip):
  1. Voter session authenticated; server loads voter wallet key material.
  2. VotingEngine validates candidate + election status + nullifier via ledger.
  3. Server builds and signs the `vote` transaction.
  4. Transaction enters mempool → gossiped → mined.
  5. API returns `202 Accepted` with `txid`; client polls tx status/inclusion.

---

## 9. Configuration & Security

- Environment variables via `config.py` (`APP_ENV`, `FLASK_SECRET_KEY`,
  `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `DATABASE_PATH`, `BLOCKCHAIN_PATH`,
  `NETWORK_ID`, `NETWORK_TOKEN`, `NODE_URL`, `NODE_DATA_DIR`, `PEERS`,
  `MINING_DIFFICULTY`, `MINER_ENABLED`, `SYNC_INTERVAL_SECONDS`,
  `MINING_INTERVAL_SECONDS`, `MEMPOOL_MAX_SIZE`, `MEMPOOL_TTL_SECONDS`,
  `MAX_TX_PER_BLOCK`, etc.). See `.env.example`.
  Officer credentials are never stored in environment variables.
- Node/P2P settings are validated at startup (`PEERS` must be http(s) URLs,
  intervals/limits positive, `NETWORK_ID` non-empty). A missing
  `NETWORK_TOKEN` generates a per-process ephemeral dev token; production
  clusters should set the same strong token on every node. The node identity
  file (`node_key.json`) and chain store are gitignored.
- Production mode refuses to start with missing/placeholder secrets or a weak
  admin password, defaults cookies to `Secure`/`HttpOnly`/`SameSite=Lax`,
  and enables security headers.
- Rate limiting and login lockout are persisted (SQLite) so they work across
  processes/workers; CSRF required on state-changing routes.
- Threat model documented in `docs/SECURITY.md` (Phase 5): double voting,
  forged signatures, replayed nonces, tampered blocks, invalid longest-chain
  attacks, Sybil/51% limitations, DoS, and server-side key custody risks.

---

## 10. Deployment Topology

- **Single-node demo:** one WSGI process (one worker per node — chain state is
  in-process), persistent disk for `data/` and `database/`, health endpoints
  `/healthz` and `/readyz`.
- **Multi-node cluster:** `docker-compose` with 3 node containers sharing a
  network; each has its own data volume and `PEERS` list.
- CI: lint, pytest + coverage, dependency audit, Docker build check.
- Observability: structured logs, `/api/status` node metrics (height, work,
  peers, mempool size, difficulty, chain-valid flag).

---

## 11. Target Module Layout

```
blockchain/
  crypto.py        # secp256k1 ECDSA, RFC 6979, keys, addresses (Phase 0 ✓)
  codec.py         # canonical JSON, deterministic SHA-256 hashing (Phase 1 ✓)
  transaction.py   # typed signed transactions, canonical hashing (Phase 1 ✓)
  merkle.py        # merkle root, inclusion proofs (Phase 1 ✓)
  block.py         # block header/body, PoW, miner signature, validation (Phase 1 ✓)
  chain.py         # chain validation, cumulative work, retarget, fork choice (Phase 1 ✓)
  ledger.py        # deterministic state replay and election rules (Phases 1–3 ✓)
  serialization.py # portal JSON serializers and legacy field aliases (Phase 3 ✓)
  store.py         # append-only crash-safe chain storage (Phase 1 ✓)
  mempool.py       # validated pending transactions (Phase 2 ✓)
  node.py          # node coordinator (chain + mempool + peers + miner) (Phase 2 ✓)
  p2p.py           # node identity, HMAC auth, HTTP client, peer manager (Phase 2 ✓)
routes/node_routes.py # Flask /node/* authenticated endpoints (Phase 2 ✓)
routes/portal.py   # shared ledger/node/engine route helpers (Phase 3 ✓)
voting_engine.py   # signed tx orchestrator over node/ledger (Phase 3 ✓)
manage.py          # CLI: init, node-key, mine, validate, peers, rebuild-index, simulate-fork (Phase 4 ✓)
config.py          # env-driven validated settings (Phase 0 ✓, node settings Phase 2 ✓)
user_manager.py    # voter registration/auth with secp256k1 keys (Phases 2–3 ✓)
officer_manager.py # multi-officer accounts with secp256k1 keys (Phases 0, 3 ✓)
utils/passwords.py # PBKDF2-HMAC-SHA256 hashing/verification (Phase 0 ✓)
ARCHITECTURE.md    # this document (Phase 0 ✓)
```

### Account model summary (Phase 0)
- **Administrator:** exactly one account from `ADMIN_USERNAME`/`ADMIN_PASSWORD`
  environment variables; production config validation enforces a strong,
  explicitly-set password.
- **Officers:** many accounts in SQLite `officers` table with PBKDF2 hashes,
  active flag, full name, timestamps, and a server-held secp256k1 signing key /
  wallet address; managed exclusively by the admin via `/admin/officers` API
  and admin dashboard UI. Officer login `/officer/login` authenticates against
  these accounts, and activate/deactivate actions are mirrored on-chain.
- **Voters:** accounts in SQLite `users` table with PBKDF2 password hash and a
  server-held secp256k1 signing key / wallet address; registration records the
  voter's wallet commitment on-chain via an officer-signed transaction.
