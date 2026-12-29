# BallotChain architecture

This document describes how the browser-local election studio is put together: data shapes, cryptographic composition, state transitions, verification logic and the boundaries of the design. For the threat model and the original prototype's defects, read [`SECURITY.md`](SECURITY.md) first.

## 1. Goals

- Make the **chain of custody** of a vote real and inspectable: a signed ballot → a Merkle commitment → a mined block → a linked chain → an independently verifiable export.
- Keep the app **serverless and dependency-free**: static files, vanilla ES modules, Web Crypto, no build step, no backend.
- Offer three complete role experiences — voter, officer, admin — plus public verification.
- Disclose the trust boundary instead of hiding it behind “blockchain” language.
- Make the interface feel alive: a midnight-aurora design with 3D proof-of-work cubes, a constellation hero, a live mining modal, staggered reveals, count-ups and confetti. All motion is CSS/canvas and honors `prefers-reduced-motion`.

## 2. Non-goals

- A distributed consensus network, peer-to-peer replication or independent mining. There is one client and one local chain.
- Binding public elections, identity proofing, ballot secrecy against a coercer with device access, or coercion resistance.
- Server-side authentication or authority. Roles are a client-side state-layer guard; see the trust boundary.
- Production operational concerns (HSM/KMS, threshold keys, monitoring, multi-tenant storage).

## 3. Runtime topology

```
Browser tab
├── index.html                    static shell: topbar, view root, dialogs, toast host, confetti canvas
├── assets/styles.css             design system and motion
├── assets/app.js                 routing, views, events, auth flow, mining modal, file verify, downloads
├── assets/animations.js          hero constellation canvas, count-ups, confetti
├── assets/state.js               demo seed, auth, roles, election machine, audit, exports, verifyState
├── assets/ledger.js              transactions, Merkle tree, PoW mining, chain verifier, tallies, tamper drill
├── assets/crypto.js              SHA-256, canonical JSON, PBKDF2, ECDSA P-256, AES-GCM, address
└── localStorage["ballotchain:state:v1"]
```

There is no server process, no API request, no cookie and no analytics. The only network request at runtime besides the document and its same-origin assets is Google Fonts (optional; see the README).

Module dependency direction is acyclic:

```
crypto.js ◄── ledger.js ◄── state.js ◄── app.js
               │              ▲
               └──────────────┘  (app imports ledger's Merkle helpers for proof display)
animations.js ◄── app.js
```

`crypto.js` has no application-state knowledge. `ledger.js` is pure with respect to app state: it creates, hashes, mines and verifies values; state mutators live in `state.js`. `app.js` never reimplements a check; it calls `verifyState` / `verifyPublicLedger` / `tamperDrill`.

## 4. Data model

All objects are JSON-serializable. `state` is the single persisted object.

```jsonc
// localStorage["ballotchain:state:v1"]
{
  "version": 1,
  "app": "BallotChain",
  "election": {
    "id": "election-2026",
    "title": "Student Union 2026",
    "subtitle": "One vote, signed and sealed.",
    "position": "President",
    "status": "open",                 // draft | open | paused | ended | declared
    "createdAt": 0, "opensAt": 0, "closesAt": 0, "updatedAt": 0,
    "difficulty": 3,                  // hex zeros; 2..4 via admin; 0..6 supported by miner
    "autoMineThreshold": 2,           // 0 = manual; 1..5
    "declaredAt": null,
    "winnerId": null
  },
  "candidates": [
    { "id": "c-horizon", "name": "Maya Chen", "party": "Horizon Union",
      "tagline": "A clearer campus, built in the open.", "color": "#5ee7f7", "initials": "MC" }
  ],
  "identities": [
    // Official: PBKDF2 password record
    { "id": "role-admin", "role": "admin", "name": "Ishita Rao",
      "email": "admin@ballotchain.demo", "passwordHash": { "algo": "PBKDF2-SHA-256", "salt": "…", "iterations": 210000, "hash": "…" } },
    // Voter: public key + AES-GCM-encrypted private key; never plaintext
    { "id": "voter-…", "role": "voter", "name": "Aarav Sharma", "email": "voter@ballotchain.demo",
      "voterId": "BC-2026-0001", "dob": "2003-04-12", "address": "0x…40 hex",
      "publicKey": { "kty": "EC", "crv": "P-256", "x": "…", "y": "…" },
      "encryptedPrivateKey": { "algo": "AES-GCM-256", "kdf": "PBKDF2-SHA-256", "iterations": 210000,
                               "salt": "base64", "iv": "base64", "ciphertext": "base64" },
      "createdAt": 0 }
  ],
  "blocks": [ /* genesis + mined blocks */ ],
  "pending": [ /* signed vote transactions not yet mined */ ],
  "audit": [ /* hash-chained events */ ],
  "meta": { "seededAt": 0, "demo": true }
}
```

