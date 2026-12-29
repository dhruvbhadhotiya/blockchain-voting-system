import test from "node:test";
import assert from "node:assert/strict";

import { generateVoterKeys, addressFromPublicKey } from "../assets/crypto.js";
import {
  GENESIS_PREVIOUS,
  EMPTY_MERKLE,
  computeBlockHash,
  computeMerkleRoot,
  merkleProof,
  verifyMerkleProof,
  mineBlock,
  createGenesisBlock,
  createNextBlock,
  createVoteTransaction,
  verifyVoteTransaction,
  verifyChain,
  hasVoted,
  findVoterTransaction,
  tallyVotes,
  leaderFromCounts,
  chainStats,
  runTamperDrill,
  exportPublicLedger,
  tallyVotes as tally,
  normalizeDifficulty,
} from "../assets/ledger.js";

const candidates = [
  { id: "c-horizon", name: "Maya Chen", party: "Horizon Union", tagline: "A clearer campus.", color: "#5ee7f7" },
  { id: "c-forward", name: "Arjun Mehta", party: "Campus Forward", tagline: "Move the middle.", color: "#a78bfa" },
  { id: "c-voice", name: "Sofia Alvarez", party: "Student Voice", tagline: "Every lab, every library.", color: "#ff5fd2" },
  { id: "c-independent", name: "Noah Williams", party: "Independent", tagline: "No colour but the truth.", color: "#ffcb6b" },
];

async function makeVoter() {
  const keys = await generateVoterKeys();
  return { ...keys, address: addressFromPublicKey(keys.publicJwk) };
}

async function makeChain() {
  const voters = [await makeVoter(), await makeVoter(), await makeVoter()];
  const genesis = await createGenesisBlock({ timestamp: 1_700_000_000_000, difficulty: 2 });
  const tx1 = await createVoteTransaction({ electionId: "e1", candidateId: "c-horizon", publicJwk: voters[0].publicJwk, privateJwk: voters[0].privateJwk, timestamp: 1_700_000_001_000, nonce: 0 });
  const tx2 = await createVoteTransaction({ electionId: "e1", candidateId: "c-forward", publicJwk: voters[1].publicJwk, privateJwk: voters[1].privateJwk, timestamp: 1_700_000_002_000, nonce: 0 });
  const tx3 = await createVoteTransaction({ electionId: "e1", candidateId: "c-horizon", publicJwk: voters[2].publicJwk, privateJwk: voters[2].privateJwk, timestamp: 1_700_000_003_000, nonce: 0 });
  const block1 = await mineBlock(createNextBlock([genesis], [tx1, tx2], { timestamp: 1_700_000_010_000, difficulty: 2 }), 2);
  const block2 = await mineBlock(createNextBlock([genesis, block1], [tx3], { timestamp: 1_700_000_020_000, difficulty: 2 }), 2);
  return { voters, blocks: [genesis, block1, block2], transactions: [tx1, tx2, tx3] };
}

test("difficulty normalisation keeps mining in a sane range", () => {
  assert.equal(normalizeDifficulty(3), 3);
  assert.equal(normalizeDifficulty(99), 6);
  assert.equal(normalizeDifficulty(-4), 0);
  assert.equal(normalizeDifficulty("abc"), 3);
});

test("a signed vote verifies and any change to the payload is caught", async () => {
  const voter = await makeVoter();
  const tx = await createVoteTransaction({
    electionId: "e1",
    candidateId: "c-horizon",
    publicJwk: voter.publicJwk,
    privateJwk: voter.privateJwk,
    timestamp: 1_700_000_000_000,
    nonce: 7,
  });
  assert.equal(tx.voterAddress, voter.address);
  assert.equal(tx.id.slice(0, 2), "0x");
  assert.equal(tx.id.length, 66);
  const ok = await verifyVoteTransaction(tx);
  assert.deepEqual(ok, { valid: true, reasons: [] });

  const editedCandidate = { ...tx, candidateId: "c-forward" };
  const edited = await verifyVoteTransaction(editedCandidate);
  assert.equal(edited.valid, false);
  assert.ok(edited.reasons.includes("bad-signature"));
  assert.ok(edited.reasons.includes("id-mismatch"));

  const editedAddress = { ...tx, voterAddress: "0x" + "a".repeat(40) };
  const address = await verifyVoteTransaction(editedAddress);
  assert.equal(address.valid, false);
  assert.ok(address.reasons.includes("address-mismatch"));
  assert.ok(address.reasons.includes("bad-signature"));

  const editedNonce = { ...tx, nonce: 8 };
  assert.equal((await verifyVoteTransaction(editedNonce)).valid, false);

  const wrongKeyTx = { ...tx, publicKey: (await makeVoter()).publicJwk };
  assert.equal((await verifyVoteTransaction(wrongKeyTx)).valid, false);
});

