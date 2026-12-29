/**
 * BallotChain application state: demo seed, identities, auth, election
 * controls, mining, audit trail, export and verification.
 *
 * Browser-local by design: the ledger is persisted in localStorage, sessions
 * are memory-only, and voter private keys exist only decrypted in memory after
 * login. See README "Trust model" — this is a verifiable demonstration, not a
 * production election service.
 */

import {
  PASSWORD_ITERATIONS,
  KEY_DERIVATION_ITERATIONS,
  canonicalJson,
  sha256Hex,
  randomHex,
  shortHash,
  hashPassword,
  verifyPassword,
  generateVoterKeys,
  encryptPrivateKey,
  decryptPrivateKey,
  addressFromPublicKey,
  cleanPublicJwk,
} from "./crypto.js";
import {
  DEFAULT_DIFFICULTY,
  createGenesisBlock,
  createNextBlock,
  mineBlock,
  createVoteTransaction,
  verifyChain,
  hasVoted,
  findVoterTransaction,
  tallyVotes,
  leaderFromCounts,
  normalizeDifficulty,
  exportPublicLedger,
  runTamperDrill,
  clone,
} from "./ledger.js";

export const SCHEMA_VERSION = 1;
export const STORAGE_KEY = "ballotchain:state:v1";
export const SESSION_MINUTES = 30;
export const MAX_LOGIN_ATTEMPTS = 5;
export const LOCKOUT_SECONDS = 60;
export const AUDIT_ORIGIN = "0".repeat(64);

export const DEMO_ACCOUNTS = {
  admin: { email: "admin@ballotchain.demo", password: "Admin#2026", label: "Admin console" },
  officer: { email: "officer@ballotchain.demo", password: "Officer#2026", label: "Returning officer" },
  voter: { email: "voter@ballotchain.demo", password: "Vote#2026", label: "Voter" },
};

export const SEED_CANDIDATES = [
  { id: "c-horizon", name: "Maya Chen", party: "Horizon Union", tagline: "A clearer campus, built in the open.", color: "#5ee7f7", initials: "MC" },
  { id: "c-forward", name: "Arjun Mehta", party: "Campus Forward", tagline: "Move the middle. Measure what matters.", color: "#a78bfa", initials: "AM" },
  { id: "c-voice", name: "Sofia Alvarez", party: "Student Voice", tagline: "Every lab, every library, every late night.", color: "#ff5fd2", initials: "SA" },
  { id: "c-independent", name: "Noah Williams", party: "Independent", tagline: "No colour but the truth.", color: "#ffcb6b", initials: "NW" },
];

const SEED_VOTERS = [
  { name: "Aarav Sharma", email: "voter@ballotchain.demo", voterId: "BC-2026-0001", dob: "2003-04-12", voted: false },
  { name: "Diya Patel", email: "diya@ballotchain.demo", voterId: "BC-2026-0002", dob: "2002-09-03", voted: true },
  { name: "Kabir Singh", email: "kabir@ballotchain.demo", voterId: "BC-2026-0003", dob: "2001-01-22", voted: true },
  { name: "Meera Nair", email: "meera@ballotchain.demo", voterId: "BC-2026-0004", dob: "2004-06-18", voted: true },
  { name: "Rohan Gupta", email: "rohan@ballotchain.demo", voterId: "BC-2026-0005", dob: "2000-11-30", voted: true },
  { name: "Sana Khan", email: "sana@ballotchain.demo", voterId: "BC-2026-0006", dob: "2002-02-14", voted: true },
  { name: "Vivaan Reddy", email: "vivaan@ballotchain.demo", voterId: "BC-2026-0007", dob: "2003-08-08", voted: true },
  { name: "Zoya Ali", email: "zoya@ballotchain.demo", voterId: "BC-2026-0008", dob: "2001-12-05", voted: true },
];