### 4.1 Vote transaction

```jsonc
{
  "electionId": "election-2026",
  "voterAddress": "0x…40 hex",          // derived from publicKey
  "candidateId": "c-voice",
  "timestamp": 1800000000000,
  "nonce": 0,
  "publicKey": { "kty": "EC", "crv": "P-256", "x": "…", "y": "…" },
  "signature": "base64 DER ECDSA signature",
  "id": "0x…64 hex"                     // sha256(canonical({payload, publicKey, signature}))
}
```

The **signed payload** is exactly `{electionId, voterAddress, candidateId, timestamp, nonce}`. The public key and signature are not signed; they are committed to by the transaction id, and the verifier checks that the public key derives the address. A transaction may include the public key without a privacy leak beyond linkability of that voter's address — the ledger contains no name, email, voter ID or date of birth.

### 4.2 Block

```jsonc
{
  "version": 1,
  "index": 4,
  "timestamp": 1800000000000,
  "previousHash": "…64 hex",
  "transactions": [ /* vote transactions */ ],
  "merkleRoot": "…64 hex",              // sha256("") for empty; see §5.4
  "nonce": 178,
  "difficulty": 3,
  "hash": "…64 hex",                    // sha256(canonical(header fields))
  "attempts": 179                      // present on freshly mined blocks; not part of the header hash
}
```

The header hash commits to `version, index, timestamp, previousHash, merkleRoot, nonce, difficulty`. `transactions` are not directly in the header; they are committed to through the Merkle root. `attempts` is informational and excluded from the hash.

The genesis block has `index: 0`, `previousHash: "0" × 64`, no transactions and `merkleRoot: sha256("")`. Seeded genesis is mined at the election difficulty.

### 4.3 Audit event

```jsonc
{
  "index": 21,
  "at": 1800000000000,
  "actor": "0x… or official email or 'system' or 'public'",
  "role": "voter | officer | admin | protocol | unknown | public",
  "action": "vote_cast | block_mined | registration | login | login_failed | logout | election_pause | election_resume | election_end | election_declare | candidate_added | setting_updated | ledger_exported | backup_exported | tamper_drill | demo_seeded",
  "detail": "human-readable summary",
  "prevHash": "…64 hex",                // previous entry hash, or 64 zeros for index 0
  "hash": "sha256(canonical({index, at, actor, role, action, detail, prevHash}))"
}
```

Audit entries are append-only in normal operation. `verifyAudit` recomputes each entry, checks `index`, `prevHash` linkage and `hash`. A rewritten entry breaks its own hash and the `prevHash` of the next entry.

### 4.4 Session (memory only)

```jsonc
{
  "id": "voter-…", "role": "voter", "name": "Aarav Sharma",
  "email": "voter@ballotchain.demo", "address": "0x…", "voterId": "BC-2026-0001",
  "privateJwk": { "kty": "EC", "crv": "P-256", "x": "…", "y": "…", "d": "…" },
  "createdAt": 0, "expiresAt": 0           // 30 minutes
}
```

Officials' sessions have `privateJwk: null`. Sessions are never persisted. Reloading constructs a fresh app and signs you out. Expired sessions are rejected in `requireSession` and also cleared by a 20-second timer in `app.js`.

### 4.5 Exports

