# Security model

> **Short version.** BallotChain uses real Web Crypto for ballot signatures, key encryption and hashing, and makes tampering detectable within the local ledger and its audit trail. It runs entirely in your browser and is **not** production election infrastructure: anyone with full control of the device, the browser profile or the page code can bypass role gates and rewrite local state. The design is intentionally honest about that boundary.

This document covers what is protected, how, against whom, and what is explicitly out of scope. It also lists the defects in the original Flask prototype that motivated the rebuild.

## 1. Assets and adversaries

| Asset | Where it lives | Why it matters |
|---|---|---|
| Voter private keys | Encrypted in `localStorage`; decrypted only in memory after a successful login | Whoever holds the key can sign a ballot for that identity |
| Voter roll (names, emails, voter IDs, DOB) | `localStorage` identities; **never** in the public ledger export | Identity/privacy |
| Password verifier records | PBKDF2-SHA-256 records for officials | Admin/officer access |
| Ballots and chain | `localStorage`; optional public export | Election outcome |
| Audit trail | `localStorage`; not in the public export | Traceability |
| Session / decrypted key | Memory only | Access during a session |

**Adversaries considered**

1. **A voter or public visitor** with the app open, trying to vote twice, edit a ballot, forge a result or see another voter's identity.
2. **A malicious or curious official** using the admin/officer UI beyond intended powers (e.g. trying to declare while ballots are pending).
3. **A network attacker** tampering with the static site or injected content.
4. **A local attacker** with devtools/file access or a compromised browser profile.
5. **A recipient of an exported public ledger** who wants to verify it without trusting the exporter or this app.
6. **A malicious ledger file** supplied to the offline verifier.

## 2. Defects in the original Flask prototype

The archived prototype under [`legacy/flask/`](../legacy/flask/) is kept for provenance and is **not** deployed, built or tested by CI. Its root README ([`README.original.md`](../legacy/flask/README.original.md)) is preserved. The rebuild notes in [`legacy/flask/README.md`](../legacy/flask/README.md) summarise the issues:

| Original issue | Consequence | BallotChain response |
|---|---|---|
| “Signature” was `SHA-256` over public vote fields; private key unused | Anyone could compute a valid-looking “signature”; no proof of key possession | ECDSA P-256 signature over the canonical payload; address derived from the public key; verifier checks both |
| Default admin/officer credentials and a hard-coded Flask secret | Trivial privileged access; cookie forgery | No server, no secret key. Demo identities use public demo passwords by design. A real deployment would provision officials out of band; the honest client-side limit is documented |
| `SESSION_COOKIE_SECURE = False` / server cookie sessions | Session exposure and server-side trust | Memory-only client sessions (30-minute expiry); no cookie; no server session |
| No real key protection | — | AES-GCM-256 encryption of voter private keys with PBKDF2-SHA-256 (210,000 iterations), random salt/IV, AAD |
| Chain stored in a local JSON file; only the server verified it | No independent audit; server could rewrite | Block hash chain + PoW + Merkle roots; verifier runs in the browser; public ledger can be verified offline |
| SQLite + single instance | No independent replication or trustees | Out of scope for the demo; explicitly documented |
| Print/debug logging and CSRF-disabled routes | Noise and request forgery surface | No server routes to forge. The rebuild is a static page; there are no cookies or authenticated server requests |
| Hard-coded demo credentials in docs | Risky if deployed | The Flask app is archived and must not be deployed; its credentials are historical demo values, not used by BallotChain |

The original commit is preserved; this table is a critique of the prototype, not a claim that its author acted in bad faith.

## 3. Implemented controls

### 3.1 Ballot integrity

- **Signed payload:** `{electionId, voterAddress, candidateId, timestamp, nonce}` canonicalised with sorted keys, signed with ECDSA P-256 / SHA-256 through Web Crypto.
- **Address binding:** `voterAddress = 0x + sha256("ballotchain:voter:v1:" + canonical(publicJwk)).slice(0, 40)`. Verification derives the address from the supplied public key and compares; a ballot cannot be re-attributed by swapping keys.
- **Transaction id:** `0x + sha256(canonical({payload, publicKey, signature}))`. Changing any signed or envelope field invalidates the id/signature and breaks the Merkle leaf.
- **Double-vote guard:** checked against both mined blocks and pending transactions before and after signing; `verifyChain` independently flags duplicate addresses across the whole chain.
- **Merkle commitment:** leaf = `sha256(canonical(transaction))`; pair hashes concatenate hex children; odd nodes duplicate; empty root = `sha256("")`. Each block stores `merkleRoot`; the verifier recomputes it.
- **Block hash:** commits to `version, index, timestamp, previousHash, merkleRoot, nonce, difficulty`; `previousHash` links to the parent. Editing a transaction changes its leaf → root → block hash/PoW; editing the header breaks the hash or PoW.
- **Scope:** verifier rejects ballots with the wrong `electionId` or unknown candidates when provided with the election context. The app always passes its election id and candidate ids.

