import test from "node:test";
import assert from "node:assert/strict";

import { hasVoted } from "../assets/ledger.js";
import {
  STORAGE_KEY,
  AUDIT_ORIGIN,
  DEMO_ACCOUNTS,
  BallotError,
  seedDemoState,
  saveState,
  loadState,
  validState,
  appendAudit,
  verifyAudit,
  authenticate,
  makeSession,
  sessionValid,
  requireSession,
  noteLoginFailure,
  noteLogin,
  noteLogout,
  validateRegistration,
  registerVoter,
  castVote,
  minePending,
  buildReceipt,
  getVoterBallot,
  setElectionStatus,
  addCandidate,
  updateElectionSetting,
  turnout,
  getTallies,
  electionSummary,
  verifyState,
  tamperDrill,
  verifyPublicLedger,
  createBackup,
  exportPublic,
  publicIdentity,
  findIdentityByEmail,
  eligibleVoters,
} from "../assets/state.js";

const ITER = 400;

function memoryStorage() {
  const data = {};
  return {
    data,
    getItem(key) { return Object.prototype.hasOwnProperty.call(data, key) ? data[key] : null; },
    setItem(key, value) { data[key] = String(value); },
  };
}

async function seeded() {
  return seedDemoState({ now: 1_800_000_000_000, iterations: ITER, difficulty: 1, autoMineThreshold: 2 });
}

async function adminSession(state) {
  const auth = await authenticate(state, DEMO_ACCOUNTS.admin.email, DEMO_ACCOUNTS.admin.password, 1_800_000_000_000);
  assert.equal(auth.ok, true);
  return auth.session;
}

async function officerSession(state) {
  const auth = await authenticate(state, DEMO_ACCOUNTS.officer.email, DEMO_ACCOUNTS.officer.password, 1_800_000_000_000);
  assert.equal(auth.ok, true);
  return auth.session;
}

async function voterSession(state) {
  const auth = await authenticate(state, DEMO_ACCOUNTS.voter.email, DEMO_ACCOUNTS.voter.password, 1_800_000_000_000);
  assert.equal(auth.ok, true);
  return auth.session;
}

test("the demo seed is a real, valid, cryptographically signed chain", async () => {
  const state = await seeded();
  assert.equal(state.election.title, "Student Union 2026");
  assert.equal(state.election.status, "open");
  assert.equal(state.candidates.length, 4);
  assert.equal(state.identities.filter((i) => i.role === "voter").length, 8);
  assert.equal(state.identities.filter((i) => i.role === "admin").length, 1);
  assert.equal(state.identities.filter((i) => i.role === "officer").length, 1);
  assert.equal(state.blocks.length, 4, "genesis + 3 blocks");
  assert.equal(state.pending.length, 1);
  assert.equal(state.audit.length > 10, true);

  const report = await verifyState(state);
  assert.equal(report.valid, true);
  assert.equal(report.chain.checks.transactions, 6);
  assert.equal(report.chain.checks.signaturesValid, 6);
  assert.equal(report.chain.checks.powValid, 4);
  assert.equal(report.chain.checks.merkleValid, 4);
  assert.equal(report.audit.valid, true);
  assert.equal(report.audit.count, state.audit.length);
  assert.equal(verifyAudit(state.audit).valid, true);
});

test("demo identities contain no plaintext private keys", async () => {
  const state = await seeded();
  const serialized = JSON.stringify(state);
  assert.equal(serialized.includes("privateJwk"), false);
  assert.equal(serialized.includes('"privateKey"'), false);
  const voter = findIdentityByEmail(state, DEMO_ACCOUNTS.voter.email);
  assert.equal(voter.role, "voter");
  assert.equal(Boolean(voter.encryptedPrivateKey.ciphertext), true);
  assert.equal(voter.encryptedPrivateKey.algo, "AES-GCM-256");
  assert.equal(JSON.stringify(publicIdentity(voter)).includes("ciphertext"), false);
  assert.equal(JSON.stringify(publicIdentity(voter)).includes("passwordHash"), false);
});

