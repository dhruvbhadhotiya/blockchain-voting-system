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
PBKDF2-HMAC-SHA256 password hashes. In Phase 3 each officer account will also
own a secp256k1 signing keypair so on-chain actions (voter registration,
candidate changes, election lifecycle) can be attributed to an authorized
active officer key.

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
| `register_voter` | Register a voter commitment + wallet address | Officer/registrar key |
| `add_candidate` | Add candidate metadata (id, name, manifesto) | Officer key |
| `election_start` / `election_pause` / `election_end` | Election lifecycle transitions | Officer key |
| `vote` | Cast a vote for a candidate in an active election | Voter wallet key |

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
  - election status (`not_started` → `in_progress` ↔ `paused` → `ended`)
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

## 6. Network & Consensus (`p2p/`)

### Node identity
- Each node has a persistent validator keypair (`data/node_key.json`,
  gitignored). `node_id` is its wallet address.
- Peers are configured via `PEERS` env var (`http://host:port,...`).
- Internal endpoints are guarded by a shared network token / HMAC handshake.

### Internal node API
| Endpoint | Direction | Purpose |
|---|---|---|
| `GET /node/status` | peer → node | tip hash, height, cumulative work, peer count |
| `GET /node/chain?from=N` | peer → node | fetch block headers/blocks from height |
| `POST /node/blocks` | peer → node | submit a candidate block or chain segment |
| `POST /node/transactions` | peer → node | submit a signed transaction |
| `GET /node/transactions` | peer → node | fetch mempool contents |
| `POST /node/peers/register` | peer → node | exchange peer addresses |

### Gossip and sync
- New valid transactions are broadcast to peers (`POST /node/transactions`);
  duplicates are deduped by `txid`.
- Mined blocks are broadcast immediately; peers validate before accepting.
- On startup and periodically, nodes pull peer chains and adopt a chain with
  strictly higher cumulative work after full validation.

### Fork choice / reorgs
- Highest cumulative work wins; equal-work ties broken by lexicographically
  smaller tip hash (deterministic).
- A candidate chain is accepted only if every block, signature, merkle root,
  PoW target, and ledger rule validates.
- Transactions from orphaned blocks that remain valid are returned to the
  mempool; nullifiers from the new canonical chain invalidate conflicting
  transactions.

### Mempool
- Validates transactions on admission (signature, nonce ordering, nullifier,
  size/TTL limits).
- Re-validated on chain tip changes (reorgs).
- Size-capped with eviction policy to resist spam.

### Miner worker
- Background thread (enabled via `MINER_ENABLED`) collects mempool
  transactions, mines a block, persists it, and broadcasts to peers.
- Stops cleanly on shutdown. A single node can also mine manually via officer
  routes/CLI.

---

## 7. Persistence (`blockchain/store.py`)

- **`data/blocks.jsonl`** — append-only, one canonical block JSON per line.
- **`data/chain_meta.json`** — genesis hash, chain config (difficulty schedule,
  network id), schema version.
- Writes use temp file + `fsync` + atomic rename (or append with `fsync`),
  with startup recovery that truncates/ignores an incomplete trailing line.
- Loading validates the chain; corruption is surfaced, never silently ignored.
- `data/node_key.json` stores node identity (gitignored, restricted perms).
- SQLite remains in `database/voting_system.db` for index/cache data only.

---

## 8. Flask Application Integration

- `create_app()` wires Settings (env-driven, fail-fast validation in
  production), blueprints, security headers, rate limiting, CSRF, and the
  node/mempool/miner services.
- Existing portals are preserved:
  - `/registration/*` — voter registration/login (session auth)
  - `/voting/*` — candidates, vote submission (202 Accepted + status polling)
  - `/results/*` — results derived from ledger
  - `/blockchain/*` — block explorer (blocks, tx, Merkle proofs, peers)
  - `/officer/*` — candidate CRUD, lifecycle control, mining, audit
    (each officer logs in with their own DB-backed account)
  - `/admin/*` — single administrator: officer account management, users,
    settings, backup/restore, chain health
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
  `PEERS`, `MINING_DIFFICULTY`, `MINER_ENABLED`, etc.). See `.env.example`.
  Officer credentials are never stored in environment variables.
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
  ledger.py        # deterministic state replay and election rules (Phase 1 ✓)
  store.py         # append-only crash-safe chain storage (Phase 1 ✓)
  mempool.py       # validated pending transactions (Phase 2)
  node.py          # node coordinator (chain + mempool + peers + miner) (Phase 2)
  p2p.py           # peer manager, gossip, sync client/server (Phase 2)
p2p/ or routes/node_routes.py  # Flask /node/* endpoints (Phase 2)
config.py          # env-driven validated settings (Phase 0 ✓)
officer_manager.py # multi-officer account service (Phase 0 ✓)
utils/passwords.py # PBKDF2-HMAC-SHA256 hashing/verification (Phase 0 ✓)
ARCHITECTURE.md    # this document (Phase 0 ✓)
```

### Account model summary (Phase 0)
- **Administrator:** exactly one account from `ADMIN_USERNAME`/`ADMIN_PASSWORD`
  environment variables; production config validation enforces a strong,
  explicitly-set password.
- **Officers:** many accounts in SQLite `officers` table with PBKDF2 hashes,
  active flag, full name and timestamps; managed exclusively by the admin via
  `/admin/officers` API and admin dashboard UI. Officer login `/officer/login`
  authenticates against these accounts.