test("a missing transaction or bad signature fails closed", async () => {
  assert.equal((await verifyVoteTransaction(null)).valid, false);
  assert.equal((await verifyVoteTransaction({})).reasons.includes("missing-fields"), true);
  const voter = await makeVoter();
  const tx = await createVoteTransaction({ electionId: "e1", candidateId: "c-horizon", publicJwk: voter.publicJwk, privateJwk: voter.privateJwk, timestamp: 1, nonce: 0 });
  const bad = await verifyVoteTransaction({ ...tx, signature: "AAAA" });
  assert.equal(bad.valid, false);
  assert.ok(bad.reasons.includes("bad-signature"));
});

test("the Merkle root commits to every ballot and proofs verify", async () => {
  const { transactions } = await makeChain();
  assert.equal(computeMerkleRoot([]), EMPTY_MERKLE);
  assert.equal(computeMerkleRoot([transactions[0]]), computeMerkleRoot([transactions[0]]));
  const root = computeMerkleRoot(transactions);
  assert.equal(root.length, 64);
  assert.notEqual(root, computeMerkleRoot([transactions[0], transactions[2], transactions[1]]));
  for (let i = 0; i < transactions.length; i += 1) {
    const proof = merkleProof(transactions, i);
    assert.equal(proof.root, root);
    assert.equal(verifyMerkleProof(proof.leaf, proof.proof, root), true);
    const editedLeaf = proof.leaf.slice(0, -1) + (proof.leaf.endsWith("0") ? "1" : "0");
    assert.equal(verifyMerkleProof(editedLeaf, proof.proof, root), false);
  }
  assert.equal(merkleProof(transactions, 99), null);
  assert.equal(merkleProof([], 0), null);
});

test("proof-of-work mining meets the target and can report progress", async () => {
  const genesis = await createGenesisBlock({ timestamp: 1000, difficulty: 2 });
  assert.equal(genesis.index, 0);
  assert.equal(genesis.previousHash, GENESIS_PREVIOUS);
  assert.equal(genesis.transactions.length, 0);
  assert.equal(genesis.merkleRoot, EMPTY_MERKLE);
  assert.equal(genesis.difficulty, 2);
  assert.equal(genesis.hash.startsWith("00"), true);
  assert.equal(genesis.hash, computeBlockHash(genesis));

  const progress = [];
  const mined = await mineBlock(
    { index: 1, timestamp: 2000, previousHash: genesis.hash, transactions: [], difficulty: 2 },
    2,
    { onProgress: (update) => progress.push(update), chunkSize: 5 },
  );
  assert.equal(mined.hash.startsWith("00"), true);
  assert.ok(progress.length >= 1);
  assert.equal(progress[progress.length - 1].done, true);
});

test("a fresh chain verifies links, hashes, PoW, roots, signatures and candidates", async () => {
  const { blocks } = await makeChain();
  const report = await verifyChain(blocks, { electionId: "e1", candidateIds: candidates.map((c) => c.id) });
  assert.equal(report.valid, true);
  assert.deepEqual(report.issues, []);
  assert.equal(report.checks.blocks, 3);
  assert.equal(report.checks.transactions, 3);
  assert.equal(report.checks.signaturesValid, 3);
  assert.equal(report.checks.powValid, 3);
  assert.equal(report.checks.merkleValid, 3);
  assert.equal(report.checks.linksValid, 2);
  assert.equal(report.checks.noDoubleVotes, true);
  assert.equal(report.checks.electionMatches, true);
  assert.equal(report.checks.candidatesValid, true);
});

test("tampered transactions, broken links, bad PoW and wrong candidates are all reported", async () => {
  const { blocks } = await makeChain();

  const tampered = structuredClone(blocks);
  tampered[1].transactions[0].candidateId = "c-voice";
  const report1 = await verifyChain(tampered, { electionId: "e1", candidateIds: candidates.map((c) => c.id) });
  assert.equal(report1.valid, false);
  assert.ok(report1.issues.some((issue) => issue.code === "merkle-root"));
  assert.ok(report1.issues.some((issue) => issue.code === "bad-transaction"));

  const brokenLink = structuredClone(blocks);
  brokenLink[2].previousHash = "f".repeat(64);
  const report2 = await verifyChain(brokenLink, { electionId: "e1" });
  assert.equal(report2.checks.linksInvalid, 1);
  assert.ok(report2.issues.some((issue) => issue.code === "broken-link"));

  const badPow = structuredClone(blocks);
  badPow[1].nonce += 1;
  badPow[1].hash = computeBlockHash(badPow[1]);
  const report3 = await verifyChain(badPow, { electionId: "e1" });
  assert.ok(report3.issues.some((issue) => issue.code === "proof-of-work"));

  const wrongElection = await verifyChain(blocks, { electionId: "e2" });
  assert.equal(wrongElection.checks.electionMatches, false);
  assert.ok(wrongElection.issues.some((issue) => issue.code === "wrong-election"));

  const unknownCandidate = await verifyChain(blocks, { electionId: "e1", candidateIds: ["c-horizon"] });
  assert.equal(unknownCandidate.checks.candidatesValid, false);
  assert.ok(unknownCandidate.issues.some((issue) => issue.code === "unknown-candidate"));
});