// Seven signed ballots across the seven non-demo voters; the seeded chain ends
// with one pending ballot and the demo voter still eligible to vote.
const SEED_VOTES = [
  { voterIndex: 1, candidateId: "c-horizon" },
  { voterIndex: 2, candidateId: "c-forward" },
  { voterIndex: 3, candidateId: "c-horizon" },
  { voterIndex: 4, candidateId: "c-voice" },
  { voterIndex: 5, candidateId: "c-forward" },
  { voterIndex: 6, candidateId: "c-horizon" },
  { voterIndex: 7, candidateId: "c-independent" },
];

export class BallotError extends Error {
  constructor(message, code = "ballot-error") {
    super(message);
    this.name = "BallotError";
    this.code = code;
  }
}

// ─── Storage ────────────────────────────────────────────────────────────────

function resolveStorage(storage) {
  if (storage) return storage;
  try {
    if (globalThis.localStorage) return globalThis.localStorage;
  } catch {
    // Privacy modes can throw on access.
  }
  return null;
}

export function saveState(state, storage = null) {
  const store = resolveStorage(storage);
  if (!store) return false;
  try {
    store.setItem(STORAGE_KEY, JSON.stringify(state));
    return true;
  } catch {
    return false;
  }
}

export function loadState(storage = null) {
  const store = resolveStorage(storage);
  if (!store) return null;
  try {
    const raw = store.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!validState(parsed)) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function validState(state) {
  return Boolean(
    state &&
      state.version === SCHEMA_VERSION &&
      state.election &&
      typeof state.election.id === "string" &&
      Array.isArray(state.candidates) &&
      Array.isArray(state.identities) &&
      Array.isArray(state.blocks) &&
      Array.isArray(state.pending) &&
      Array.isArray(state.audit),
  );
}

// ─── Audit trail ────────────────────────────────────────────────────────────

export function auditHash(entry) {
  return sha256Hex(
    canonicalJson({
      index: entry.index,
      at: entry.at,
      actor: entry.actor,
      role: entry.role,
      action: entry.action,
      detail: entry.detail,
      prevHash: entry.prevHash,
    }),
  );
}

export function appendAudit(state, { actor, role, action, detail }, now = Date.now()) {
  const previous = state.audit[state.audit.length - 1];
  const entry = {
    index: state.audit.length,
    at: now,
    actor: String(actor || "system"),
    role: String(role || "protocol"),
    action: String(action),
    detail: String(detail || ""),
    prevHash: previous?.hash || AUDIT_ORIGIN,
  };
  entry.hash = auditHash(entry);
  state.audit.push(entry);
  return entry;
}

export function verifyAudit(audit = []) {
  const issues = [];
  let previous = AUDIT_ORIGIN;
  for (let i = 0; i < audit.length; i += 1) {
    const entry = audit[i];
    if (entry.index !== i) issues.push({ index: i, code: "bad-index", message: `Audit entry ${i} has index ${entry.index}.` });
    if (entry.prevHash !== previous) issues.push({ index: i, code: "broken-audit-link", message: `Audit entry ${i} does not link to the previous entry.` });
    if (auditHash(entry) !== entry.hash) issues.push({ index: i, code: "bad-audit-hash", message: `Audit entry ${i} hash does not match its record.` });
    previous = entry.hash;
  }
  return { valid: issues.length === 0, issues, count: audit.length };
}

// ─── Demo seed ──────────────────────────────────────────────────────────────

async function makeVoterIdentity({ name, email, voterId, dob, password, createdAt, iterations }) {
  const { publicJwk, privateJwk } = await generateVoterKeys();
  const encryptedPrivateKey = await encryptPrivateKey(privateJwk, password, { iterations });
  return {
    identity: {
      id: `voter-${randomHex(6)}`,
      role: "voter",
      name,
      email: email.toLowerCase(),
      voterId,
      dob,
      address: addressFromPublicKey(publicJwk),
      publicKey: cleanPublicJwk(publicJwk),
      encryptedPrivateKey,
      createdAt,
    },
    privateJwk,
  };
}

/**
 * Build a fresh demonstration election from scratch with real keys, real
 * signatures, real mined blocks and a tamper-evident audit trail.
 */
export async function seedDemoState({ now = Date.now(), iterations = PASSWORD_ITERATIONS, difficulty = 3, autoMineThreshold = 2 } = {}) {
  const election = {
    id: "election-2026",
    title: "Student Union 2026",
    subtitle: "One vote, signed and sealed.",
    position: "President",
    status: "open",
    createdAt: now - 2 * 86_400_000,
    opensAt: now - 86_400_000,
    closesAt: now + 7 * 86_400_000,
    difficulty: normalizeDifficulty(difficulty),
    autoMineThreshold: Math.max(0, Math.min(10, Number(autoMineThreshold) || 0)),
    declaredAt: null,
    winnerId: null,
  };

  const state = {
    version: SCHEMA_VERSION,
    app: "BallotChain",
    election,
    candidates: clone(SEED_CANDIDATES),
    identities: [],
    blocks: [],
    pending: [],
    audit: [],
    meta: { seededAt: now, demo: true },
  };

  // Roles.
  const adminHash = await hashPassword(DEMO_ACCOUNTS.admin.password, { iterations });
  const officerHash = await hashPassword(DEMO_ACCOUNTS.officer.password, { iterations });
  state.identities.push({
    id: "role-admin",
    role: "admin",
    name: "Ishita Rao",
    email: DEMO_ACCOUNTS.admin.email,
    passwordHash: adminHash,
    createdAt: now - 2 * 86_400_000,
  });
  state.identities.push({
    id: "role-officer",
    role: "officer",
    name: "Dev Malhotra",
    email: DEMO_ACCOUNTS.officer.email,
    passwordHash: officerHash,
    createdAt: now - 2 * 86_400_000,
  });

  // Voters: real ECDSA keys, private keys encrypted with each voter's password.
  const privateKeys = [];
  for (let i = 0; i < SEED_VOTERS.length; i += 1) {
    const seed = SEED_VOTERS[i];
    const made = await makeVoterIdentity({
      name: seed.name,
      email: seed.email,
      voterId: seed.voterId,
      dob: seed.dob,
      password: DEMO_ACCOUNTS.voter.password,
      createdAt: now - 2 * 86_400_000 + i * 1000,
      iterations,
    });
    state.identities.push(made.identity);
    privateKeys.push(made.privateJwk);
  }

  // Genesis block at the election's configured difficulty.
  const genesis = await createGenesisBlock({ timestamp: election.createdAt, difficulty: election.difficulty });
  state.blocks = [genesis];

  appendAudit(state, {
    actor: "system",
    role: "protocol",
    action: "demo_seeded",
    detail: "Fresh demo election: 2 officials, 8 voters, 4 candidates and newly forged keys.",
  }, now - 2 * 86_400_000 + 5000);

  // Keep a chronological demo story: registration then ballots then blocks.
  state.identities
    .filter((identity) => identity.role === "voter")
    .forEach((identity, index) => {
      appendAudit(state, {
        actor: identity.address,
        role: "voter",
        action: "registration",
        detail: `Voter key forged · ${identity.voterId} · ${shortHash(identity.address, 8, 6)}`,
      }, identity.createdAt);
    });

  let voteTime = now - 9 * 60_000;
  for (const vote of SEED_VOTES) {
    const identity = state.identities.filter((item) => item.role === "voter")[vote.voterIndex];
    const privateJwk = privateKeys[vote.voterIndex];
    const tx = await createVoteTransaction({
      electionId: election.id,
      candidateId: vote.candidateId,
      publicJwk: identity.publicKey,
      privateJwk,
      timestamp: voteTime,
      nonce: 0,
    });
    state.pending.push(tx);
    const candidate = state.candidates.find((item) => item.id === vote.candidateId);
    appendAudit(state, {
      actor: identity.address,
      role: "voter",
      action: "vote_cast",
      detail: `Signed ballot for ${candidate?.name || vote.candidateId} · ${shortHash(tx.id, 10, 6)}`,
    }, voteTime + 100);
    voteTime += 35_000;

    if (election.autoMineThreshold > 0 && state.pending.length >= election.autoMineThreshold) {
      const block = createNextBlock(state.blocks, state.pending, { timestamp: voteTime, difficulty: election.difficulty });
      const mined = await mineBlock(block, election.difficulty);
      state.blocks.push(mined);
      state.pending = [];
      appendAudit(state, {
        actor: "system",
        role: "protocol",
        action: "block_mined",
        detail: `Block #${mined.index} · ${mined.transactions.length} ballot(s) · nonce ${mined.nonce}`,
      }, voteTime + 100);
      voteTime += 35_000;
    }
  }

  return state;
}

// ─── Identity helpers ───────────────────────────────────────────────────────

export function publicIdentity(identity) {
  if (!identity) return null;
  const { passwordHash, encryptedPrivateKey, ...safe } = identity;
  return safe;
}

export function findIdentityByEmail(state, email) {
  const needle = String(email || "").trim().toLowerCase();
  return state.identities.find((identity) => identity.email === needle) || null;
}

export function findVoterById(state, voterId) {
  const needle = String(voterId || "").trim().toUpperCase();
  return state.identities.find((identity) => identity.role === "voter" && identity.voterId === needle) || null;
}

export function findVoterByAddress(state, address) {
  return state.identities.find((identity) => identity.role === "voter" && identity.address === address) || null;
}

export function eligibleVoters(state) {
  return state.identities.filter((identity) => identity.role === "voter");
}

/**
 * Authenticate an identity. Voters decrypt their private key with the password
 * (AES-GCM); officials verify a PBKDF2 password record. Returns an in-memory
 * session including the private JWK only for voters.
 */
export async function authenticate(state, email, password, now = Date.now()) {
  const identity = findIdentityByEmail(state, email);
  if (!identity || typeof password !== "string" || !password) {
    return { ok: false, reason: "invalid" };
  }
  if (identity.role === "voter") {
    const privateJwk = await decryptPrivateKey(identity.encryptedPrivateKey, password);
    if (!privateJwk) return { ok: false, reason: "invalid" };
    return { ok: true, session: makeSession(identity, privateJwk, now) };
  }
  const valid = await verifyPassword(password, identity.passwordHash);
  if (!valid) return { ok: false, reason: "invalid" };
  return { ok: true, session: makeSession(identity, null, now) };
}

export function makeSession(identity, privateJwk = null, now = Date.now()) {
  return {
    id: identity.id,
    role: identity.role,
    name: identity.name,
    email: identity.email,
    address: identity.address || null,
    voterId: identity.voterId || null,
    privateJwk,
    createdAt: now,
    expiresAt: now + SESSION_MINUTES * 60_000,
  };
}

export function sessionValid(session, now = Date.now()) {
  return Boolean(session && session.expiresAt > now);
}

export function requireSession(session, roles = null, now = Date.now()) {
  if (!sessionValid(session, now)) throw new BallotError("Your session expired. Sign in again to continue.", "session-expired");
  if (roles && !roles.includes(session.role)) {
    throw new BallotError("This action needs a different role.", "forbidden");
  }
  return session;
}

export function noteLoginFailure(state, email, now = Date.now()) {
  const actor = String(email || "unknown").trim().toLowerCase().slice(0, 120) || "unknown";
  appendAudit(state, { actor, role: "unknown", action: "login_failed", detail: "Rejected sign-in attempt." }, now);
  return state;
}

export function noteLogin(state, session, now = Date.now()) {
  appendAudit(state, {
    actor: session.role === "voter" ? session.address : session.email,
    role: session.role,
    action: "login",
    detail: `${session.role === "voter" ? "Voter" : session.role === "admin" ? "Admin" : "Officer"} signed in.`,
  }, now);
  return state;
}

export function noteLogout(state, session, now = Date.now()) {
  if (!session) return state;
  appendAudit(state, {
    actor: session.role === "voter" ? session.address : session.email,
    role: session.role,
    action: "logout",
    detail: "Session ended.",
  }, now);
  return state;
}

// ─── Registration ───────────────────────────────────────────────────────────

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const VOTER_ID_RE = /^[A-Z0-9-]{6,20}$/;

function ageFromDob(dob) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dob)) return -1;
  const [year, month, day] = dob.split("-").map(Number);
  const birth = new Date(Date.UTC(year, month - 1, day));
  if (Number.isNaN(birth.getTime()) || birth.getUTCMonth() !== month - 1 || birth.getUTCDate() !== day) return -1;
  const now = new Date();
  let age = now.getUTCFullYear() - year;
  if (now.getUTCMonth() + 1 < month || (now.getUTCMonth() + 1 === month && now.getUTCDate() < day)) age -= 1;
  return age;
}

