<div align="center">

<img src="assets/favicon.svg" width="72" height="72" alt="BallotChain mark" />

# BallotChain

**An election you can verify.**

Signed ballots. Sealed blocks. Open proof. A cryptographic election studio that runs entirely in your browser.

[**Live demo →**](https://klrajput.github.io/blockchain-voting-system/) · [Security model](docs/SECURITY.md) · [Architecture](docs/ARCHITECTURE.md) · [Testing](docs/TESTING.md)

[![CI & Pages](https://github.com/klrajput/blockchain-voting-system/actions/workflows/pages.yml/badge.svg?branch=main)](https://github.com/klrajput/blockchain-voting-system/actions/workflows/pages.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-5ee7f7.svg)](LICENSE)
[![Runtime dependencies: 0](https://img.shields.io/badge/runtime%20dependencies-0-8b6cff.svg)](#zero-runtime-dependencies)

<img src="docs/screenshots/landing.png" width="100%" alt="BallotChain landing page: an election you can verify" />

</div>

> **What this is.** BallotChain is a fully working, browser-local election demonstration built on real Web Crypto: ECDSA P-256 ballot signatures, a SHA-256 proof-of-work chain, Merkle roots and proofs, AES-GCM-encrypted voter keys, a hash-chained audit trail, role-gated officials and an offline-verifiable public ledger export.
>
> **What this is not.** It is not binding public-election infrastructure. Roles and storage live in the browser and can be bypassed by anyone with full control of the device. The trust model and its honest limits are documented below and in [`docs/SECURITY.md`](docs/SECURITY.md).

---

## Why this rebuild

The original repository was a Flask + SQLite prototype. It looked like a blockchain, but its “signature” was a SHA-256 hash of public vote fields, the voter private key was never used, admin and officer passwords were hard-coded, and the Flask secret key had a default. The chain was a local JSON file and the only verifier was the app itself.

This rebuild keeps the original prototype in [`legacy/flask/`](legacy/flask/) for provenance and replaces the live project with a static, zero-build, zero-runtime-dependency **BallotChain** that does the cryptography for real:

| | Original Flask prototype | BallotChain 2.0 |
|---|---|---|
| Ballot authenticity | SHA-256 hash of public fields | **ECDSA P-256** signature over a canonical payload; address derived from the public key |
| Voter key storage | Not used | AES-GCM-256 encrypted with a PBKDF2-SHA-256 key (**210,000 iterations**) |
| Ledger | Local JSON file, one instance | SHA-256 block chain with PoW, Merkle roots, proofs and tamper detection |
| Verification | Server-side only | Live re-run in the browser **and** offline verification of an exported public ledger |
| Duplicate votes | Role + database checks | Address-level guard against sealed **and** pending ballots, re-checked by the verifier |
| Audit | Application logs | Hash-chained, tamper-evident audit trail |
| Roles | Hard-coded passwords and cookie sessions | Demo identities with PBKDF2 password records, role-gated state layer, 30-minute memory-only sessions |
| Deploy | Local Flask server | Static GitHub Pages, no server to trust |
| Trade-off | Server-held state, not provably fair | Browser-local demo; not production election infrastructure |

More detail: [`legacy/flask/README.md`](legacy/flask/README.md).

---

## What you can do

**Vote as a constituent**
- Create a voter identity (18+, unique voter ID and email) and get a real ECDSA P-256 keypair. Your private key is encrypted with AES-GCM before it touches storage.
- Sign one ballot from the seeded Student Union 2026 election. One address, one ballot — enforced across mined and pending transactions.
- Watch your ballot seal into a block, download a receipt, and follow it into the ledger. See a Merkle inclusion proof for your transaction.
- Sign out or reload: your key and session are gone from memory.

**Run the election as an officer**
- Open, pause, resume, end and declare the election through a guarded state machine.
- Add candidates while the ballot is open.
- Mine pending ballots into blocks with live nonce/attempt/hash progress.
- Declare only after the pending pool is empty. The declared winner comes from confirmed tallies, not pending ballots.

**Operate as the admin**
- Officer controls, plus mining difficulty (2–4 hex zeros), auto-mine threshold (manual to 5 pending), an encrypted full backup and a demo reset that re-forges keys, ballots and blocks.

**Verify as anyone**
- Explore blocks, ballots, signatures, Merkle roots and proofs; search by block, hash, transaction, voter address or candidate.
- Re-run every chain check from the security centre.
- Run a **non-destructive tamper drill**: clone the chain, silently edit a sealed ballot, and watch verification reject it. The live ledger is untouched.
- Export the public ledger (no identities, emails or private keys), verify it offline in this tab, and watch a single edited byte fail.
- Inspect the hash-chained audit trail: registrations, logins, failed logins, votes, blocks, candidate additions, settings, exports, tamper drills, declarations.

**Design**
- A custom midnight-aurora visual language: Unbounded display type, Plus Jakarta Sans body, Azeret Mono data.
- Animated constellation hero, 3D proof-of-work cubes, a glass ballot card, hash ticker, staggered reveals, count-ups, a mining modal, sealed-ballot pulses, confetti and an animated audit/verification surface.
- Responsive from 390 px phones to wide desktops; respects `prefers-reduced-motion`.
- No UI framework, no CSS framework, no chart library, no image assets — every visual is HTML, CSS, SVG or canvas.

---

## Screenshots

| Ballot | Receipt |
|---|---|
| ![Ballot with a candidate selected](docs/screenshots/ballot.png) | ![Sealed ballot receipt](docs/screenshots/receipt.png) |

| Live count | Declared winner |
|---|---|
| ![Live result count](docs/screenshots/results.png) | ![Declared winner](docs/screenshots/declared.png) |

| Ledger explorer | Security centre |
|---|---|
| ![Ledger explorer](docs/screenshots/ledger.png) | ![Security centre](docs/screenshots/security.png) |

| Control room | Mining proof-of-work |
|---|---|
| ![Officer control room](docs/screenshots/console.png) | ![Mining modal](docs/screenshots/mining.png) |

| Tamper drill | Mobile |
|---|---|
| ![Tamper drill result](docs/screenshots/tamper.png) | <img src="docs/screenshots/mobile.png" width="280" alt="BallotChain on a phone" /> |

The seeded election, voters, candidate names, votes and timestamps are **synthetic demo data**. Every seeded ballot is nevertheless a real signature and every seeded block is really mined in your browser.

---

## Try it

**Live:** <https://klrajput.github.io/blockchain-voting-system/>

### Demo identities

One-click buttons are available on the landing page, in the sign-in sheet and on every access gate. The passwords are intentionally public demo credentials; nothing here is a secret.

| Role | Email | Password | Can do |
|---|---|---|---|
| Voter | `voter@ballotchain.demo` | `Vote#2026` | Cast one signed ballot — this identity has **not** voted in the seed |
| Officer | `officer@ballotchain.demo` | `Officer#2026` | Election lifecycle, add candidates, mine pending ballots |
| Admin | `admin@ballotchain.demo` | `Admin#2026` | Everything an officer can + difficulty, auto-mine, backup, reset |

Seven of the eight seeded voters have already voted. Their ballots form three two-ballot blocks plus one pending ballot, which is why the starting count is 6 sealed / 1 pending and the demo voter is still eligible.

> Sessions are memory-only and expire after 30 minutes; reloading signs you out. The ledger itself is persisted in `localStorage` under `ballotchain:state:v1`.

### Suggested tour

1. **Enter as voter** → pick a candidate → **Sign & cast**. The pending seed ballot plus yours triggers auto-mining at the threshold (2), so a block seals immediately. Capture the receipt, then find the transaction in the ledger.
2. **Results**: confirm turnout, the leading candidate and the verified proof card. Pending ballots are never counted as sealed.
3. **Ledger**: search for a block hash, select a block, inspect signatures and Merkle inclusion proofs.
4. **Security**: re-run verification, then run the tamper drill. Download the public ledger and load it back into the offline verifier. Then edit a candidate id in the JSON and watch it fail.
5. **Enter as officer**: add a candidate, pause/resume, end voting, mine any pending ballots, declare. Declaring routes you to the result page with the winner banner.
6. **Enter as admin**: change difficulty/auto-mine, download the encrypted backup, then reset the demo for a fresh set of keys and blocks.
7. **Register a new voter** and verify that a second ballot from the same identity is refused and that the roll/turnout update.

---

## How it works

```
identity keys ──► signed ballot ──► pending pool ──► Merkle root + PoW block ──► chain
     │                  │                 │                    │                     │
 ECDSA P-256       canonical payload   one-vote guard    SHA-256 mining        append-only links
 AES-GCM key       signature + id      address check     difficulty target     live verification
```

1. **Identity.** Registration/seed generates an ECDSA P-256 keypair. The public key becomes the voter address (`0x` + 40 hex). The private key is encrypted with AES-GCM-256 under a PBKDF2-SHA-256 key derived from the voter's password (210,000 iterations) and a random salt.
2. **Ballot.** The voter signs `{electionId, voterAddress, candidateId, timestamp, nonce}` with ECDSA P-256. The transaction id is a SHA-256 hash of the canonical payload + public key + signature. The public address is bound to the key, so a ballot cannot be moved or edited.
3. **Block.** Pending transactions are hashed into a Merkle root. The block header `{version, index, timestamp, previousHash, merkleRoot, nonce, difficulty}` is mined until its SHA-256 hash starts with the required number of zeros. Each block links to its parent's hash.
4. **Verification.** The verifier re-derives every address, checks every transaction id and ECDSA signature, recomputes every Merkle root and block hash, checks each PoW target and parent link, looks for duplicate voter addresses, checks election/candidate scope, and separately validates the audit hash chain.
5. **Declaration.** Only confirmed (mined) ballots are tallied. Declaring is blocked while ballots are pending. A tie at the top declares no winner rather than picking arbitrarily.

Full details, formats and invariants: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

### The cryptographic primitives

| Primitive | Use | Where |
|---|---|---|
| ECDSA P-256 (Web Crypto) | Ballot signatures and address derivation | `assets/crypto.js`, `assets/ledger.js` |
| SHA-256 | Transaction ids, Merkle tree, PoW block hashes, audit chain, pure-JS fallback/test vector | `assets/crypto.js`, `assets/ledger.js` |
| AES-GCM-256 | Encrypting voter private keys at rest | `assets/state.js` |
| PBKDF2-SHA-256, 210,000 iterations | Password → key encryption key; official password records | `assets/crypto.js` |
| Merkle tree | Per-block transaction commitment + inclusion proofs | `assets/ledger.js` |
| Proof-of-work | SHA-256 mining to a hex-zero target (2–4 by default 3) | `assets/ledger.js` |

No bespoke cryptographic construction is used for signatures or encryption; those come from the browser's Web Crypto implementation. The hash chain, Merkle tree and audit chain are straightforward, documented compositions of SHA-256.

---

## Trust model (read this)

BallotChain is **provably consistent**, not **provably democratic**.

- **What the cryptography gives you:** a ballot cannot be altered or moved to another address without breaking its signature; a block cannot be edited without breaking its Merkle root, hash or PoW; history cannot be rewritten without re-mining every later block; the audit trail cannot be edited without breaking its hash chain; a public ledger can be checked by anyone without trusting this app or its author.
- **What the browser cannot give you:** an independent guarantee that one person has one identity (the demo roll is synthetic), that the device or its `localStorage` is uncompromised, that an official does not abuse their role, that votes are coercion-free, or that a malicious page script is not overriding client-side role checks. Anyone with full control of this device can edit storage or call functions directly. These are precisely the things a binding public election must provide with independent trustees, a public or threshold-operated ledger, an audited voter roll, secure client software, coercion protections and legal oversight.
- **No server, no account, no analytics.** The app has no backend and sets no cookies. The only third-party request is the Google Fonts stylesheet/font files; remove the two font `<link>` tags in `index.html` for a fully self-contained deployment with system fonts.
- **In-browser throttle.** Failed logins are throttled at 5 attempts / 60 seconds using an in-memory map. It is a UX speed bump, not an authentication control; reloading clears it. The real protections are the cryptographic key checks and the honest limitation above.

The security centre shows the same checks and the same boundary. See [`docs/SECURITY.md`](docs/SECURITY.md) for the full threat model, the original prototype's defects and what was changed.

---

## Quick start

No build step, no runtime dependencies. Any static file server works.

```bash
git clone https://github.com/klrajput/blockchain-voting-system.git
cd blockchain-voting-system
npm run serve          # python3 -m http.server 8097
# open http://127.0.0.1:8097/
```

Or use your own static server, e.g. `npx serve .`. Use `localhost` or HTTPS — Web Crypto is not available on plain HTTP origins other than localhost.

### Tests

Node 20+ (built-in test runner; no install needed):

```bash
npm test
# node --test tests/*.test.mjs
```

**38 unit tests** cover:

- SHA-256 test vectors, canonical JSON, address derivation, PBKDF2, ECDSA sign/verify, AES-GCM round-trip and failure cases (`tests/crypto.test.mjs`).
- Vote signing and tamper detection, Merkle roots/proofs, PoW mining and progress, chain verification (links, hashes, PoW, roots, signatures, duplicates, scope), tallies, tamper drill, public export containment (`tests/ledger.test.mjs`).
- Seeded election integrity, encrypted key storage, demo authentication, session expiry, role gates, registration validation, one-vote enforcement, manual and auto mining, lifecycle transitions, candidate/setting management, audit chain tampering, declaration/tie/empty-count/pending rules, exports and backup, storage round-trip (`tests/state.test.mjs`).

Browser flows were also exercised in Chrome with Playwright: voter cast/receipt, officer lifecycle, candidate addition, manual mining, admin settings/backup/reset, tamper drill, ledger search, public-ledger upload (valid and tampered), registration validation, reload persistence, sign-in lockout, mobile layout and navigation. See [`docs/TESTING.md`](docs/TESTING.md).

### Zero runtime dependencies

`package.json` has **no dependencies or devDependencies**. All application code is vanilla ES modules; all visuals are CSS/SVG/canvas; the only external asset is Google Fonts (optional). CI only needs Node.

---

## Repository layout

```
.
├── index.html                 # shell, dialogs, hero, footer
├── assets/
│   ├── app.js                 # views, routing, auth, actions, mining modal, file verification
│   ├── crypto.js              # SHA-256, PBKDF2, ECDSA P-256, AES-GCM, addresses, canonical JSON
│   ├── ledger.js              # transactions, Merkle tree, PoW, chain verification, tallies, tamper drill
│   ├── state.js               # seed, identities, auth, election state machine, audit, export, verification
│   ├── animations.js          # constellation canvas, count-ups, confetti
│   ├── styles.css             # aurora glass design system, 3D cubes, motion, responsive
│   └── favicon.svg
├── tests/                     # Node test runner suites (38 tests)
├── docs/
│   ├── ARCHITECTURE.md        # data model, flows, invariants, extension points
│   ├── SECURITY.md            # threat model, original defects, hardening, limits
│   ├── TESTING.md             # automated + browser verification notes
│   ├── THIRD_PARTY_NOTICES.md # fonts and provenance
│   └── screenshots/
├── legacy/flask/              # archived original prototype (not built or deployed)
├── .github/workflows/pages.yml# unit tests + GitHub Pages deployment
└── README.md
```

### State and formats

- `localStorage["ballotchain:state:v1"]` holds election metadata, candidates, identities (password records / encrypted voter keys + public keys), blocks, pending transactions and the audit trail. It contains **no plaintext private keys**.
- Session objects, decrypted private keys and login-throttle state live **only in memory**.
- Public ledger export (`ballotchain-public-ledger`, version 1) contains the election summary, candidates and blocks — no identities, emails, voter IDs, password records or encrypted private keys.
- Backup export (`ballotchain-backup`, version 1) requires admin and contains the full state, including encrypted keys; keep it offline.

---

## Election rules encoded in the app

- **Registration:** full name 2–80 chars; valid email; voter ID 6–20 chars (`A–Z`, `0–9`, `-`); at least 18 years old; password ≥ 8 chars with a letter and a digit; unique email and voter ID; registration closed once voting ends or is declared.
- **Voting:** voter role only; election must be `open`; candidate must exist; one ballot per address across mined and pending transactions; ballot is signed with the voter's decrypted key.
- **Mining:** auto-mine when pending count reaches the threshold (seed: 2; configurable 0–5); officers/admins can always mine manually; difficulty 2–4; block links to parent; PoW enforced.
- **Lifecycle:** `draft → open → paused ⇄ open → ended → declared` with only the listed transitions; end/declare require officer or admin; declare requires an empty pending pool.
- **Declaration:** confirmed counts only; ties produce no winner (`winnerId: null`) and the result page says so.
- **Roles:** officer/admin actions re-check the session role in `assets/state.js`, not just in the UI; voter sessions cannot call control actions. (Client-side caveat above still applies.)

---

## Deployment

GitHub Pages via GitHub Actions:

1. Push to `main`.
2. `.github/workflows/pages.yml` runs the 38 unit tests on Node 20 and 22.
3. On success (push to `main` only), it uploads the repository root and deploys with `actions/deploy-pages`.
4. The site is live at <https://klrajput.github.io/blockchain-voting-system/> (static root, `.nojekyll`, no build step, no base-path configuration).

All application paths are relative, so the same files work at a domain root or a project subpath. The legacy Flask prototype is served as inert files under `/legacy/flask/`; it is not executed and has no backend.

To deploy elsewhere: upload the repository root (or `index.html`, `assets/`, `docs/screenshots/`, `legacy/` if you want archive links) to any static host with HTTPS.

---

## Limitations and non-goals

- Not a production or binding election system. Do not use it to run a real election.
- Single-browser, local-only ledger. There is no peer-to-peer network or independent miner; the “chain” is one client's append-only log with real PoW, not a consensus network.
- `localStorage` is not a secure enclave. A compromised browser profile can read or modify stored state; the verifier will catch inconsistent tampering, but a determined local attacker can replace both the app and the data.
- The demo voter roll, identities, candidate names, votes and timestamps are synthetic. Demo passwords are public by design.
- The in-memory login throttle and session expiry are client-side UX controls; they are bypassable by reloading/clearing storage or using devtools.
- Google Fonts is an external dependency at view time; see the trust section for how to remove it.
- The original Flask app is archived, not maintained, tested in CI, or deployed. It still contains its historical hard-coded demo credentials; do not deploy it.

---

## Credits

- **Build, rebuild and documentation:** Karan Lodhi ([@klrajput](https://github.com/klrajput)).
- **Original Flask prototype:** Dhruv Bhadhotiya ([@dhruvbhadhotiya](https://github.com/dhruvbhadhotiya)) — archived under [`legacy/flask/`](legacy/flask/). The original commit is preserved.
- **Fonts:** Unbounded, Plus Jakarta Sans and Azeret Mono via Google Fonts under the SIL Open Font License. See [`docs/THIRD_PARTY_NOTICES.md`](docs/THIRD_PARTY_NOTICES.md).

All new code and commits in this repository are authored by `klrajput`; there are no bot or AI co-author trailers. See the commit history.

## License

[MIT](LICENSE) © 2026 Karan Lodhi. The archived original prototype is included for provenance; see its original README and the notices file.
