# Production Plan — Real-ish Multi-Node Blockchain Voting System

**Goal:** Turn this project into a deployable, multi-node blockchain voting system where the chain — not the Flask server — is the source of truth. No external chain, no web3, no `cryptography` package. Only Python stdlib (`hashlib`, `hmac`, `secrets`, `json`, `sqlite3`, `threading`, `http.client`, `urllib`, `socket`) + the existing Flask stack.

**Status:** Phases 0–4 complete; ready for Phase 5. Check off tasks as they complete.

## Locked Decisions
- **Node server:** Keep **Flask** for both the web app and the internal `/node/*` P2P endpoints.
- **Voter signing:** **Server round-trip** signing for v1 — voter authenticates via session, server signs the vote transaction with the voter's stored key after validation. No browser-side crypto. Client-side signing may be added later.
- **Libraries:** Blockchain core uses Python stdlib only. Flask/Jinja are the only runtime web deps. `pytest` for tests.

---

## Target Architecture

```
Browser (existing UI)
      │ HTTP
┌─────▼──────┐   HTTP/JSON gossip   ┌────────────┐
│  Node A    │◄────────────────────►│  Node B    │  ... Node C
│ Flask API  │                      │ Flask API  │
│ Mempool    │                      │ Mempool    │
│ Miner      │                      │ Miner      │
│ ChainStore │                      │ ChainStore │
└─────┬──────┘                      └─────┬──────┘
      │ append-only blocks.jsonl + index
   SQLite (wallet/registry cache + audit index)
```

**Core principles mimicked from real blockchains**
- **Transactions are signed** — pure-Python ECDSA (secp256k1, RFC 6979 deterministic nonces) built on `hashlib` + big ints. Voter wallet = hash of public key.
- **Blocks are mined** — PoW with difficulty adjustment, cumulative work, longest-valid-chain consensus.
- **Network is distributed** — static peer list + gossip endpoints, mempool sync, block propagation, fork/reorg handling.
- **Election state lives on-chain** — voter eligibility, candidates, election start/pause/end, and votes are all signed transactions. Results and eligibility are *derived* by replaying the chain.
- **Persistence is crash-safe** — append-only block log with atomic writes, `fsync`, recovery, and deterministic state replay.
- **Single-node mode still works** — zero peers = demo mode for easy hosting.

---

## Phase 0 — Baseline & Decisions (0.5–1 day)
| ID | Task | Done when |
|---|---|---|
| T0.1 ✅ | Fix the 2 failing tests in `test_app_routes.py`; audit test/route drift | `pytest` fully green (57 passed) |
| T0.2 ✅ | Freeze deps: pin `Flask`, `Werkzeug`, `Jinja2`, `pytest`; write `.env.example`; remove hardcoded secrets (`adminpass`, `dev-secret-key`); single admin from env, multiple DB-backed officer accounts managed by admin | App refuses to boot in prod with default/weak secrets |
| T0.3 ✅ | Create `blockchain/crypto.py` design spike + test vectors (keygen, sign, verify, address derivation) | Round-trip tests pass with known RFC 6979 vectors (16 tests) |
| T0.4 ✅ | Write `ARCHITECTURE.md` describing node, tx types, consensus, storage | Written; available for review |

## Phase 1 — Blockchain Core Upgrade (3–4 days)
| ID | Task | Done when |
|---|---|---|
| T1.1 ✅ | Pure-Python ECDSA secp256k1: `generate_keypair`, `sign`, `verify`, compressed pubkey, address = `sha256(pubkey)` | Unit tests + tamper tests (Phase 0 `tests/test_crypto.py`) |
| T1.2 ✅ | Redesign `Transaction`: `type` (vote, register_voter, add_candidate, election_start/pause/end, genesis), `from_pubkey`, `nonce`, `payload`, `signature`, deterministic `txid` | `blockchain/transaction.py`; invalid signature / replayed nonce rejected |
| T1.3 ✅ | `Block`: version, height, timestamp, prev_hash, merkle_root, tx_count, nonce, difficulty, miner address, block hash; block header signing by miner | `blockchain/block.py`; Merkle root + header hash + miner signature verified on load |
| T1.4 ✅ | Merkle tree module with `get_proof(txid)` and `verify_proof` (SPV-style inclusion proof) | `blockchain/merkle.py`; proofs verified for odd/even tx counts |
| T1.5 ✅ | PoW with cumulative work + difficulty retarget every N blocks using median timestamps (clamped bounds) | `blockchain/chain.py`; retarget tests; invalid difficulty rejected |
| T1.6 ✅ | `ChainStore`: append-only `blocks.jsonl` + `chain_meta.json`, atomic write+fsync, load validation, reset, backup | `blockchain/store.py`; truncate/corrupt tail recovery tests |
| T1.7 ✅ | Chain validation: genesis hash check, linkage, merkle, PoW target, per-tx signatures, no duplicate vote per wallet, election rules | `validate_chain(full=True)` test suite |
| T1.8 ✅ | State replay engine `ledger.py`: rebuild voters, candidates, election status, tallies, balances/nonces from chain | `blockchain/ledger.py`; same state from replay as incremental updates |
| T1.9 ✅ | Reorg support: `replace_chain(candidate)` chooses highest cumulative work, tie-break by lexicographic tip hash; return orphaned txs for mempool | Fork/reorg/invalid-longest-chain tests; mempool integration in Phase 2 |

