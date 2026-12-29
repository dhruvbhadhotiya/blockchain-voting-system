/**
 * BallotChain ledger primitives.
 *
 * A block commits to its transactions through a Merkle root and a SHA-256
 * proof-of-work hash over its header. Each vote is an ECDSA P-256 signature
 * over a canonical payload; the on-chain address is derived from the public
 * key, so a vote cannot be moved to another wallet or silently edited.
 */

import {
  sha256Hex,
  canonicalJson,
  addressFromPublicKey,
  signPayload,
  verifyPayload,
  cleanPublicJwk,
} from "./crypto.js";

export const GENESIS_PREVIOUS = "0".repeat(64);
export const EMPTY_MERKLE = sha256Hex("");
export const BLOCK_VERSION = 1;
export const MAX_DIFFICULTY = 6;
export const MIN_DIFFICULTY = 0;
export const DEFAULT_DIFFICULTY = 3;

function clone(value) {
  return typeof structuredClone === "function" ? structuredClone(value) : JSON.parse(JSON.stringify(value));
}

/** The exact payload a voter signs (everything except tx id / signature). */
export function votePayload(tx) {
  return {
    electionId: tx.electionId,
    voterAddress: tx.voterAddress,
    candidateId: tx.candidateId,
    timestamp: tx.timestamp,
    nonce: tx.nonce,
  };
}

export function computeTransactionId(tx) {
  return `0x${sha256Hex(
    canonicalJson({
      ...votePayload(tx),
      publicKey: cleanPublicJwk(tx.publicKey || {}),
      signature: tx.signature,
    }),
  )}`;
}

/**
 * Create a signed vote transaction. The caller supplies the private JWK in
 * memory (decrypted at login); it is never persisted in plaintext.
 */
export async function createVoteTransaction({ electionId, candidateId, publicJwk, privateJwk, timestamp = Date.now(), nonce = 0 }) {
  if (!electionId) throw new Error("electionId is required.");
  if (!candidateId) throw new Error("candidateId is required.");
  if (!publicJwk || !privateJwk) throw new Error("A voter keypair is required to sign a ballot.");
  const voterAddress = addressFromPublicKey(publicJwk);
  const payload = { electionId, voterAddress, candidateId, timestamp: Number(timestamp), nonce: Number(nonce) };
  const signature = await signPayload(payload, privateJwk);
  const tx = {
    electionId,
    voterAddress,
    candidateId,
    timestamp: Number(timestamp),
    nonce: Number(nonce),
    publicKey: cleanPublicJwk(publicJwk),
    signature,
  };
  tx.id = computeTransactionId(tx);
  return tx;
}

export async function verifyVoteTransaction(tx) {
  const reasons = [];
  if (!tx || typeof tx !== "object") return { valid: false, reasons: ["missing-transaction"] };
  if (!tx.electionId || !tx.candidateId || !tx.voterAddress || !tx.publicKey || !tx.signature) {
    reasons.push("missing-fields");
  }
  if (Number.isFinite(tx.timestamp) === false || Number.isFinite(tx.nonce) === false) reasons.push("bad-amounts");
  if (!reasons.length) {
    try {
      const derived = addressFromPublicKey(tx.publicKey);
      if (derived !== tx.voterAddress) reasons.push("address-mismatch");
    } catch {
      reasons.push("invalid-public-key");
    }
    try {
      if (computeTransactionId(tx) !== tx.id) reasons.push("id-mismatch");
    } catch {
      reasons.push("id-mismatch");
    }
    let signatureOk = false;
    if (!reasons.some((reason) => reason === "invalid-public-key")) {
      try {
        signatureOk = await verifyPayload(votePayload(tx), tx.signature, tx.publicKey);
      } catch {
        signatureOk = false;
      }
    }
    if (!signatureOk) reasons.push("bad-signature");
  }
  return { valid: reasons.length === 0, reasons };
}

// ─── Merkle tree ────────────────────────────────────────────────────────────

function transactionLeaf(tx) {
  return sha256Hex(canonicalJson(tx));
}

function pairHash(left, right) {
  return sha256Hex(`${left}${right}`);
}

export function computeMerkleRoot(transactions = []) {
  if (!transactions.length) return EMPTY_MERKLE;
  let layer = transactions.map(transactionLeaf);
  while (layer.length > 1) {
    const next = [];
    for (let i = 0; i < layer.length; i += 2) {
      next.push(pairHash(layer[i], layer[i + 1] ?? layer[i]));
    }
    layer = next;
  }
  return layer[0];
}