### 3.2 Proof-of-work and chain integrity

- Mining iterates `nonce` and hashes the canonical header until the SHA-256 hex digest starts with `difficulty` zeros. Difficulty 2–4 is exposed in the admin UI; seed is 3; the miner clamps to 0–6.
- Verification checks the target, recomputes the hash, checks `index`, `previousHash`, `merkleRoot`, timestamps, difficulty bounds and every transaction.
- Changing an older block requires re-mining that block and every later block, updating their `previousHash` fields. Because there is no independent network or external anchor, a local attacker can perform that rewrite; see §4. The verifier catches partial edits, not a fully re-mined alternate history.

### 3.3 Key management and passwords

- Voter keypairs are generated with Web Crypto P-256; private JWKs are never written in plaintext. `encryptPrivateKey` derives a 256-bit AES key with PBKDF2-SHA-256 (210,000 iterations, random 16-byte salt) and encrypts with AES-GCM (random 12-byte IV, AAD `ballotchain:voter-key:v1`). Decryption failures return `null`; authentication fails closed.
- Officials' password records use PBKDF2-SHA-256 with a random salt and 210,000 iterations. Verification recomputes the record and compares the hex digests with a constant-time loop.
- Session objects hold the decrypted private JWK only in memory; they expire after 30 minutes and are rejected by `requireSession`. Reloading destroys them.
- Public/private key exposure is minimised: the public ledger export excludes `identities`, password records and encrypted keys; the identity list is only in local state and admin backups.
- Demo passwords are intentionally public. The seed reuses the voter demo password across synthetic voters; that is a demo convenience, not a recommendation.

### 3.4 Authentication, roles and sessions

- `authenticate` returns a generic failure for unknown emails and wrong passwords (no account enumeration in the response). Voter decryption failures and official password mismatches both yield `{ok: false, reason: "invalid"}`.
- Role checks live in `state.js` (`requireSession`), not only in markup: voter-only `castVote`; officer/admin lifecycle, mining and candidate management; admin-only settings, backup and reset. `app.js` also renders gates and hides console navigation.
- The UI opens the sign-in dialog while ending visibility of the previous session's key-bearing view; switching identities ends the old session first and audits the logout.
- Login throttling: 5 failed attempts per email in an in-memory map triggers a 60-second lockout in the UI. Failed attempts are audited. This is a speed bump only; reloading clears the map. The demo passwords are public, so throttling is not a meaningful defence here.
- Session expiry is checked on every state action and by a 20-second UI timer. Expired actions surface a session-expired error, end the session and reopen sign-in.
- No cookies, no server sessions, no localStorage session token.

### 3.5 Audit trail

- Every audit entry hashes `{index, at, actor, role, action, detail, prevHash}`; `prevHash` is the previous entry's hash or 64 zeros for index 0. `verifyAudit` checks indices, linkage and recomputed hashes.
- Events cover seed, registration, login, failed login, logout, vote cast, block mined, candidate added, settings changed, ledger/backup export, tamper drill, lifecycle actions and declaration.
- Audit timestamps are informational and not enforced monotonic; chain linkage and hashes are enforced. The audit trail is not committed into block PoW; a local attacker can rewrite it, though inconsistency within the audit structure would be caught. The public ledger export omits the audit trail, so offline verification covers the chain only; audit verification is available in the security centre for the local ledger.

### 3.6 Browser and content hardening

- `index.html` sets a Content-Security-Policy meta tag: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'`.
  - Scripts are same-origin ES modules only; there are no inline scripts, `eval`, `new Function`, or `innerHTML` from unescaped input.
  - `style-src` permits inline styles because templates use CSS custom properties and small `style` attributes; this weakens style-injection protection. All user-controlled values inserted into style attributes are constrained (candidate colours match `^#[0-9a-f]{6}$`; numbers come from state and are escaped/validated).
  - CSP is delivered via `<meta>`; `frame-ancestors`/`X-Frame-Options` and other header-only controls are not available on GitHub Pages without custom headers. Do not frame the site where clickjacking is a concern; treat this as a static demo.
  - Google Fonts is the only third-party origin. Remove the two font `<link>` tags for a fully self-contained deployment (system fonts take over).