- **Public ledger** (`format: "ballotchain-public-ledger"`, `version: 1`): election summary, candidates (public fields), blocks. Contains signed ballots and public keys only. Verified by `verifyPublicLedger`, which calls the same `verifyChain`.
- **Receipt** (`format: "ballotchain-receipt"`): the voter's transaction plus candidate display fields and block location, downloaded from the ballot view. Local file; not part of the ledger.
- **Encrypted backup** (`format: "ballotchain-backup"`, `version: 1`): full state under `state`, including identity records and encrypted voter keys. Admin only. Keep offline.

## 5. Cryptographic composition

### 5.1 SHA-256 and canonical JSON

`assets/crypto.js` provides `sha256Hex(message)`, a synchronous, dependency-free SHA-256 used for transaction ids, Merkle nodes, block hashes, audit entries and seeded addresses. Web Crypto's SHA-256 is also available but the synchronous pure-JS implementation simplifies deterministic composition; it is tested against known vectors (empty, `abc`, long strings and 1,000 × `a`).

`canonicalJson(value)` recursively emits object keys in sorted order, preserves array order, uses `JSON.stringify` for primitives and rejects `undefined`/`NaN` (they become `null` via JSON). All signed hashed structures are built from explicit field objects, so key-order ambiguity is eliminated. Transactions and exports are plain JSON; verify from the raw field values.

### 5.2 ECDSA P-256 and addresses

- `generateVoterKeys()` → `crypto.subtle.generateKey({name: "ECDSA", namedCurve: "P-256"}, true, ["sign", "verify"])` → public/private JWK. The private JWK's `key_ops` is normalized to `["sign"]`.
- A ballot signature is `ECDSA` / `SHA-256` over `canonicalJson(payload)`, encoded as base64 of the raw `ArrayBuffer` signature. Web Crypto returns the raw fixed-width signature (IEEE P1363 r‖s in current browsers); it is stored and verified as opaque bytes through Web Crypto, not DER-parsed by the app.
- The voter address is `"0x" + sha256Hex("ballotchain:voter:v1:" + canonicalJson(cleanPublicJwk(publicJwk))).slice(0, 40)`. `cleanPublicJwk` keeps only `kty`, `crv`, `x`, `y` (and `ext`? no; only public coordinates).
- Verification re-derives the address from the supplied public key, checks it equals `voterAddress`, recomputes the transaction id, and verifies the signature. Any change to the payload, public key or signature changes the id and/or fails the signature.
- `publicKeyId` is a short display fingerprint of the public key; not a security boundary.

### 5.3 Key encryption and password records

Voter private keys are encrypted at rest:

```
password ──PBKDF2-SHA-256(password, random salt, 210,000)──► 256-bit AES key
AES-GCM-256(key, random 12-byte IV, AAD="ballotchain:voter-key:v1") ──► ciphertext + tag (base64)
```

`encryptPrivateKey()` stores `{algo: "AES-GCM-256", kdf: "PBKDF2-SHA-256", iterations, salt, iv, ciphertext}`. The AAD binds the ciphertext to the app's key context. `decryptPrivateKey()` returns the JWK or `null` on wrong password/tamper. Unique salts and IVs are generated per key.

Officials use PBKDF2 password records (`hashPassword`/`verifyPassword`) with a random 16-byte salt and 210,000 iterations. The seed uses the same primitive; the demo passwords are public by design.

All demo voters share `Vote#2026` because the seed is a guided demo; their keys and salts are distinct. A real deployment must not do this.

### 5.4 Transactions and the Merkle tree

- Transaction id: `"0x" + sha256Hex(canonicalJson({...payload, publicKey: cleanPublicJwk(publicKey), signature}))`.
- Merkle leaf: `sha256Hex(canonicalJson(transaction))` — this includes the transaction id as a field, so it commits to the full transaction object.
- Pair hash: `sha256Hex(leftHex + rightHex)` (hex string concatenation, then hash).
- Odd layers duplicate the last node (Bitcoin-style).
- Empty tree root is `sha256("")`.
- `merkleProof(transactions, index)` returns `{leaf, proof: [{hash, side}], root}`; `verifyMerkleProof` folds the proof from the leaf up and compares the root.
- The chain verifier recomputes the root from `block.transactions` and compares it to `block.merkleRoot`. It also recomputes the block hash from the header, so an edited transaction breaks the root and (if the root is also edited) the hash and/or PoW unless the attacker redoes the work and updates every later link.