/** Merkle inclusion proof for one transaction. */
export function merkleProof(transactions = [], index = 0) {
  if (!Number.isInteger(index) || index < 0 || index >= transactions.length) return null;
  let layer = transactions.map(transactionLeaf);
  const leaf = layer[index];
  const proof = [];
  let cursor = index;
  while (layer.length > 1) {
    const sibling = cursor % 2 === 0 ? cursor + 1 : cursor - 1;
    proof.push({ hash: layer[sibling] ?? layer[cursor], side: cursor % 2 === 0 ? "right" : "left" });
    const next = [];
    for (let i = 0; i < layer.length; i += 2) next.push(pairHash(layer[i], layer[i + 1] ?? layer[i]));
    layer = next;
    cursor = Math.floor(cursor / 2);
  }
  return { leaf, proof, root: layer[0] };
}

export function verifyMerkleProof(leaf, proof = [], root) {
  let current = leaf;
  for (const step of proof) {
    current = step.side === "right" ? pairHash(current, step.hash) : pairHash(step.hash, current);
  }
  return current === root;
}

// ─── Blocks + mining ────────────────────────────────────────────────────────

export function computeBlockHash(block) {
  return sha256Hex(
    canonicalJson({
      version: block.version ?? BLOCK_VERSION,
      index: block.index,
      timestamp: block.timestamp,
      previousHash: block.previousHash,
      merkleRoot: block.merkleRoot,
      nonce: block.nonce,
      difficulty: block.difficulty,
    }),
  );
}

export function normalizeDifficulty(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return DEFAULT_DIFFICULTY;
  return Math.max(MIN_DIFFICULTY, Math.min(MAX_DIFFICULTY, Math.round(number)));
}