export function validateRegistration({ name, email, voterId, dob, password }) {
  const errors = [];
  const cleanName = String(name || "").replace(/\s+/g, " ").trim();
  const cleanEmail = String(email || "").trim().toLowerCase();
  const cleanVoterId = String(voterId || "").trim().toUpperCase();
  const cleanDob = String(dob || "").trim();
  if (cleanName.length < 2 || cleanName.length > 80) errors.push("Enter your full name (2–80 characters).");
  if (!EMAIL_RE.test(cleanEmail) || cleanEmail.length > 120) errors.push("Enter a valid email address.");
  if (!VOTER_ID_RE.test(cleanVoterId)) errors.push("Voter ID must be 6–20 characters: letters, digits or dashes.");
  if (ageFromDob(cleanDob) < 18) errors.push("You must be at least 18 years old to register.");
  if (typeof password !== "string" || password.length < 8) errors.push("Password must be at least 8 characters.");
  else if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) errors.push("Password needs at least one letter and one number.");
  return { errors, clean: { name: cleanName, email: cleanEmail, voterId: cleanVoterId, dob: cleanDob } };
}

export async function registerVoter(state, input, { now = Date.now(), iterations = PASSWORD_ITERATIONS } = {}) {
  const { errors, clean } = validateRegistration(input);
  if (errors.length) throw new BallotError(errors[0], "validation");
  if (state.election.status === "ended" || state.election.status === "declared") {
    throw new BallotError("Registration is closed for this election.", "registration-closed");
  }
  if (findIdentityByEmail(state, clean.email)) throw new BallotError("An identity already uses that email. Sign in instead.", "duplicate-email");
  if (findVoterById(state, clean.voterId)) throw new BallotError("That Voter ID is already registered.", "duplicate-voter-id");

  const made = await makeVoterIdentity({
    name: clean.name,
    email: clean.email,
    voterId: clean.voterId,
    dob: clean.dob,
    password: input.password,
    createdAt: now,
    iterations,
  });
  state.identities.push(made.identity);
  appendAudit(state, {
    actor: made.identity.address,
    role: "voter",
    action: "registration",
    detail: `Voter key forged · ${clean.voterId} · ${shortHash(made.identity.address, 8, 6)}`,
  }, now);
  return { identity: publicIdentity(made.identity), privateJwk: made.privateJwk };
}