test("demo accounts authenticate with the right password and fail closed otherwise", async () => {
  const state = await seeded();
  const admin = await authenticate(state, DEMO_ACCOUNTS.admin.email, DEMO_ACCOUNTS.admin.password, 1000);
  assert.equal(admin.ok, true);
  assert.equal(admin.session.role, "admin");
  assert.equal(admin.session.privateJwk, null);
  assert.equal((await authenticate(state, DEMO_ACCOUNTS.admin.email, "wrong", 1000)).ok, false);

  const officer = await authenticate(state, DEMO_ACCOUNTS.officer.email, DEMO_ACCOUNTS.officer.password, 1000);
  assert.equal(officer.session.role, "officer");

  const voter = await authenticate(state, DEMO_ACCOUNTS.voter.email, DEMO_ACCOUNTS.voter.password, 1000);
  assert.equal(voter.session.role, "voter");
  assert.equal(voter.session.privateJwk.kty, "EC");
  assert.equal(voter.session.privateJwk.crv, "P-256");
  assert.equal((await authenticate(state, DEMO_ACCOUNTS.voter.email, "WrongPass#2026", 1000)).ok, false);
  assert.equal((await authenticate(state, "nobody@ballotchain.demo", "whatever", 1000)).ok, false);
  assert.equal((await authenticate(state, DEMO_ACCOUNTS.admin.email, "", 1000)).ok, false);
});

test("sessions expire and roles are enforced by the state layer", async () => {
  const state = await seeded();
  const voter = await voterSession(state);
  assert.equal(sessionValid(voter, 1_800_000_000_000), true);
  assert.equal(sessionValid(voter, 1_800_000_000_000 + 31 * 60_000), false);
  assert.throws(() => requireSession({ ...voter, expiresAt: 0 }, ["voter"], 1000), /expired/i);
  assert.throws(() => requireSession(voter, ["admin"], 1_800_000_000_000), /different role/i);
  await assert.rejects(() => castVote(state, { session: { ...voter, expiresAt: 0 }, candidateId: "c-horizon", now: 1_800_000_000_000 }), /expired/i);
  await assert.rejects(() => setElectionStatus(state, { session: voter, action: "pause", now: 1_800_000_000_000 }), /different role/i);
});

test("a new voter can register, gets a key, and validation rejects bad input", async () => {
  const state = await seeded();
  assert.equal(validateRegistration({ name: "", email: "bad", voterId: "x", dob: "2015-01-01", password: "password" }).errors.length >= 4, true);
  assert.equal(validateRegistration({ name: "New Voter", email: "new@example.test", voterId: "BC-2026-9999", dob: "2000-01-01", password: "password" }).errors.some((message) => /letter and one number/i.test(message)), true);
  await assert.rejects(() => registerVoter(state, { name: "Under Age", email: "kid@example.test", voterId: "BC-2026-9998", dob: "2015-01-01", password: "Vote#2026" }, { now: 1000, iterations: ITER }), /at least 18/i);
  await assert.rejects(() => registerVoter(state, { name: "Duplicate", email: DEMO_ACCOUNTS.voter.email, voterId: "BC-2026-9997", dob: "2000-01-01", password: "Vote#2026" }, { now: 1000, iterations: ITER }), /email/i);
  await assert.rejects(() => registerVoter(state, { name: "Duplicate ID", email: "new@example.test", voterId: "BC-2026-0001", dob: "2000-01-01", password: "Vote#2026" }, { now: 1000, iterations: ITER }), /Voter ID/i);

  const before = state.audit.length;
  const made = await registerVoter(state, { name: "  New   Voter ", email: "NEW@example.test", voterId: "bc-2026-9999", dob: "2000-01-01", password: "Vote#2026" }, { now: 1000, iterations: ITER });
  assert.equal(made.identity.email, "new@example.test");
  assert.equal(made.identity.voterId, "BC-2026-9999");
  assert.equal(made.identity.role, "voter");
  assert.match(made.identity.address, /^0x[0-9a-f]{40}$/);
  assert.equal(made.privateJwk.kty, "EC");
  assert.equal(state.audit.length, before + 1);
  assert.equal(state.audit.at(-1).action, "registration");
  assert.equal(eligibleVoters(state).length, 9);

  const auth = await authenticate(state, "new@example.test", "Vote#2026", 1000);
  assert.equal(auth.ok, true);
  assert.equal(auth.session.role, "voter");
  assert.equal(auth.session.address, made.identity.address);
});