- All dynamic strings (names, parties, taglines, audit details, URLs/messages) pass through `esc()` before HTML interpolation. `innerHTML` is used for templates built from escaped values or fixed markup.
- No external images, analytics, iframes or embeds. The only network requests are same-origin files and Google Fonts.
- Imported ledger files are read as text, parsed with `JSON.parse`, size-capped at 8 MB, and verified structurally; their values are escaped when displayed. No code or HTML from a file is executed. Malformed JSON/format is rejected with a friendly message.
- No runtime JavaScript dependencies; no package install is needed to run the site. The supply chain is the static code in this repository, the browser, and Google Fonts. There is no bundler/transpiler to compromise.
- Downloads are generated locally as JSON blobs; no data leaves the browser. The backup includes encrypted keys and identity data and is labelled private; the public ledger does not.
- `referrer` is `strict-origin-when-cross-origin`; `color-scheme` is dark.

### 3.7 Secret hygiene

- No API keys, tokens, `.env` files or credentials for external services exist in the BallotChain code. Demo passwords are public test data and are labelled as such.
- The archived Flask prototype's historical demo credentials remain in `legacy/flask/`; the archive is excluded from deployment execution and must not be deployed.
- No `.env` or secret is committed by the rebuild. Keep it that way; do not add real keys to this repository.

## 4. Residual risks and honest limits

1. **Client-side authority.** Roles, registration rules, one-vote enforcement and election lifecycle are implemented in JavaScript in the same tab. A user with devtools can call internal functions, edit `localStorage`, replace the page, or attach a debugger to skip checks. The state layer guards against accidental and UI-level misuse, not a determined local attacker. A binding election needs an independent server/trustee architecture and protected client software.
2. **No distributed consensus or independent PoW.** There is one browser and one chain. Re-mining an entire alternate history is possible locally. The PoW is real work and makes casual tampering evident, but it is not a consensus mechanism or a Sybil resistance mechanism. External anchoring is future work.
3. **Identity and eligibility are synthetic.** The seeded roll has 8 voters; registration is open to anyone who can reach the page while voting is open. There is no proof of eligibility, no deduplication against a real roll and no protection against a person creating multiple identities. This is not a real election.
4. **No ballot secrecy against the device or coercion.** Ballots are public by address in the ledger; receipts let a voter prove their choice to a third party. The demo does not attempt coercion resistance or receipt-freeness. Production voting needs a much stronger privacy design.
5. **Key and password handling are demo-grade.** Voter keys are encrypted with a password-derived key; a weak password is brute-forceable offline. The demo seed password is intentionally public. There is no password recovery, account lockout beyond a reloadable in-memory map, or hardware-backed key storage.
6. **Storage is not secure.** `localStorage` is accessible to any script on the origin, to extensions with access, and to anyone with the browser profile. Clearing site data destroys the local ledger (it can be restored from a backup or re-seeded). The demo makes no confidentiality claim for local state beyond encrypted voter keys.
7. **CSP limitations.** Meta CSP cannot set `frame-ancestors` or all header controls; `style-src 'unsafe-inline'` is required by the design. The site is not hardened against a compromised host/CDN or a malicious browser extension.
8. **Audit trail is local.** It is tamper-evident within itself, not anchored externally, and not exported in the public ledger. The hash chain is straightforward SHA-256; it is not a consensus log.
9. **Side channels.** Pure-JS SHA-256 and the app's control flow are not constant-time. Password access and key encryption rely on Web Crypto's PBKDF2/AES-GCM. The app does not process secret material with the pure-JS SHA other than public values, audit entries and the public-key-derived address; private keys are handled by Web Crypto import/export and JS objects. Side-channel resistance is not a design goal for this demo.
10. **Resource exhaustion.** Imported files are capped at 8 MB, but a crafted ledger near that size with many blocks/transactions can make verification and rendering slow. There is no strict block-count or proof-length cap; a malicious file can cause a tab to hang. Only load ledgers you trust enough to parse; the verifier rejects invalid content but cannot prevent CPU use.
11. **No formal audit.** The code and its cryptography have unit tests and browser-flow checks, not an independent security audit. The primitives are standard Web Crypto operations; the composition is simple but unaudited.
12. **Dependency / font privacy.** Google Fonts receives the visitor's IP and user agent. Remove the font links for a self-contained deployment. The app itself sets no cookies, uses no analytics and sends no vote/identity data anywhere.
13. **Archive risk.** The Flask prototype has known insecure defaults and is not maintained. It is served as static inert files on Pages for provenance; do not run or deploy it. If you fork, remove `legacy/flask` or keep it clearly quarantined.
14. **Static hosting headers.** GitHub Pages controls response headers; the app cannot set HSTS, `X-Content-Type-Options`, `X-Frame-Options` or a full CSP header. Use a host with configurable headers for a hardened deployment.