// ─── Voting + mining ────────────────────────────────────────────────────────

async function minePendingInternal(state, { now = Date.now(), onProgress = null } = {}) {
  if (!state.pending.length) return null;
  const block = createNextBlock(state.blocks, state.pending, { timestamp: now, difficulty: state.election.difficulty });
  const mined = await mineBlock(block, state.election.difficulty, { onProgress });
  state.blocks.push(mined);
  const count = state.pending.length;
  state.pending = [];
  appendAudit(state, {
    actor: "system",
    role: "protocol",
    action: "block_mined",
    detail: `Block #${mined.index} · ${count} ballot(s) · nonce ${mined.nonce}`,
  }, now + 50);
  return mined;
}

export async function castVote(state, { session, candidateId, now = Date.now(), onProgress = null } = {}) {
  const user = requireSession(session, ["voter"], now);
  if (state.election.status !== "open") {
    throw new BallotError(`Voting is ${state.election.status === "paused" ? "paused" : "closed"} right now.`, "election-not-open");
  }
  if (!user.privateJwk || !user.address) throw new BallotError("Sign in again so your ballot can be signed.", "no-key");
  const candidate = state.candidates.find((item) => item.id === candidateId);
  if (!candidate) throw new BallotError("Choose a candidate before casting your ballot.", "no-candidate");
  if (hasVoted(state.blocks, state.pending, user.address)) {
    throw new BallotError("This voter has already cast a ballot. One person, one vote.", "already-voted");
  }

  const tx = await createVoteTransaction({
    electionId: state.election.id,
    candidateId,
    publicJwk: state.identities.find((identity) => identity.address === user.address)?.publicKey,
    privateJwk: user.privateJwk,
    timestamp: now,
    nonce: 0,
  }).catch(() => {
    throw new BallotError("The ballot could not be signed. Sign in again and retry.", "signing-failed");
  });

  // Guard against a concurrent tab having advanced the same address.
  if (hasVoted(state.blocks, state.pending, tx.voterAddress)) {
    throw new BallotError("This voter has already cast a ballot. One person, one vote.", "already-voted");
  }

  state.pending.push(tx);
  appendAudit(state, {
    actor: tx.voterAddress,
    role: "voter",
    action: "vote_cast",
    detail: `Signed ballot for ${candidate.name} · ${shortHash(tx.id, 10, 6)}`,
  }, now);

  let block = null;
  if (state.election.autoMineThreshold > 0 && state.pending.length >= state.election.autoMineThreshold) {
    block = await minePendingInternal(state, { now: now + 1000, onProgress });
  }

  return { tx, block, mined: Boolean(block), receipt: buildReceipt(state, tx, block) };
}