test("registration closes after voting ends", async () => {
  const state = await seeded();
  state.election.status = "ended";
  await assert.rejects(() => registerVoter(state, { name: "Late Voter", email: "late@example.test", voterId: "BC-2026-9996", dob: "2000-01-01", password: "Vote#2026" }, { now: 1000, iterations: ITER }), /closed/i);
});

test("the demo voter can cast exactly one signed ballot, which auto-mines", async () => {
  const state = await seeded();
  const session = await voterSession(state);
  assert.equal(getVoterBallot(state, session), null);
  const result = await castVote(state, { session, candidateId: "c-voice", now: 1_800_000_100_000 });
  assert.equal(result.mined, true, "the seeded pending ballot plus this one hits threshold 2");
  assert.equal(result.block.index, 4);
  assert.equal(result.block.transactions.length, 2);
  assert.equal(result.receipt.status, "mined");
  assert.equal(result.receipt.candidateName, "Sofia Alvarez");
  assert.equal(result.tx.voterAddress, session.address);
  assert.equal(hasVoted(state.blocks, state.pending, session.address), true);
  assert.equal(state.pending.length, 0);
  assert.equal(result.block.hash.startsWith("0"), true, "difficulty 1 target");
  assert.equal(state.audit.at(-1).action, "block_mined");

  const after = await verifyState(state);
  assert.equal(after.valid, true);
  assert.equal(after.chain.checks.transactions, 8);
  assert.equal(after.chain.checks.signaturesValid, 8);

  const ballot = getVoterBallot(state, session);
  assert.equal(ballot.candidateId, "c-voice");
  assert.equal(ballot.block, 4);

  await assert.rejects(() => castVote(state, { session, candidateId: "c-horizon", now: 1_800_000_200_000 }), /already cast/i);
  assert.equal(state.blocks.length, 5);
});

test("voting requires an open election and a real candidate", async () => {
  const state = await seeded();
  const session = await voterSession(state);
  await assert.rejects(() => castVote(state, { session, candidateId: "nope", now: 1 }), /choose a candidate/i);
  state.election.status = "paused";
  await assert.rejects(() => castVote(state, { session, candidateId: "c-horizon", now: 2 }), /paused/i);
  state.election.status = "ended";
  await assert.rejects(() => castVote(state, { session, candidateId: "c-horizon", now: 3 }), /closed/i);
  state.election.status = "open";
  const officer = await officerSession(state);
  await assert.rejects(() => castVote(state, { session: officer, candidateId: "c-horizon", now: 4 }), /different role/i);
});

test("manual mode queues ballots and an officer mines them into a block", async () => {
  const state = await seeded();
  const admin = await adminSession(state);
  await updateElectionSetting(state, { session: admin, key: "autoMineThreshold", value: 0, now: 5 });
  assert.equal(state.election.autoMineThreshold, 0);
  const voter = await voterSession(state);
  const result = await castVote(state, { session: voter, candidateId: "c-forward", now: 1_800_000_100_000 });
  assert.equal(result.mined, false);
  assert.equal(result.receipt.status, "pending");
  assert.equal(state.pending.length, 2);
  assert.equal(state.blocks.length, 4);
  assert.equal(getVoterBallot(state, voter).status, "pending");

  const officer = await officerSession(state);
  const block = await minePending(state, { session: officer, now: 1_800_000_110_000 });
  assert.equal(block.index, 4);
  assert.equal(block.transactions.length, 2);
  assert.equal(state.pending.length, 0);
  assert.equal(state.audit.at(-1).action, "block_mined");
  assert.equal(getVoterBallot(state, voter).status, "mined");

  await assert.rejects(() => minePending(state, { session: officer, now: 1_800_000_120_000 }), /no pending/i);
  await assert.rejects(() => minePending(state, { session: voter, now: 1_800_000_120_000 }), /different role/i);
});

