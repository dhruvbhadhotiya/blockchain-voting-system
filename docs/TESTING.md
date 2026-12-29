# Testing

This release was checked at two levels: an automated Node test suite (committed, run in CI) and a scripted Chrome browser pass (local, not part of CI). The browser pass used real clicks, keystrokes, downloads and file uploads against the static site served over localhost; it did not mock Web Crypto or the app's internal functions.

## 1. Automated suite

```bash
npm test
# node --test tests/*.test.mjs
```

Environment used for this release: Node **v26.11.1** on macOS; the workflow runs the same command on Node 20 and 22. Result: **38 tests, 38 pass, 0 fail** (no dependencies; Node's built-in test runner).

| File | Tests | What is asserted |
|---|---|---|
| `tests/crypto.test.mjs` | 7 | SHA-256 known vectors (empty, `abc`, long input, 1,000 × `a`); hex/base64/canonical-JSON/random helpers; PBKDF2 determinism and wrong-password rejection; ECDSA sign/verify, address derivation, tampered payload rejection; AES-GCM round-trip and wrong-password/tamper rejection |
| `tests/ledger.test.mjs` | 11 | Difficulty normalisation; signed vote verification and every tamper path (candidate, address, nonce, key, signature, id); Merkle root determinism, order sensitivity, inclusion proofs and bad leaves; genesis + PoW target and progress callback; valid chain checks; tampered transaction, broken link, bad PoW, wrong election, unknown candidate; duplicate voter across blocks; tamper drill detection + original untouched; confirmed/pending tallies and leader/tie; public export contains no identity/private-key/PII fields |
| `tests/state.test.mjs` | 20 | Seeded chain validity, 4 blocks / 6 sealed / 1 pending, audit validity, no plaintext private keys; demo authentication (all roles, wrong password, unknown email); session expiry and role enforcement; registration validation (age, duplicate email/ID, password composition), successful registration and closed registration; demo voter cast + auto-mine + receipt + one-vote block; voting requires open election / valid candidate / voter role; manual mining and officer-only guard; lifecycle pause/resume/end/declare and pending-ballot declaration refusal; start from draft + candidate add; admin-only difficulty/auto-mine settings and validation; turnout/tallies/receipts; tie and empty-count declarations produce no winner; tampered chain and tampered audit detected; tamper drill leaves state untouched; public export PII containment and verify valid/tampered/junk; admin-only backup contents; login failure/login/logout audit; storage round-trip and corrupt/wrong-version rejection; BallotError shape |

The state suite uses a reduced PBKDF2 iteration count in tests for speed; production code defaults to 210,000 and a dedicated benchmark of the default seed completed in roughly 0.6 s in Node on the test machine (hardware-dependent). The default seed serializes to about 18 KB of JSON.

## 2. Browser pass

Environment for this release: **Google Chrome 159.0.8154.113**, driven by **Playwright 1.66.1** (Chrome channel, headless), on macOS. Site served by `python3 -m http.server 8097`; pages loaded at `http://127.0.0.1:8097/` with a clean browser profile per scenario (so localStorage started empty and the demo seed was generated in-browser). Viewports: 1440 × 1050 desktop and 390 × 844 (DPR 2) mobile. Scripts were local verification tooling and are not committed; CI runs the unit suites only.

### Scenarios exercised and observed

| Area | Checks performed | Observed |
|---|---|---|
| Boot/seed | Fresh load renders home; hero stats; no console/page errors | Passing; 4 blocks / 6 sealed / 1 pending / 88% turnout; verification valid; horizontal overflow 0 on desktop and mobile |
| Auth modal | Open from topbar; demo voter one-click; tab switch to register; close/backdrop; form validation errors | Passing; demo login lands on `#/vote`; error text shown; modal scrolls on mobile |
| Registration | Underage DOB + weak password rejected; then valid DOB (2000-01-01), password `Vote#2026`, unique email/ID; submit | Passing; error “You must be at least 18 years old to register.”; after correction, voter key forged, session started, lands on ballot, toast and confetti |
| Voter cast | Select Sofia Alvarez; cast; auto-mine (pending 1 + vote = threshold 2); receipt | Passing; mining dialog opens and holds target-found state; block #4 with 2 ballots; receipt shows tx, address, block hash, signature, Merkle inclusion (1 hash) and chain valid; tally 3/2/2/1, turnout 100% |
| One vote | Reload → signed out; sign in as the new voter; ballot view | Passing; signed out by reload; localStorage ledger persisted; receipt shown; no second ballot offered; state layer also rejects a repeat cast |
| Login | Wrong password on new voter; then correct; officer email lockout after 5 wrong attempts; admin sign-in via form | Passing; generic error; lockout message “Too many attempts. Sign-in is locked for 60s.”; admin signs in and console link appears |
| Officer lifecycle | Add candidate (Priya Rao / Open List / #7bf1a8); mine pending; pause; resume; end; declare | Passing; candidate added; block #4 sealed with 1 ballot; pause/resume/end/declare toasts; declare routes to results; Maya Chen declared with 3 confirmed ballots; audit entries for each action |
| End with pending | End voting while 1 ballot pending | Passing; declare button disabled (`true`); mine pending; declare becomes enabled; declaration succeeds |
| Closed/paused voter | After end + declare, login demo voter; on a separate fresh state, pause then login demo voter | Passing; declared view: “The result is sealed.”; paused view: “The ballot box is paused.”; no ballot offered; links to count/ledger |
| Admin | Settings difficulty 3→2, auto-mine 2→1; download encrypted backup; download public ledger; run tamper; upload public ledger; upload tampered ledger; reset | Passing; settings saved; backup format `ballotchain-backup` with 4 blocks / 10 identities and `backup_exported` audit; public ledger PII-free; tamper detected (Merkle root + bad transaction); valid file “Ledger verified” (4 blocks, 6 signatures); edited file “Ledger rejected”; reset re-seeds and returns home |
| Ledger | Search by latest hash prefix; block count; click block; empty search | Passing; 1 of 4 blocks; block detail updates; no-match empty panel; search cleared restores |
| Security | Re-run verification; run tamper from home; audit list; offline verifier; CSP console check | Passing; home tamper navigates to security with drill result; drill issues `merkle-root` and `bad-transaction`; live chain still valid; CSP loads fonts/app with no console errors |
| Reload/logout | Reload loses session; topbar sign-in; sign out on console | Passing; session memory-only; console gate after logout; console nav hidden |
| Mobile | 390 px landing, menu, gate, ballot, results, chain, security, console gate, auth, officer console; sign out via mobile menu | Passing; no horizontal overflow; navigation and role gate work; ballot and console stack cleanly |
| Downloads | Encrypted backup and public ledger saved via Playwright download events | Passing; files parsed; public ledger has no admin email, `encryptedPrivateKey` or identities |

No page errors or console errors were recorded in the final browser runs.

### Notes on the browser checks

- The seeded election and all displayed names/votes are synthetic. Timestamps shown in screenshots come from the test machine's clock (December 2026).
- The mining dialog holds its completed state for ~950 ms before closing; this is intentional so the PoW animation is visible even though SHA-256 at difficulty 3 is found quickly on modern hardware. The mining itself is real and its nonce/hash are the values written into the block.
- The Playwright pass used `window.confirm` handlers to accept end/declare/reset confirmations. A human sees the native dialogs.
- The mobile test does not claim a formal accessibility audit or coverage of Safari/Firefox; see §4.

## 3. Reproducing the manual pass

1. `npm run serve`, open `http://127.0.0.1:8097/`.
2. Follow the “Suggested tour” in the [README](../README.md).
3. For a clean run, clear site data or press **Reset demo election** as admin; localStorage key is `ballotchain:state:v1`.
4. Unit tests: `npm test` should report 38 passing tests.

## 4. Known coverage gaps

- **No browser tests in CI.** CI runs Node unit tests on Node 20/22. Browser flows were verified locally with Chrome/Playwright; other browsers and OSes were not part of the pass. Web Crypto, `<dialog>`, `structuredClone` and CSS `color-mix` are modern-browser features; current Safari/Firefox are expected to work but unverified here.
- **No formal accessibility or screen-reader audit.** Keyboard focus styles, labels, ARIA and reduced-motion handling are implemented, but no axe/Lighthouse/NVDA/VoiceOver pass was recorded.
- **No load, fuzz or adversarial file-size testing.** The file cap is 8 MB; a crafted large ledger could make verification/render slow. No fuzz harness for malformed blocks exists beyond the junk/tampered cases.
- **No external anchoring test.** The design cannot detect a full local chain rewrite; see [SECURITY.md](SECURITY.md) §4–5.
- **No independent security audit.** See SECURITY.md §4.11.
- **Unit tie/empty-count test uses synthetic block transactions** to isolate declaration logic; full-chain tie scenarios are not separately exercised, though the tally and leader logic is tested in `ledger.test.mjs`.
- **Screenshots** are captures of the seeded/local demo, not fabricated composites; the mobile screenshot is a 390 × 844 viewport at DPR 2 (780 × 1688 output).