export async function minePending(state, { session, now = Date.now(), onProgress = null } = {}) {
  requireSession(session, ["officer", "admin"], now);
  if (!state.pending.length) throw new BallotError("There are no pending ballots to mine.", "no-pending");
  const block = await minePendingInternal(state, { now, onProgress });
  return block;
}

export function buildReceipt(state, tx, block = null) {
  const candidate = state.candidates.find((item) => item.id === tx.candidateId);
  const location = tx
    ? block
      ? { status: "mined", block: block.index, blockHash: block.hash }
      : { status: "pending", block: null, blockHash: null }
    : null;
  return {
    txId: tx.id,
    voterAddress: tx.voterAddress,
    candidateId: tx.candidateId,
    candidateName: candidate?.name || tx.candidateId,
    party: candidate?.party || "",
    color: candidate?.color || "#ffffff",
    timestamp: tx.timestamp,
    signature: tx.signature,
    publicKey: tx.publicKey,
    electionId: tx.electionId,
    ...location,
  };
}

// ─── Election controls + candidates + settings ──────────────────────────────

const TRANSITIONS = {
  start: { from: ["draft"], to: "open", verb: "Opened voting" },
  resume: { from: ["paused"], to: "open", verb: "Resumed voting" },
  pause: { from: ["open"], to: "paused", verb: "Paused voting" },
  end: { from: ["open", "paused"], to: "ended", verb: "Closed voting" },
  declare: { from: ["ended"], to: "declared", verb: "Declared the result" },
};