test("officer controls follow valid state transitions and declare the winner", async () => {
  const state = await seeded();
  const officer = await officerSession(state);
  await assert.rejects(() => setElectionStatus(state, { session: officer, action: "resume", now: 1 }), /Cannot resume/i);

  await setElectionStatus(state, { session: officer, action: "pause", now: 1_800_000_200_000 });
  assert.equal(state.election.status, "paused");
  await setElectionStatus(state, { session: officer, action: "resume", now: 1_800_000_201_000 });
  assert.equal(state.election.status, "open");
  await setElectionStatus(state, { session: officer, action: "end", now: 1_800_000_202_000 });
  assert.equal(state.election.status, "ended");
  await assert.rejects(() => setElectionStatus(state, { session: officer, action: "declare", now: 1_800_000_203_000 }), /pending ballots/i);
  await minePending(state, { session: officer, now: 1_800_000_204_000 });
  await setElectionStatus(state, { session: officer, action: "declare", now: 1_800_000_205_000 });
  assert.equal(state.election.status, "declared");
  assert.equal(state.election.winnerId, "c-horizon");
  assert.equal(state.election.declaredAt, 1_800_000_205_000);
  assert.equal(state.audit.at(-1).action, "election_declare");
  const summary = electionSummary(state);
  assert.equal(summary.status, "declared");
  assert.equal(summary.winner.id, "c-horizon");
  assert.equal(summary.confirmed, 7);
});

test("declaring a tie produces no winner, and declaring an empty count names no one", async () => {
  const tieState = await seeded();
  const officer = await officerSession(tieState);
  tieState.election.status = "ended";
  tieState.pending = [];
  tieState.blocks = [
    tieState.blocks[0],
    {
      transactions: [
        { candidateId: "c-horizon", voterAddress: "0x" + "1".repeat(40) },
        { candidateId: "c-forward", voterAddress: "0x" + "2".repeat(40) },
      ],
    },
  ];
  await setElectionStatus(tieState, { session: officer, action: "declare", now: 5000 });
  assert.equal(tieState.election.status, "declared");
  assert.equal(tieState.election.winnerId, null);
  assert.match(tieState.audit.at(-1).detail, /tie/i);
  assert.equal(electionSummary(tieState).winner, null);
  assert.equal(getTallies(tieState).leader.tied, true);

  const emptyState = await seeded();
  const emptyOfficer = await officerSession(emptyState);
  emptyState.election.status = "ended";
  emptyState.pending = [];
  emptyState.blocks = [emptyState.blocks[0]];
  await setElectionStatus(emptyState, { session: emptyOfficer, action: "declare", now: 6000 });
  assert.equal(emptyState.election.winnerId, null);
  assert.match(emptyState.audit.at(-1).detail, /no ballots/i);
});

test("a draft can be started and an officer can add a candidate", async () => {
  const state = await seeded();
  state.election.status = "draft";
  const officer = await officerSession(state);
  await setElectionStatus(state, { session: officer, action: "start", now: 100 });
  assert.equal(state.election.status, "open");
  const added = await addCandidate(state, { session: officer, candidate: { name: "Priya Rao", party: "Open List", tagline: "More labs, fewer queues.", color: "#7bf1a8" }, now: 200 });
  assert.equal(added.id, "c-priya-rao");
  assert.equal(added.initials, "PR");
  assert.equal(state.candidates.length, 5);
  await assert.rejects(() => addCandidate(state, { session: officer, candidate: { name: "A", party: "B", tagline: "C" }, now: 1 }), /2–60/i);
  const voter = await voterSession(state);
  await assert.rejects(() => addCandidate(state, { session: voter, candidate: { name: "Eve", party: "Eve", tagline: "Eve" }, now: 1 }), /different role/i);
  state.election.status = "ended";
  await assert.rejects(() => addCandidate(state, { session: officer, candidate: { name: "Late", party: "Late", tagline: "Late" }, now: 1 }), /after voting ends/i);
});