Note: `computeMerkleRoot` and proof verification use the same leaf derivation; the UI displays inclusion proofs per transaction and verifies them against the stored root.

### 5.5 Blocks and proof-of-work

Block header fields (canonical): `version, index, timestamp, previousHash, merkleRoot, nonce, difficulty`.

```
hash = sha256Hex(canonicalJson(header))
valid PoW ⇔ hash.startsWith("0".repeat(difficulty))
```

`mineBlock(block, difficulty, {onProgress, startNonce, chunkSize})` iterates nonces from 0, recomputes the hash, and returns a block with `hash` and `attempts`. It yields to the event loop every `chunkSize` attempts (default 400) so the mining modal and the page stay responsive. `onProgress` receives `{nonce, attempts, hash, difficulty, done}`. Difficulty is clamped 0–6 by the miner; the admin UI exposes 2–4; seeded difficulty is 3.

`createNextBlock` builds a candidate from the current chain tip, the pending transactions and the configured difficulty. Mining is entirely local; there is no difficulty adjustment, no network propagation and no peer consensus. Changing history requires re-mining every later block, but a local attacker can do that because there is no independent work; the verifier still exposes any inconsistency relative to the stored chain, and an external anchor (not implemented) would be needed to prevent a full rewrite. This is the single biggest difference between this demo and a real chain.

### 5.6 Audit chain

`appendAudit` links each entry to the previous entry's hash. Entry hash input: `{index, at, actor, role, action, detail, prevHash}`. `verifyAudit` recomputes all of them. Audit events are created for: seed, registrations, logins, failed logins, logouts, votes, blocks, candidate additions, settings, ledger exports, backup exports, tamper drills and lifecycle transitions.

Audit entries are not included in block PoW; they are a separate tamper-evident log. A local attacker can rewrite both the audit chain and the blocks; the verifier will catch inconsistencies *within* each structure, and the exported public ledger omits the audit trail (verification of an export covers the chain only).

## 6. Verification

`verifyChain(blocks, {electionId, candidateIds})` returns `{valid, issues, checks}` and does not stop at the first failure. For every block it checks:

1. `index` equals the array position; genesis has `previousHash` of 64 zeros and no transactions.
2. Each non-genesis `previousHash` equals the previous block's `hash`.
3. Recomputed Merkle root equals `block.merkleRoot`.
4. Recomputed header hash equals `block.hash`.
5. The hash starts with `difficulty` zeros; difficulty is an integer 0–6; timestamp is finite.
6. Every transaction passes `verifyVoteTransaction` (shape, derived address, tx id, ECDSA signature). Failures are reported by code (`bad-signature`, `id-mismatch`, `address-mismatch`, …).
7. Every transaction's `electionId` matches (if provided) and `candidateId` is known (if provided).
8. No `voterAddress` appears twice, including across blocks.

`checks` exposes counts (`blocks`, `transactions`, `signaturesValid`, `signaturesInvalid`, `powValid`, `powInvalid`, `merkleValid`, `merkleInvalid`, `linksValid`, `linksInvalid`, `noDoubleVotes`, `electionMatches`, `candidatesValid`).

`verifyState(state)` composes `verifyChain` with `verifyAudit` and returns `{valid, chain, audit, checkedAt, summary}`. This is what boots the app, updates the hero "Valid" chip, the results proof card and the security centre, and gates the "chain verified" labels.

`verifyPublicLedger(data)` checks the export format and runs `verifyChain` with the exported election id and candidate ids. A tampered export fails signature/merkle checks; a junk file returns a friendly error.

### 6.1 The tamper drill

`runTamperDrill(blocks, {electionId, candidateIds, replacementCandidateId})`:

1. Deep-clones the blocks.
2. Finds the first non-genesis block with a transaction.
3. Changes that transaction's `candidateId` to `replacementCandidateId` without re-signing or re-mining.
4. Runs `verifyChain` on the clone (the replacement candidate is added to the allowed set so the drill isolates the cryptographic checks).
5. Returns `{blockIndex, txIndex, txId, originalCandidateId, tamperedCandidateId, detected, report}`.