test("a voter cannot appear twice, even in different blocks", async () => {
  const { voters, blocks } = await makeChain();
  const duplicate = await createVoteTransaction({
    electionId: "e1",
    candidateId: "c-voice",
    publicJwk: voters[0].publicJwk,
    privateJwk: voters[0].privateJwk,
    timestamp: 1_700_000_030_000,
    nonce: 1,
  });
  const extra = await mineBlock(createNextBlock(blocks, [duplicate], { timestamp: 1_700_000_040_000, difficulty: 2 }), 2);
  const report = await verifyChain([...blocks, extra], { electionId: "e1" });
  assert.equal(report.checks.noDoubleVotes, false);
  assert.ok(report.issues.some((issue) => issue.code === "duplicate-vote"));
});

test("the tamper drill catches a silently edited ballot without touching the original", async () => {
  const { blocks } = await makeChain();
  const before = JSON.stringify(blocks);
  const drill = await runTamperDrill(blocks, {
    electionId: "e1",
    candidateIds: candidates.map((c) => c.id),
    replacementCandidateId: "c-voice",
  });
  assert.equal(drill.detected, true);
  assert.equal(drill.blockIndex, 1);
  assert.equal(drill.originalCandidateId, "c-horizon");
  assert.equal(drill.tamperedCandidateId, "c-voice");
  assert.ok(drill.report.issues.some((issue) => issue.code === "merkle-root"));
  assert.ok(drill.report.issues.some((issue) => issue.code === "bad-transaction"));
  assert.equal(JSON.stringify(blocks), before, "original chain is untouched");
  const stillValid = await verifyChain(blocks, { electionId: "e1" });
  assert.equal(stillValid.valid, true);
});

test("tallies count confirmed and pending votes separately", async () => {
  const { blocks, voters, transactions } = await makeChain();
  const pendingTx = await createVoteTransaction({ electionId: "e1", candidateId: "c-independent", publicJwk: voters[0].publicJwk, privateJwk: voters[0].privateJwk, timestamp: 1_700_000_050_000, nonce: 2 });
  const tallies = tally(blocks, [pendingTx], candidates);
  assert.equal(tallies.confirmed, 3);
  assert.equal(tallies.pending, 1);
  assert.equal(tallies.total, 4);
  assert.deepEqual(tallies.counts, { "c-horizon": 2, "c-forward": 1, "c-voice": 0, "c-independent": 0 });
  assert.deepEqual(tallies.pendingCounts, { "c-horizon": 0, "c-forward": 0, "c-voice": 0, "c-independent": 1 });

  assert.equal(hasVoted(blocks, [], voters[0].address), true);
  assert.equal(hasVoted(blocks, [], voters[0].address), true);
  assert.equal(findVoterTransaction(blocks, [], voters[0].address).tx.id, transactions[0].id);
  assert.equal(hasVoted(blocks, [], "0x" + "b".repeat(40)), false);
  assert.equal(findVoterTransaction(blocks, [], "0x" + "b".repeat(40)), null);

  const leader = leaderFromCounts(tallies.counts, candidates);
  assert.equal(leader.id, "c-horizon");
  assert.equal(leader.count, 2);
  assert.equal(leader.tied, false);
  const tie = leaderFromCounts({ "c-horizon": 2, "c-forward": 2, "c-voice": 1, "c-independent": 0 }, candidates);
  assert.equal(tie.tied, true);
  assert.deepEqual(tie.tiedIds.sort(), ["c-forward", "c-horizon"]);
  assert.equal(chainStats(blocks, [pendingTx]).blocks, 3);
  assert.equal(chainStats(blocks, [pendingTx]).pending, 1);
});

test("public ledger export contains ballots and public keys but no PII or private keys", async () => {
  const { blocks } = await makeChain();
  const state = {
    election: { id: "e1", title: "Test", position: "President", status: "open", difficulty: 2, declaredAt: null, winnerId: null },
    candidates,
    blocks,
    identities: [{ email: "private@example.test", encryptedPrivateKey: { ciphertext: "secret" } }],
  };
  const exported = exportPublicLedger(state);
  assert.equal(exported.format, "ballotchain-public-ledger");
  assert.equal(exported.election.id, "e1");
  assert.equal(exported.blocks.length, 3);
  assert.equal(exported.candidates.length, 4);
  const serialized = JSON.stringify(exported);
  assert.equal(serialized.includes("private@example.test"), false);
  assert.equal(serialized.includes("encryptedPrivateKey"), false);
  assert.equal(serialized.includes("ciphertext"), false);
});