export async function setElectionStatus(state, { session, action, now = Date.now() } = {}) {
  requireSession(session, ["officer", "admin"], now);
  const transition = TRANSITIONS[action];
  if (!transition) throw new BallotError("Unknown election action.", "bad-action");
  if (!transition.from.includes(state.election.status)) {
    throw new BallotError(`Cannot ${action} while the election is ${state.election.status}.`, "bad-transition");
  }
  if (action === "declare" && state.pending.length) {
    throw new BallotError("Mine the pending ballots before declaring a result.", "pending-ballots");
  }
  state.election.status = transition.to;
  state.election.updatedAt = now;
  let detail = transition.verb + ".";
  if (action === "declare") {
    const tallies = tallyVotes(state.blocks, state.pending, state.candidates);
    const leader = leaderFromCounts(tallies.counts, state.candidates);
    state.election.declaredAt = now;
    state.election.winnerId = leader && leader.count > 0 && !leader.tied ? leader.id : null;
    if (leader && leader.tied) detail = "Declared a tie at the top of the tally.";
    else if (leader && leader.count > 0) detail = `Declared ${leader.name} · ${leader.count} confirmed ballot${leader.count === 1 ? "" : "s"}.`;
    else detail = "Declared with no ballots.";
  }
  appendAudit(state, {
    actor: session.role === "voter" ? session.address : session.email,
    role: session.role,
    action: `election_${action}`,
    detail,
  }, now);
  return state.election;
}