## Phase 2 — P2P Network & Consensus (2–3 days)
| ID | Task | Done when |
|---|---|---|
| T2.1 ✅ | Node identity: persistent validator keypair in `data/node_key.json` (gitignored), node_id = address | Restart keeps same identity (`tests/test_p2p.py`) |
| T2.2 ✅ | Internal node API (`/node/*`): `/node/chain?from=`, `/node/blocks` (POST), `/node/transactions` (POST), `/node/peers`, `/node/status` | Endpoints auth-guarded by HMAC node handshake or shared network token (`tests/test_node_api.py`) |
| T2.3 ✅ | Peer manager: static `PEERS` env list, `POST /node/peers/register`, peer health tracking, retry/backoff (no extra deps) | 2-node sync works locally (`tests/test_node_integration.py`) |
| T2.4 ✅ | Gossip: broadcast new tx and mined block to peers; dedupe via txid/hash | 3-node in-process integration test reaches consensus |
| T2.5 ✅ | Sync protocol: on startup and every N seconds, pull peer chain; if peer has higher cumulative work, validate and reorg | Late-joining node syncs to tip |
| T2.6 ✅ | Mempool module: validate-before-accept, nonce ordering, duplicate-vote nullifier check, TTL eviction, size limit, re-add on reorg | Mempool tests (`tests/test_mempool.py`) |
| T2.7 ✅ | Miner worker: thread mines mempool txs, broadcasts block, stops cleanly; configurable `MINER_ENABLED`, `MINING_DIFFICULTY` | Mine → broadcast → all nodes converge test |
| T2.8 ✅ | Fork choice hardening: reject chains failing any validation; block only from known peers; max header/tx limits | Attack test: invalid longest chain rejected |

## Phase 3 — Election Semantics On-Chain (2–3 days)
| ID | Task | Done when |
|---|---|---|
| T3.1 ✅ | Move election-critical state into transactions: register_voter (commitment + wallet), add_candidate, election_start/pause/end | Ledger derives state purely from chain |
| T3.2 ✅ | Vote tx: candidate_id + voter wallet signature; nullifier (`hash(wallet, election_id)`) for cross-fork double-vote prevention | One vote per voter enforced in replay and mempool |
| T3.3 ✅ | Election state machine: only an active officer's key can start/pause/end or register voters; no votes outside `active`; candidates locked once started | State machine tests |
| T3.4 ✅ | `VotingEngine` becomes an orchestrator: validate via ledger → **server signs vote tx** (voter session auth, server-held voter key) → submit to mempool → poll inclusion | No direct SQLite writes for votes |
| T3.5 ✅ | Results & audit views computed from chain ledger; validator/officer/admin permissions tied to on-chain roles | Results match chain replay |
| T3.6 ✅ | SQLite demoted to cache/index (users, sessions, lookup) with rebuild-from-chain command | `rebuild-index` CLI works (`python manage.py rebuild-index`) |

## Phase 4 — API, CLI & Frontend Wiring (2 days)
| ID | Task | Done when |
|---|---|---|
| T4.1 ✅ | REST endpoints: `/api/blocks`, `/api/blocks/<h>`, `/api/tx/<id>`, `/api/tx/<id>/proof`, `/api/mempool`, `/api/peers`, `/api/status`, `/api/validate` | Documented in `docs/API.md` |
| T4.2 ✅ | Existing portals read chain data; convert vote submission to async (202) + poll tx status | Full voter flow works against 3-node cluster (`tests/test_phase4_api_cli.py`) |
| T4.3 ✅ | Blockchain viewer UI: node status, peers, mempool, difficulty, cumulative work, Merkle proof drawer, chain-valid badge | Implemented in `templates/blockchain_viewer.html` + `static/js/blockchain_viewer.js`/`blockchain.css`; UI markers tested |
| T4.4 ✅ | Officer UI: pending mempool, mining control, network peers, export chain audit (JSON/CSV) | Works end-to-end (`routes/officer_routes.py`, `static/js/officer.js`) |
| T4.5 ✅ | CLI (`flask` commands or `manage.py`): `init`, `node-key`, `mine`, `validate`, `peers`, `rebuild-index`, `simulate-fork` | Commands documented in `docs/CLI.md`; tested in `tests/test_phase4_api_cli.py` |