export async function mineBlock(block, difficulty = DEFAULT_DIFFICULTY, { onProgress = null, startNonce = 0, chunkSize = 400 } = {}) {
  const level = normalizeDifficulty(difficulty);
  const prefix = "0".repeat(level);
  const base = {
    version: block.version ?? BLOCK_VERSION,
    index: block.index,
    timestamp: block.timestamp,
    previousHash: block.previousHash,
    transactions: clone(block.transactions || []),
    merkleRoot: computeMerkleRoot(block.transactions || []),
    difficulty: level,
  };
  let nonce = Math.max(0, Math.floor(Number(startNonce) || 0));
  let attempts = 0;
  let lastHash = "";
  for (;;) {
    const candidate = { ...base, nonce };
    lastHash = computeBlockHash(candidate);
    attempts += 1;
    if (lastHash.startsWith(prefix)) {
      const mined = { ...candidate, nonce, hash: lastHash, attempts };
      onProgress?.({ nonce, attempts, hash: lastHash, difficulty: level, done: true });
      return mined;
    }
    nonce += 1;
    if (attempts % Math.max(1, chunkSize) === 0) {
      onProgress?.({ nonce, attempts, hash: lastHash, difficulty: level, done: false });
      // Yield so the mining animation and the focus timer keep breathing.
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
  }
}

export async function createGenesisBlock({ timestamp = Date.now(), difficulty = DEFAULT_DIFFICULTY, onProgress = null } = {}) {
  return mineBlock(
    {
      version: BLOCK_VERSION,
      index: 0,
      timestamp,
      previousHash: GENESIS_PREVIOUS,
      transactions: [],
      merkleRoot: EMPTY_MERKLE,
      difficulty,
    },
    difficulty,
    { onProgress },
  );
}

export function createNextBlock(blocks, transactions, { timestamp = Date.now(), difficulty = DEFAULT_DIFFICULTY } = {}) {
  const previous = blocks[blocks.length - 1];
  return {
    version: BLOCK_VERSION,
    index: blocks.length,
    timestamp,
    previousHash: previous?.hash || GENESIS_PREVIOUS,
    transactions: clone(transactions),
    merkleRoot: computeMerkleRoot(transactions),
    nonce: 0,
    difficulty: normalizeDifficulty(difficulty),
  };
}

// ─── Chain verification ─────────────────────────────────────────────────────

/**
 * Verify links, block hashes, proof-of-work, Merkle roots, transaction ids,
 * ECDSA signatures, election ids, candidate ids and duplicate votes.
 * Returns every issue instead of stopping at the first one.
 */
export async function verifyChain(blocks, { electionId = null, candidateIds = null } = {}) {
  const issues = [];
  const candidates = Array.isArray(candidateIds) ? new Set(candidateIds) : null;
  const seenVoters = new Map();
  const checks = {
    blocks: 0,
    transactions: 0,
    signaturesValid: 0,
    signaturesInvalid: 0,
    powValid: 0,
    powInvalid: 0,
    merkleValid: 0,
    merkleInvalid: 0,
    linksValid: 0,
    linksInvalid: 0,
    noDoubleVotes: true,
    electionMatches: true,
    candidatesValid: true,
  };

  if (!Array.isArray(blocks) || !blocks.length) {
    return { valid: false, issues: [{ block: null, code: "empty-chain", message: "The chain has no blocks." }], checks };
  }

  for (let i = 0; i < blocks.length; i += 1) {
    const block = blocks[i];
    if (!block || typeof block !== "object") {
      issues.push({ block: i, code: "malformed-block", message: `Block ${i} is missing.` });
      continue;
    }
    checks.blocks += 1;
    if (block.index !== i) issues.push({ block: i, code: "bad-index", message: `Block ${i} claims index ${block.index}.` });
    if (i === 0) {
      if (block.previousHash !== GENESIS_PREVIOUS) issues.push({ block: 0, code: "bad-genesis", message: "Genesis previous hash is not zero." });
      if (block.transactions?.length) issues.push({ block: 0, code: "genesis-transactions", message: "The genesis block must be empty." });
    } else {
      const previous = blocks[i - 1];
      if (block.previousHash !== previous?.hash) {
        checks.linksInvalid += 1;
        issues.push({ block: i, code: "broken-link", message: `Block ${i} does not point at block ${i - 1}'s hash.` });
      } else {
        checks.linksValid += 1;
      }
    }

    const expectedMerkle = computeMerkleRoot(block.transactions || []);
    if (expectedMerkle !== block.merkleRoot) {
      checks.merkleInvalid += 1;
      issues.push({ block: i, code: "merkle-root", message: `Block ${i} transactions do not match its Merkle root.` });
    } else {
      checks.merkleValid += 1;
    }

    const expectedHash = computeBlockHash(block);
    if (expectedHash !== block.hash) {
      issues.push({ block: i, code: "hash-mismatch", message: `Block ${i} hash does not match its header.` });
    }

    const level = Number(block.difficulty);
    const prefix = "0".repeat(Math.max(0, Number.isFinite(level) ? level : 0));
    if (prefix && !String(block.hash || "").startsWith(prefix)) {
      checks.powInvalid += 1;
      issues.push({ block: i, code: "proof-of-work", message: `Block ${i} does not meet difficulty ${level}.` });
    } else if (!Number.isFinite(level) || level < 0 || level > MAX_DIFFICULTY || !Number.isInteger(level)) {
      checks.powInvalid += 1;
      issues.push({ block: i, code: "bad-difficulty", message: `Block ${i} has an invalid difficulty.` });
    } else {
      checks.powValid += 1;
    }

    if (typeof block.timestamp !== "number" || !Number.isFinite(block.timestamp)) {
      issues.push({ block: i, code: "bad-timestamp", message: `Block ${i} has no valid timestamp.` });
    }

    for (let j = 0; j < (block.transactions || []).length; j += 1) {
      const tx = block.transactions[j];
      checks.transactions += 1;
      const verification = await verifyVoteTransaction(tx);
      if (verification.valid) checks.signaturesValid += 1;
      else {
        checks.signaturesInvalid += 1;
        issues.push({
          block: i,
          tx: j,
          code: "bad-transaction",
          message: `Transaction ${j} in block ${i} failed: ${verification.reasons.join(", ")}.`,
        });
      }
      if (electionId && tx.electionId !== electionId) {
        checks.electionMatches = false;
        issues.push({ block: i, tx: j, code: "wrong-election", message: `Transaction ${j} belongs to another election.` });
      }
      if (candidates && !candidates.has(tx.candidateId)) {
        checks.candidatesValid = false;
        issues.push({ block: i, tx: j, code: "unknown-candidate", message: `Transaction ${j} names an unknown candidate.` });
      }
      const existing = seenVoters.get(tx.voterAddress);
      if (existing !== undefined) {
        checks.noDoubleVotes = false;
        issues.push({
          block: i,
          tx: j,
          code: "duplicate-vote",
          message: `Voter ${tx.voterAddress.slice(0, 10)}… already voted in block ${existing.block}.`,
        });
      } else {
        seenVoters.set(tx.voterAddress, { block: i, tx: j });
      }
    }
  }

  return { valid: issues.length === 0, issues, checks };
}

// ─── Tallies, receipts and the tamper drill ─────────────────────────────────

export function hasVoted(blocks = [], pending = [], voterAddress) {
  for (const block of blocks) {
    for (const tx of block.transactions || []) if (tx.voterAddress === voterAddress) return true;
  }
  for (const tx of pending) if (tx.voterAddress === voterAddress) return true;
  return false;
}

export function findVoterTransaction(blocks = [], pending = [], voterAddress) {
  for (let i = 0; i < blocks.length; i += 1) {
    for (let j = 0; j < (blocks[i].transactions || []).length; j += 1) {
      const tx = blocks[i].transactions[j];
      if (tx.voterAddress === voterAddress) return { tx, block: blocks[i], pending: false };
    }
  }
  for (const tx of pending) if (tx.voterAddress === voterAddress) return { tx, block: null, pending: true };
  return null;
}

export function tallyVotes(blocks = [], pending = [], candidates = []) {
  const counts = Object.fromEntries(candidates.map((candidate) => [candidate.id, 0]));
  const pendingCounts = Object.fromEntries(candidates.map((candidate) => [candidate.id, 0]));
  let confirmed = 0;
  for (let i = 1; i < blocks.length; i += 1) {
    for (const tx of blocks[i].transactions || []) {
      if (counts[tx.candidateId] !== undefined) counts[tx.candidateId] += 1;
      confirmed += 1;
    }
  }
  for (const tx of pending || []) {
    if (pendingCounts[tx.candidateId] !== undefined) pendingCounts[tx.candidateId] += 1;
  }
  return { counts, pendingCounts, confirmed, pending: (pending || []).length, total: confirmed + (pending || []).length };
}

export function leaderFromCounts(counts, candidates = []) {
  const ranked = [...candidates]
    .map((candidate) => ({ id: candidate.id, name: candidate.name, count: counts[candidate.id] || 0 }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  if (!ranked.length) return null;
  const top = ranked[0];
  const tied = ranked.filter((item) => item.count === top.count && top.count > 0);
  return { ...top, tied: tied.length > 1, tiedIds: tied.map((item) => item.id) };
}

export function chainStats(blocks = [], pending = []) {
  const transactions = blocks.reduce((sum, block) => sum + (block.transactions?.length || 0), 0);
  const last = blocks[blocks.length - 1] || null;
  return {
    blocks: blocks.length,
    transactions,
    pending: pending.length,
    difficulty: last?.difficulty ?? DEFAULT_DIFFICULTY,
    lastHash: last?.hash || EMPTY_MERKLE,
    lastTimestamp: last?.timestamp || null,
    minedVotes: Math.max(0, transactions),
  };
}

/**
 * Non-destructive tamper drill: clone the chain, edit one ballot's candidate
 * without re-signing or re-mining, and return what verification catches.
 * The real ledger is never modified.
 */
export async function runTamperDrill(blocks, { electionId = null, candidateIds = null, replacementCandidateId = "TAMPERED" } = {}) {
  const copy = clone(blocks || []);
  let target = null;
  for (let i = 1; i < copy.length; i += 1) {
    if (copy[i].transactions?.length) {
      target = { blockIndex: i, txIndex: 0 };
      break;
    }
  }
  if (!target) return null;
  const tx = copy[target.blockIndex].transactions[target.txIndex];
  const originalCandidateId = tx.candidateId;
  tx.candidateId = replacementCandidateId;
  const report = await verifyChain(copy, { electionId, candidateIds: candidateIds ? [...candidateIds, replacementCandidateId] : null });
  return {
    blockIndex: target.blockIndex,
    txIndex: target.txIndex,
    txId: tx.id,
    originalCandidateId,
    tamperedCandidateId: replacementCandidateId,
    detected: !report.valid,
    report,
  };
}

export function exportPublicLedger(state) {
  return {
    format: "ballotchain-public-ledger",
    version: 1,
    exportedAt: new Date().toISOString(),
    note: "Public election ledger. Contains signed ballots and public keys only — no names, emails, voter IDs or private keys.",
    election: {
      id: state.election.id,
      title: state.election.title,
      position: state.election.position,
      status: state.election.status,
      difficulty: state.election.difficulty,
      declaredAt: state.election.declaredAt ?? null,
      winnerId: state.election.winnerId ?? null,
    },
    candidates: state.candidates.map(({ id, name, party, tagline, color }) => ({ id, name, party, tagline, color })),
    blocks: state.blocks,
  };
}

export { clone };