The original `state.blocks` is never mutated; the UI toasts and records the drill in the audit trail. The expected failures are `merkle-root`, `bad-transaction` (id/signature) and, if the attacker also edits the root, `hash-mismatch`/`proof-of-work`/`broken-link` downstream. The unit tests assert the current set.

### 6.2 Duplicate-vote and scope guards

- `hasVoted(blocks, pending, address)` scans every block and the pending pool.
- `castVote` checks before signing and again after signing (against a concurrent tab having advanced the same address) before appending to pending.
- `verifyChain` independently flags duplicate addresses. A duplicate transaction can only be inserted by bypassing the app; the verifier catches it.
- `tallyVotes` counts only transactions in blocks after genesis and only addresses present in the pending pool separately. Unknown candidate ids are ignored in the count; the verifier flags them.

## 7. State machine and flows

### 7.1 Election status

```
draft ──start──► open ──pause──► paused ──resume──► open
                  │                 │
                  └──────end────────┴──────► ended ──declare──► declared
```

- `draft` is supported by the state layer (`start`) and displayed by the timeline; the seeded election starts `open`.
- `setElectionStatus` validates the transition, role (officer/admin), session expiry and — for `declare` — an empty pending pool.
- `declare` computes `tallyVotes` from confirmed blocks only, uses `leaderFromCounts`, and sets `winnerId` only when there is a unique top count above zero. A tie or an empty count sets `winnerId: null`; the audit detail says so.
- End and declare ask for browser confirmation in the UI; the state layer is authoritative regardless.
- Candidates can be added until the election is ended or declared.

### 7.2 Voting flow

1. `castVote(state, {session, candidateId, now, onProgress})`:
   - `requireSession(session, ["voter"], now)` → expiry and role.
   - Election must be `open`; candidate must exist; address must not already be in blocks or pending.
   - Build `createVoteTransaction` from the session's decrypted private JWK and the voter's stored public key (looked up by address); timestamp `now`, nonce 0.
   - Re-check `hasVoted` after signing; append to `pending`; audit `vote_cast`.
   - If the auto-mine threshold is > 0 and pending length ≥ threshold, call `minePendingInternal` (which mines into the next block, clears pending and audits `block_mined`). Progress is forwarded to the mining dialog.
   - Return `{tx, block, mined, receipt}`.
2. The UI opens the mining dialog on the first progress callback only if mining occurs, holds the completed state briefly, then renders the receipt, fires confetti and refreshes verification.
3. If auto-mine is off/threshold not reached, the ballot stays pending and the receipt says so; an officer or admin can mine later.

`buildReceipt` includes the candidate display fields, block location, signature, public key and transaction id. The UI computes the Merkle proof from the stored block.

### 7.3 Mining flow

`minePendingInternal` builds the next block from `pending`, mines at `election.difficulty`, pushes the mined block, clears pending, and audits `block_mined`. `minePending` requires an officer/admin session and a non-empty pending pool. The mining dialog shows nonce, attempts, target and the live hash; the final state stays visible for ~950 ms before closing so the animation is perceivable even when SHA-256 finds the target quickly.

Auto-mining uses the same path inside `castVote`; the UI opens the dialog on the first progress event. `onProgress` is invoked every `chunkSize` attempts and on success, so if a target is found within the first chunk the dialog opens in its "Target found" state.

### 7.4 Registration and login

- `validateRegistration`: name 2–80, email regex and ≤120, voter ID 6–20 uppercase alnum/dash, age ≥ 18 computed from DOB in UTC, password ≥ 8 with a letter and a digit.
- `registerVoter`: validation, election not ended/declared, unique email (all roles), unique voter ID among voters; generates keys, encrypts private key, stores identity, audits `registration`, returns the public identity + private JWK for the immediate session.
- `authenticate`: looks up by lowercased email. Voter: decrypt private key with the supplied password; failure → invalid. Official: `verifyPassword` against the PBKDF2 record. Returns `{ok, session}`; no distinction between unknown email and wrong password.
- `app.js` wraps this with a 5-attempt/60s in-memory lockout, `login_failed` audit entries, a 30-minute memory session and an expiry timer. Demo one-click login uses the same `doLogin` path as the form; switching identities ends the current session first and audits the logout.
- Signing out clears the session, audits `logout`, refreshes verification and re-renders the current view (a console view falls back to the officials-only gate).