test("only admins can change difficulty and the auto-mine threshold", async () => {
  const state = await seeded();
  const admin = await adminSession(state);
  const officer = await officerSession(state);
  await updateElectionSetting(state, { session: admin, key: "difficulty", value: 4, now: 500 });
  assert.equal(state.election.difficulty, 4);
  assert.equal(state.audit.at(-1).action, "setting_updated");
  await updateElectionSetting(state, { session: admin, key: "autoMineThreshold", value: 1, now: 501 });
  assert.equal(state.election.autoMineThreshold, 1);
  await assert.rejects(() => updateElectionSetting(state, { session: admin, key: "difficulty", value: 9, now: 502 }), /2, 3 or 4/);
  await assert.rejects(() => updateElectionSetting(state, { session: admin, key: "autoMineThreshold", value: 9, now: 503 }), /0–5/);
  await assert.rejects(() => updateElectionSetting(state, { session: officer, key: "difficulty", value: 2, now: 504 }), /different role/i);
  await assert.rejects(() => updateElectionSetting(state, { session: admin, key: "secret", value: 2, now: 505 }), /not editable/i);
});

test("turnout, tallies and per-voter receipts are computed from the chain", async () => {
  const state = await seeded();
  const t = turnout(state);
  assert.equal(t.eligible, 8);
  assert.equal(t.cast, 7);
  assert.equal(t.confirmed, 6);
  assert.equal(t.pending, 1);
  assert.equal(t.turnoutPct, 88);
  const tallies = getTallies(state);
  assert.deepEqual(tallies.counts, { "c-horizon": 3, "c-forward": 2, "c-voice": 1, "c-independent": 0 });
  assert.deepEqual(tallies.pendingCounts, { "c-horizon": 0, "c-forward": 0, "c-voice": 0, "c-independent": 1 });
  assert.equal(tallies.leader.id, "c-horizon");
  assert.equal(tallies.leader.count, 3);
  const summary = electionSummary(state);
  assert.equal(summary.blocks, 4);
  assert.equal(summary.leader.id, "c-horizon");
  assert.equal(summary.winner, null);
  assert.equal(getVoterBallot(state, null), null);
  const session = await voterSession(state);
  assert.equal(getVoterBallot(state, session), null);
  assert.equal(getVoterBallot(state, { role: "admin", address: null }), null);
});

test("verification spots a tampered ballot, a tampered audit trail and the drill leaves state untouched", async () => {
  const state = await seeded();
  const before = JSON.stringify(state.blocks);
  const drill = await tamperDrill(state);
  assert.equal(drill.detected, true);
  assert.equal(drill.tamperedCandidateId, "c-tampered");
  assert.ok(drill.report.issues.some((issue) => issue.code === "bad-transaction"));
  assert.equal(JSON.stringify(state.blocks), before);
  assert.equal((await verifyState(state)).valid, true);

  const tampered = structuredClone(state);
  tampered.blocks[1].transactions[0].candidateId = "c-voice";
  const tamperedReport = await verifyState(tampered);
  assert.equal(tamperedReport.valid, false);
  assert.equal(tamperedReport.chain.valid, false);

  const badAudit = structuredClone(state);
  badAudit.audit[2].detail = "rewritten history";
  const auditReport = verifyAudit(badAudit.audit);
  assert.equal(auditReport.valid, false);
  assert.ok(auditReport.issues.some((issue) => issue.code === "bad-audit-hash"));
  const whole = await verifyState(badAudit);
  assert.equal(whole.valid, false);
  assert.equal(whole.audit.valid, false);
});