## Phase 5 — Security & Production Hardening (2 days)
| ID | Task | Done when |
|---|---|---|
| T5.1 | Config validation: prod mode requires strong `SECRET_KEY` and non-default admin creds; `SESSION_COOKIE_SECURE=True` behind HTTPS; HSTS, CSP, X-Frame-Options, nosniff | Startup fails on insecure prod config |
| T5.2 | CSRF enforced on all state-changing routes; rate limits + lockouts moved to SQLite (works across workers) | Tests for missing CSRF and lockout |
| T5.3 | Input validation & error handling: global JSON error handlers, payload size limits, request timeouts on peer calls | Bad-input tests pass |
| T5.4 | Secrets handling: `.env` not committed, node key permissions, no private keys in logs, registration secret shown once | Secret-leak grep test |
| T5.5 | Dependency/static audit: `pip-audit` in CI, `bandit` optional | CI job green |
| T5.6 | Threat model in `docs/SECURITY.md` (double vote, Sybil, 51%, tampering, replay, DoS) with mitigations | Documented |

## Phase 6 — Testing & Adversarial Scenarios (2 days)
| ID | Task | Done when |
|---|---|---|
| T6.1 | Unit tests: crypto, merkle, block, chain, ledger, mempool, store | ≥85% coverage on `blockchain/` |
| T6.2 | Integration: 3-node consensus, reorg, late join sync, tx gossip | Deterministic via in-process test harness |
| T6.3 | Attack simulations: tampered block, forged vote signature, double vote, replayed nonce, invalid PoW, longest-chain attack with bad block, vote outside active window | Each rejected and logged |
| T6.4 | Route tests for all portals, CSRF, authz (voter/officer/admin boundaries) | All green |
| T6.5 | Load sanity: 1k tx mempool + mining time check; document limits | Numbers in README |

## Phase 7 — Deployment & CI/CD (1–2 days)
| ID | Task | Done when |
|---|---|---|
| T7.1 | WSGI entrypoint (gunicorn/waitress); **1 worker per node** documented (chain state is per-process); `/healthz` + `/readyz` | Boots via WSGI locally |
| T7.2 | `Dockerfile` + `docker-compose.yml` with 3 nodes, shared network, volume mounts, env wiring | `docker compose up` shows 3 synced nodes |
| T7.3 | Render/Railway/Fly.io single-node deploy with persistent disk; primary URL live | Public demo URL + seeded demo election |
| T7.4 | GitHub Actions: ruff/flake8, pytest + coverage, pip-audit, Docker build check | CI badge green |
| T7.5 | Observability: structured logs, `/api/status` metrics, optional JSON access log | Logs trace a vote from submit to block |

## Phase 8 — Docs & Resume Polish (1 day)
| ID | Task | Done when |
|---|---|---|
| T8.1 | Rewrite `README.md` to match reality: architecture diagram, multi-node demo, API, threat model, real screenshots, live URL, CI badges | No fictional claims left |
| T8.2 | `docs/DESIGN.md` with consensus, crypto, reorg, state machine diagrams; demo script for interviews | Can explain every component in 5 min |
| T8.3 | LICENSE, CONTRIBUTING, `.env.example`, release tag `v1.0` | Repo is presentable |

---

## Milestones
- **M1 (Phases 0–1):** Single-node real blockchain with signatures, PoW, merkle proofs, crash-safe storage.
- **M2 (Phases 2–3):** Multi-node consensus + election entirely on-chain.
- **M3 (Phases 4–5):** Full UI, APIs, security hardening.
- **M4 (Phases 6–8):** Tests, CI, Docker, live deployment, polished docs.

## Resume Talking Points
- "Implemented a pure-Python ECDSA (secp256k1) signed transaction layer and PoW blockchain with difficulty retargeting and Merkle inclusion proofs — no crypto or web3 dependencies."
- "Built a multi-node P2P network (gossip, chain sync, longest-valid-chain reorgs) with deterministic state replay."
- "Modeled election governance on-chain (eligibility, candidates, lifecycle) with nullifier-based double-vote prevention across forks."
- "Containerized 3-node cluster, deployed single-node demo with persistent storage, CI with adversarial test suite."