### 7.5 Audit lifecycle

The seed builds an audit chain in chronological story order: seed, registrations, then votes and blocks, then the pending ballot. Every mutation in `state.js` appends an audit entry. `verifyState` re-verifies both chain and audit after every mutation in the UI (`refreshVerification`). Exports of the public ledger and backup append their own audit events. The tamper drill appends an event after computing its result.

One subtlety: a registration's `createdAt` in the seed is before the seed's `demo_seeded` timestamp for later voters, so audit timestamps are not strictly monotonic even though the hash chain is valid. Timestamps are informational; the chain linkage and hashes are what `verifyAudit` enforces. New runtime events use `Date.now()`.

## 8. UI architecture

### 8.1 Routing and rendering

- Hash routes: `#/home`, `#/vote`, `#/results`, `#/chain`, `#/security`, `#/console`; unknown routes render home.
- `renderView({scroll})` composes a template string for the current route, injects it into `#view-root`, updates the topbar, runs count-ups and (on home) starts the hero canvas. Hash navigation scrolls to top; post-action re-renders preserve scroll.
- The topbar is static HTML with dynamic slots for the election status, auth chip and mobile menu. The console nav link is hidden unless the session is officer/admin.
- Forms use native semantics and a small event-delegation layer (`click`, `submit`, `input`, `change`, `keydown`). Every action is a `data-action`; no inline handlers are injected.
- All user-controlled strings are escaped with `esc()` before interpolation into HTML (names, parties, tags, audit details, file/error messages). Candidate colours are validated against `^#[0-9a-f]{6}$` before use in CSS variables; accent style values come from a fixed palette or validated input.
- Auth and mining use native `<dialog>` elements. The mining dialog blocks escape/backdrop close while mining. Auth can be closed via X, backdrop, “Back to the election” or Escape.

### 8.2 Views

- **Home:** animated constellation canvas, 3D cubes and ballot/latest-block cards, ticker, candidate grid, four-step explainer, security banner, demo identity panel. All counts come from `electionSummary`/`getTallies`; no hard-coded numbers.
- **Vote:** access gate for anonymous/official sessions; ballot with radio-like options and a sticky summary; receipt with transaction, address, block, signature, Merkle proof and chain status; paused/ended/declared closed states; footer stats.
- **Results:** live tally rows sorted by confirmed count, bars scaled to the leader, turnout donut, proof card, winner banner when declared, pending-ballot callout when relevant. Confetti fires once per declaration date when the results view mounts.
- **Ledger:** stats, search across blocks/transactions, horizontal block rail, selected block detail with hashes, Merkle root, nonce, difficulty, and per-transaction signature/public-key/inclusion proof; pending pool with officer/admin mining.
- **Security:** status hero, eight check rows, non-destructive tamper drill with issue list, offline ledger file verification, audit trail list, architecture cards, honest-boundary callout.
- **Console:** gate for non-officials; election timeline and lifecycle actions; pending pool; add-candidate form; admin settings, encrypted backup and reset; count snapshot. Every action refreshes verification and the audit chain.
- **Topbar:** election pill, nav, auth chip/sign-out, mobile menu.

### 8.3 Motion and accessibility

- CSS custom properties drive the palette; reveal animations use `--delay`; bars use `growBar`; the winner banner glows; the mining ring spins; the hero canvas is a lightweight node constellation with mouse parallax; confetti is a short-lived particle burst.
- `prefers-reduced-motion: reduce` disables animation/transition durations, stops the ticker and hero animation, and renders counters immediately. The hero canvas draws a static frame instead of looping.
- Buttons and controls are real `<button>`/`<a>`/form elements with visible focus styles, labels, `aria-label`s on icon-only controls, `aria-expanded` on the mobile toggle, `role="radiogroup"`/`role="radio"` on ballot options, and live regions for toasts. Dialog semantics come from `<dialog>`.
- Responsive breakpoints at 1120, 980, 720 and 380 px: topnav collapses to a mobile menu; hero becomes a single column; candidate/step grids stack; console/security/results columns collapse; ballots and receipts go full-width; modals fit the viewport.
- The hero canvas and confetti are decorative and canvas-confetti respects reduced motion; they do not carry information absent from the DOM.