test("public export strips PII, verifies, and catches a tampered export", async () => {
  const state = await seeded();
  const admin = await adminSession(state);
  const ledger = exportPublic(state, { actor: admin });
  assert.equal(ledger.format, "ballotchain-public-ledger");
  assert.equal(ledger.blocks.length, 4);
  assert.equal(ledger.candidates.length, 4);
  const serialized = JSON.stringify(ledger);
  assert.equal(serialized.includes("admin@ballotchain.demo"), false);
  assert.equal(serialized.includes("encryptedPrivateKey"), false);
  assert.equal(serialized.includes("voter@ballotchain.demo"), false);
  assert.equal(state.audit.at(-1).action, "ledger_exported");

  const report = await verifyPublicLedger(ledger);
  assert.equal(report.valid, true);
  assert.equal(report.checks.blocks, 4);
  assert.equal(report.checks.signaturesValid, 6);

  const tampered = structuredClone(ledger);
  tampered.blocks[1].transactions[0].candidateId = "c-voice";
  const bad = await verifyPublicLedger(tampered);
  assert.equal(bad.valid, false);
  const junk = await verifyPublicLedger({ hello: "world" });
  assert.equal(junk.valid, false);
  assert.match(junk.error, /not a BallotChain public ledger/i);
});

test("backup export is admin-only and includes the full state", async () => {
  const state = await seeded();
  const admin = await adminSession(state);
  const officer = await officerSession(state);
  await assert.rejects(() => Promise.resolve().then(() => createBackup(state, { session: officer, now: 1 })), /different role/i);
  const backup = createBackup(state, { session: admin, now: 1_800_000_300_000 });
  assert.equal(backup.format, "ballotchain-backup");
  assert.equal(backup.state.blocks.length, 4);
  assert.equal(backup.state.identities.length, 10);
  assert.equal(backup.state.audit.at(-1).action, "backup_exported");
  assert.match(backup.warning, /Private/i);
});

test("login failure, login and logout produce chained audit records", async () => {
  const state = await seeded();
  const before = state.audit.length;
  noteLoginFailure(state, "voter@ballotchain.demo", 100);
  assert.equal(state.audit.at(-1).action, "login_failed");
  assert.equal(state.audit.at(-1).actor, "voter@ballotchain.demo");
  const session = await voterSession(state);
  noteLogin(state, session, 200);
  assert.equal(state.audit.at(-1).action, "login");
  assert.equal(state.audit.at(-1).role, "voter");
  assert.equal(state.audit.at(-1).actor, session.address);
  noteLogout(state, session, 300);
  assert.equal(state.audit.at(-1).action, "logout");
  assert.equal(state.audit.length, before + 3);
  assert.equal(verifyAudit(state.audit).valid, true);
});

test("state survives storage round-trips and rejects corrupt or wrong-version data", async () => {
  const state = await seeded();
  const storage = memoryStorage();
  assert.equal(saveState(state, storage), true);
  const loaded = loadState(storage);
  assert.equal(loaded.election.id, state.election.id);
  assert.equal(loaded.blocks.length, 4);
  assert.equal(loaded.identities.length, 10);
  assert.equal(validState(loaded), true);

  storage.setItem(STORAGE_KEY, "{not-json");
  assert.equal(loadState(storage), null);
  storage.setItem(STORAGE_KEY, JSON.stringify({ ...state, version: 99 }));
  assert.equal(loadState(storage), null);
  storage.setItem(STORAGE_KEY, JSON.stringify({ ...state, blocks: null }));
  assert.equal(loadState(storage), null);
  assert.equal(loadState(memoryStorage()), null);
});

test("BallotError carries a stable code and message", () => {
  const error = new BallotError("No.", "nope");
  assert.equal(error.name, "BallotError");
  assert.equal(error.code, "nope");
  assert.equal(error.message, "No.");
  assert.equal(error instanceof Error, true);
});