## 5. What the verifier does and does not prove

**Does prove (given the chain data it receives):**

- Every ballot has a valid signature for the address derived from its embedded public key, and its transaction id matches the envelope.
- Each block's transactions match its Merkle root; each block hash matches its header; each block meets its PoW target; each block links to the previous block's hash.
- No voter address appears twice; election id and candidate ids are in scope (when context is supplied).
- The audit trail is internally linked and each entry hash matches its contents.
- When checking an exported public ledger, the same chain checks apply to the file; a single edited byte in a transaction, signature, root, header or link fails.

**Does not prove:**

- That the device/chain given to the verifier is the “real” one, or that it was not fully rewritten before export (no external anchor).
- That a voter was eligible, unique in the real world, or not coerced.
- That officials acted honestly in choosing the election, candidates, roll or declaration rules beyond the state transitions encoded here.
- That the browser, host, fonts or extensions are trustworthy.
- That the audit trail was not rewritten together with a full chain rewrite.

Verification is **consistency checking**, not truth-finding. That distinction is the core of the honest boundary.

## 6. Privacy notes

- The **public ledger** contains voter addresses, public keys, signatures, candidate ids, timestamps and block data. It does not contain names, emails, voter IDs, dates of birth, password records or encrypted private keys. Addresses are derived from public keys and are linkable across that voter's ballots (one ballot in this election) and audit entries if you also have local state.
- The **local ledger and admin backup** contain identity data and encrypted keys. Treat a backup as sensitive even though keys are encrypted; an attacker can attempt offline password guessing.
- Ballot choices are public in the ledger; this demo does not provide ballot privacy. Receipts allow a voter to prove their vote.
- No telemetry is sent. Browser localStorage persists until cleared. The reset button re-seeds; clearing site data also removes the ledger.
- Search and file verification are local; nothing is uploaded.

## 7. Operational recommendations (if adapting this)

- Replace the demo roll and registration with an authoritative eligibility source and one-identity-per-person binding.
- Run an independent trustee/verifier or publish chain tips to an external anchor; do not let one browser be the only verifier.
- Enforce authorization server-side or in a protected client, not just in page JavaScript.
- Use per-voter credentials (not a shared demo password), stronger password policy/MFA for officials, and out-of-band provisioning.
- Add external anchors, independent monitoring, backups with integrity protection, and an incident-response plan.
- Have the composition reviewed by independent cryptographers/election-security experts; test on target browsers and devices; conduct accessibility and coercion-resistance reviews.
- Serve with hardened headers (CSP including `frame-ancestors`, HSTS, `X-Content-Type-Options`, `Permissions-Policy`), pin or self-host fonts, and add SRI if using a CDN.
- Remove or quarantine `legacy/flask`; never deploy the original prototype.
- Do not describe this demo as “unhackable”, “fully secure” or “production-ready”. It is a cryptographic demonstration with a documented trust boundary.

## 8. Reporting

This is a personal portfolio/demo project without a bug bounty or formal security team. If you find a problem, please open an issue at [`klrajput/blockchain-voting-system/issues`](https://github.com/klrajput/blockchain-voting-system/issues) describing the impact, without including exploit details for any real deployment. Do not test against third-party systems. If GitHub private vulnerability reporting is available on the repository, prefer that for sensitive reports.

## 9. Verification checklist used for this release

- Unit suite: 38 tests pass (`npm test`), including crypto vectors, tamper detection, duplicate-vote rejection, audit tampering, tie/empty declaration, export containment and storage round-trip.
- Browser flows in Chrome (Playwright, local static server): demo login; voter registration validation/creation; cast and auto-mine; receipt; results; ledger search and block detail; security re-verification; tamper drill; officer add candidate/mine/pause/resume/end/declare; admin settings/backup/reset; public ledger download and upload (valid + tampered); login lockout; reload persistence; mobile 390 px layout and navigation.
- Manual review: CSP loads without console errors; downloads work under CSP; no plaintext private keys in localStorage or public export; git history contains no bot/AI co-author trailers.