export async function addCandidate(state, { session, candidate, now = Date.now() } = {}) {
  requireSession(session, ["officer", "admin"], now);
  if (state.election.status === "ended" || state.election.status === "declared") {
    throw new BallotError("Candidates cannot be added after voting ends.", "election-closed");
  }
  const name = String(candidate?.name || "").replace(/\s+/g, " ").trim();
  const party = String(candidate?.party || "").replace(/\s+/g, " ").trim();
  const tagline = String(candidate?.tagline || "").replace(/\s+/g, " ").trim();
  if (name.length < 2 || name.length > 60) throw new BallotError("Candidate name must be 2–60 characters.", "validation");
  if (party.length < 2 || party.length > 60) throw new BallotError("Party or slate must be 2–60 characters.", "validation");
  if (tagline.length < 2 || tagline.length > 120) throw new BallotError("Tagline must be 2–120 characters.", "validation");
  const baseId = `c-${name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 28) || "candidate"}`;
  let id = baseId;
  let suffix = 2;
  while (state.candidates.some((item) => item.id === id)) {
    id = `${baseId}-${suffix}`;
    suffix += 1;
  }
  const palette = ["#5ee7f7", "#a78bfa", "#ff5fd2", "#ffcb6b", "#7bf1a8", "#ff8b6b"];
  const color = /^#[0-9a-f]{6}$/i.test(candidate?.color || "") ? candidate.color : palette[state.candidates.length % palette.length];
  const initials = name.split(/\s+/).map((part) => part[0]).slice(0, 2).join("").toUpperCase();
  const next = { id, name, party, tagline, color, initials };
  state.candidates.push(next);
  appendAudit(state, {
    actor: session.role === "voter" ? session.address : session.email,
    role: session.role,
    action: "candidate_added",
    detail: `${name} · ${party} added to the ballot.`,
  }, now);
  return next;
}

export async function updateElectionSetting(state, { session, key, value, now = Date.now() } = {}) {
  requireSession(session, ["admin"], now);
  if (key === "difficulty") {
    const difficulty = Number(value);
    if (!Number.isInteger(difficulty) || difficulty < 2 || difficulty > 4) throw new BallotError("Difficulty must be 2, 3 or 4.", "validation");
    state.election.difficulty = difficulty;
    appendAudit(state, { actor: session.email, role: session.role, action: "setting_updated", detail: `Mining difficulty set to ${difficulty} for future blocks.` }, now);
    return state.election;
  }
  if (key === "autoMineThreshold") {
    const threshold = Number(value);
    if (!Number.isInteger(threshold) || threshold < 0 || threshold > 5) throw new BallotError("Auto-mine threshold must be 0–5.", "validation");
    state.election.autoMineThreshold = threshold;
    appendAudit(state, { actor: session.email, role: session.role, action: "setting_updated", detail: `Auto-mine threshold set to ${threshold === 0 ? "manual" : `${threshold} pending ballot${threshold === 1 ? "" : "s"}`}.` }, now);
    return state.election;
  }
  throw new BallotError("That setting is not editable.", "validation");
}

// ─── Views of state ─────────────────────────────────────────────────────────

export function turnout(state) {
  const eligible = eligibleVoters(state);
  const addresses = new Set();
  for (let i = 1; i < state.blocks.length; i += 1) {
    for (const tx of state.blocks[i].transactions || []) addresses.add(tx.voterAddress);
  }
  for (const tx of state.pending) addresses.add(tx.voterAddress);
  const cast = eligible.filter((identity) => addresses.has(identity.address)).length;
  return {
    eligible: eligible.length,
    cast,
    confirmed: tallyVotes(state.blocks, state.pending, state.candidates).confirmed,
    pending: state.pending.length,
    turnoutPct: eligible.length ? Math.round((cast / eligible.length) * 100) : 0,
  };
}