## 9. Error handling

- State-layer functions throw `BallotError(message, code)` for expected failures (expired session, forbidden role, already voted, registration closed, bad transition, pending ballots, validation, etc.). The UI catches and toasts the message; session-expired errors end the session, refresh the view and reopen sign-in.
- Crypto failures while signing map to a user-facing “could not sign” error; a missing voter public key is treated the same way.
- Verification never throws for malformed chain data; `verifyChain` reports issues where it can and `verifyState` reports an invalid result. Corrupt/wrong-version localStorage is rejected by `loadState`, which causes a fresh demo seed.
- File verification rejects invalid JSON, wrong formats, oversized files (> 8 MB) and malformed blocks with a friendly message. A tampered export is rejected with issue codes.

## 10. Testing

`npm test` runs three Node test suites (38 tests) with no dependencies:

| Suite | Covers |
|---|---|
| `tests/crypto.test.mjs` | SHA-256 vectors, helpers/canonical JSON, PBKDF2, ECDSA + address + verification, AES round-trip, failure cases |
| `tests/ledger.test.mjs` | transaction signing/tamper, Merkle root/proofs, PoW mining/progress, valid chain, tampered tx/link/PoW/election/candidate, duplicate votes, tamper drill immutability, tallies/leader/ties, public export PII containment |
| `tests/state.test.mjs` | seed validity, no plaintext keys, auth/lockout primitives, session expiry/roles, registration validation/closure, cast/auto-mine/already-voted, manual mining, lifecycle, candidate/settings, tie/empty/pending declaration, audit tampering, tamper drill, export/verify/backup, login/logout audit, storage round-trip |

Browser verification notes and limitations of that verification are in [`TESTING.md`](TESTING.md). There is no CI browser runner; browser flows were verified locally in Chrome with Playwright, including mobile viewport, forms, downloads and file uploads.

## 11. Extension points and known gaps

- **External anchoring:** publish the latest chain tip (or a Merkle root of the chain) to a public timestamping/chain service so a full local rewrite is detectable. Not implemented; the current verifier can only compare against what it is given.
- **Real voter roll / identity proofing:** replace the synthetic roll and demo registration with an authoritative roll; the state layer already keeps public keys and addresses separate from names/emails, so the ledger export could remain unchanged.
- **Threshold/trustee operation:** roles are single browser identities. A production design needs multi-party keys and independent officials; the current role guard is a UI/state convenience.
- **Persistence hardening:** localStorage is plaintext for candidate/ballot data and encrypted for voter keys. An encrypted-at-rest full state or IndexedDB with stronger storage is future work; it would not fix the local attacker boundary.
- **Revision of difficulty/auto-mine:** changes affect future blocks only; existing blocks retain their difficulty. There is no automatic difficulty retargeting and no auto-mine backfill beyond the threshold trigger.
- **Audit pruning:** audit grows without bound in localStorage. A long-lived deployment would need retention/archival; the current demo is small (seed ~19 entries).
- **Accessibility audit:** semantics and reduced-motion are implemented, but no formal WCAG audit or screen-reader test suite has been run.
- **Browser support:** relies on Web Crypto (ECDSA P-256, AES-GCM, PBKDF2), ES modules, CSS `color-mix`, `dialog` and `structuredClone` (or JSON fallback). Verified in current Chrome; modern Safari/Firefox are expected but were not part of the browser test pass.

## 12. Provenance

The original Flask prototype (author: Dhruv Bhadhotiya) is preserved under `legacy/flask/`. Its README is kept as `README.original.md`; the root README and all new code are the rebuild. The original commit remains in history. No AI/bot co-author trailers are present on new commits.