export function getTallies(state) {
  const tallies = tallyVotes(state.blocks, state.pending, state.candidates);
  const leader = leaderFromCounts(tallies.counts, state.candidates);
  return { ...tallies, leader, turnout: turnout(state) };
}

export function getVoterBallot(state, session) {
  if (!session || session.role !== "voter" || !session.address) return null;
  const found = findVoterTransaction(state.blocks, state.pending, session.address);
  if (!found) return null;
  return buildReceipt(state, found.tx, found.block);
}

export function electionSummary(state) {
  const tallies = getTallies(state);
  const winner = state.election.winnerId ? state.candidates.find((item) => item.id === state.election.winnerId) || null : null;
  return {
    status: state.election.status,
    title: state.election.title,
    position: state.election.position,
    blocks: state.blocks.length,
    confirmed: tallies.confirmed,
    pending: tallies.pending,
    eligible: tallies.turnout.eligible,
    cast: tallies.turnout.cast,
    turnoutPct: tallies.turnout.turnoutPct,
    leader: tallies.leader,
    winner,
    declaredAt: state.election.declaredAt || null,
    difficulty: state.election.difficulty,
    autoMineThreshold: state.election.autoMineThreshold,
  };
}

// ─── Verification + exports ─────────────────────────────────────────────────

export async function verifyState(state) {
  const chain = await verifyChain(state.blocks, {
    electionId: state.election.id,
    candidateIds: state.candidates.map((item) => item.id),
  });
  const audit = verifyAudit(state.audit);
  return {
    valid: chain.valid && audit.valid,
    chain,
    audit,
    checkedAt: Date.now(),
    summary: {
      blocks: state.blocks.length,
      ballots: chain.checks.transactions,
      signatures: chain.checks.signaturesValid,
      pending: state.pending.length,
      auditEntries: audit.count,
      identities: state.identities.length,
    },
  };
}

export async function tamperDrill(state) {
  const report = await runTamperDrill(state.blocks, {
    electionId: state.election.id,
    candidateIds: state.candidates.map((item) => item.id),
    replacementCandidateId: "c-tampered",
  });
  return report;
}

export async function verifyPublicLedger(data) {
  if (!data || data.format !== "ballotchain-public-ledger" || !Array.isArray(data.blocks) || !data.blocks.length) {
    return {
      valid: false,
      error: "That file is not a BallotChain public ledger.",
      issues: [],
      checks: null,
    };
  }
  const candidateIds = Array.isArray(data.candidates) ? data.candidates.map((item) => item.id) : null;
  const report = await verifyChain(data.blocks, { electionId: data.election?.id || null, candidateIds });
  return { ...report, election: data.election || null, candidates: data.candidates || [] };
}

export function createBackup(state, { session, now = Date.now() } = {}) {
  requireSession(session, ["admin"], now);
  appendAudit(state, {
    actor: session.email,
    role: session.role,
    action: "backup_exported",
    detail: "Full encrypted backup downloaded (contains identity records and encrypted voter keys).",
  }, now);
  return {
    format: "ballotchain-backup",
    version: 1,
    exportedAt: new Date(now).toISOString(),
    warning: "Private. Contains encrypted voter keys, password records and identity data. Store offline.",
    state: clone(state),
  };
}

export function exportPublic(state, { actor = null } = {}) {
  const ledger = exportPublicLedger(state);
  if (actor) {
    appendAudit(state, {
      actor: actor.role === "voter" ? actor.address : actor.email || "public",
      role: actor.role || "public",
      action: "ledger_exported",
      detail: `Public ledger exported · ${state.blocks.length} blocks · ${state.blocks.reduce((sum, block) => sum + (block.transactions?.length || 0), 0)} ballots.`,
    });
  }
  return ledger;
}

export { clone, shortHash };
