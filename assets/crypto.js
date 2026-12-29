/**
 * BallotChain cryptography.
 *
 * Browser + Node (Web Crypto). No external libraries.
 *  - SHA-256 (sync, used for the hash chain / Merkle / addresses)
 *  - ECDSA P-256 (sign + verify ballots)
 *  - PBKDF2-HMAC-SHA-256 (password / key derivation)
 *  - AES-GCM-256 (encrypt voter private keys at rest)
 *  - Canonical JSON (stable ordering for deterministic payloads and hashes)
 */

export const PASSWORD_ITERATIONS = 210_000;
export const KEY_DERIVATION_ITERATIONS = 210_000;
export const ECDSA_CURVE = "P-256";
export const KEY_AAD = "ballotchain:voter-key:v1";

// ─── Hex / bytes / base64 ───────────────────────────────────────────────────

export function bytesToHex(bytes) {
  let out = "";
  for (const byte of bytes) out += byte.toString(16).padStart(2, "0");
  return out;
}

export function hexToBytes(hex) {
  const clean = String(hex || "");
  if (clean.length % 2 !== 0) throw new Error("Hex string has an odd length.");
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i += 1) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
}

export function bytesToBase64(bytes) {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export function base64ToBytes(value) {
  const binary = atob(String(value || ""));
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) out[i] = binary.charCodeAt(i);
  return out;
}

export function randomBytes(length = 16) {
  const bytes = new Uint8Array(length);
  webCrypto().getRandomValues(bytes);
  return bytes;
}

export function randomHex(length = 16) {
  return bytesToHex(randomBytes(length));
}

function webCrypto() {
  const api = globalThis.crypto;
  if (!api?.subtle || !api?.getRandomValues) {
    throw new Error("Web Crypto is unavailable. Open BallotChain over HTTPS or localhost in a current browser.");
  }
  return api;
}

// ─── SHA-256 (synchronous) ──────────────────────────────────────────────────

const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

const rotr = (value, bits) => (value >>> bits) | (value << (32 - bits));

/** Standard SHA-256 over UTF-8 bytes. Returns lowercase hex. */
export function sha256Hex(message) {
  const bytes = typeof message === "string" ? new TextEncoder().encode(message) : Uint8Array.from(message);
  const bitLength = bytes.length * 8;
  const paddedLength = Math.ceil((bytes.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLength);
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(paddedLength - 8, Math.floor(bitLength / 0x100000000), false);
  view.setUint32(paddedLength - 4, bitLength >>> 0, false);

  const H = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const W = new Uint32Array(64);

  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i += 1) W[i] = view.getUint32(offset + i * 4, false);
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(W[i - 15], 7) ^ rotr(W[i - 15], 18) ^ (W[i - 15] >>> 3);
      const s1 = rotr(W[i - 2], 17) ^ rotr(W[i - 2], 19) ^ (W[i - 2] >>> 10);
      W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i += 1) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0;
    H[1] = (H[1] + b) >>> 0;
    H[2] = (H[2] + c) >>> 0;
    H[3] = (H[3] + d) >>> 0;
    H[4] = (H[4] + e) >>> 0;
    H[5] = (H[5] + f) >>> 0;
    H[6] = (H[6] + g) >>> 0;
    H[7] = (H[7] + h) >>> 0;
  }
  return Array.from(H, (value) => value.toString(16).padStart(8, "0")).join("");
}

// ─── Canonical JSON ─────────────────────────────────────────────────────────

/** Deterministic JSON: object keys sorted at every depth. */
export function canonicalJson(value) {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map((item) => canonicalJson(item)).join(",")}]`;
  const keys = Object.keys(value).sort();
  return `{${keys
    .filter((key) => value[key] !== undefined)
    .map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`)
    .join(",")}}`;
}

export function shortHash(value, head = 8, tail = 6) {
  const text = String(value || "");
  if (text.length <= head + tail + 1) return text;
  return `${text.slice(0, head)}…${text.slice(-tail)}`;
}

// ─── Password hashing (PBKDF2) ──────────────────────────────────────────────

async function deriveAesKey(password, saltBytes, iterations, usages) {
  const api = webCrypto();
  const baseKey = await api.subtle.importKey("raw", new TextEncoder().encode(String(password)), "PBKDF2", false, ["deriveKey"]);
  return api.subtle.deriveKey(
    { name: "PBKDF2", salt: saltBytes, iterations, hash: "SHA-256" },
    baseKey,
    { name: "AES-GCM", length: 256 },
    false,
    usages,
  );
}

/** PBKDF2-SHA-256 password record for non-voter roles (officer/admin). */
export async function hashPassword(password, { salt = randomHex(16), iterations = PASSWORD_ITERATIONS } = {}) {
  const api = webCrypto();
  const baseKey = await api.subtle.importKey("raw", new TextEncoder().encode(String(password)), "PBKDF2", false, ["deriveBits"]);
  const bits = await api.subtle.deriveBits(
    { name: "PBKDF2", salt: hexToBytes(salt), iterations, hash: "SHA-256" },
    baseKey,
    256,
  );
  return { algo: "PBKDF2-SHA-256", salt, iterations, hash: bytesToHex(new Uint8Array(bits)) };
}

export async function verifyPassword(password, record) {
  if (!record?.salt || !record?.hash) return false;
  const candidate = await hashPassword(password, { salt: record.salt, iterations: record.iterations || PASSWORD_ITERATIONS });
  const a = candidate.hash;
  const b = String(record.hash);
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

// ─── Voter keypairs + encrypted private key ─────────────────────────────────

function cleanPublicJwk(jwk) {
  return { kty: jwk.kty, crv: jwk.crv, x: jwk.x, y: jwk.y };
}

/** Generate an ECDSA P-256 voter identity. Returns JWKs (private JWK is encrypted before storage by callers). */
export async function generateVoterKeys() {
  const api = webCrypto();
  const pair = await api.subtle.generateKey({ name: "ECDSA", namedCurve: ECDSA_CURVE }, true, ["sign", "verify"]);
  const publicJwk = cleanPublicJwk(await api.subtle.exportKey("jwk", pair.publicKey));
  const privateJwk = await api.subtle.exportKey("jwk", pair.privateKey);
  return { publicJwk, privateJwk: { kty: privateJwk.kty, crv: privateJwk.crv, x: privateJwk.x, y: privateJwk.y, d: privateJwk.d } };
}

export function publicKeyId(publicJwk) {
  return sha256Hex(canonicalJson(cleanPublicJwk(publicJwk)));
}

/** A stable, pseudonymous on-chain address derived from the public key. */
export function addressFromPublicKey(publicJwk) {
  return `0x${sha256Hex(`ballotchain:voter:v1:${canonicalJson(cleanPublicJwk(publicJwk))}`).slice(0, 40)}`;
}

/** Encrypt a private JWK with AES-GCM using a key derived from the voter's password. */
export async function encryptPrivateKey(privateJwk, password, { iterations = KEY_DERIVATION_ITERATIONS } = {}) {
  const api = webCrypto();
  const salt = randomBytes(16);
  const iv = randomBytes(12);
  const key = await deriveAesKey(password, salt, iterations, ["encrypt"]);
  const plaintext = new TextEncoder().encode(canonicalJson(privateJwk));
  const ciphertext = await api.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: new TextEncoder().encode(KEY_AAD) },
    key,
    plaintext,
  );
  return {
    algo: "AES-GCM-256",
    kdf: "PBKDF2-SHA-256",
    iterations,
    salt: bytesToBase64(salt),
    iv: bytesToBase64(iv),
    ciphertext: bytesToBase64(new Uint8Array(ciphertext)),
  };
}

/** Decrypt an encrypted private JWK. Returns null for a wrong password / tampered record. */
export async function decryptPrivateKey(record, password) {
  try {
    const api = webCrypto();
    const salt = base64ToBytes(record.salt);
    const iv = base64ToBytes(record.iv);
    const key = await deriveAesKey(password, salt, record.iterations || KEY_DERIVATION_ITERATIONS, ["decrypt"]);
    const plaintext = await api.subtle.decrypt(
      { name: "AES-GCM", iv, additionalData: new TextEncoder().encode(KEY_AAD) },
      key,
      base64ToBytes(record.ciphertext),
    );
    return JSON.parse(new TextDecoder().decode(plaintext));
  } catch {
    return null;
  }
}

// ─── ECDSA sign / verify ────────────────────────────────────────────────────

export async function importPrivateKey(privateJwk) {
  return webCrypto().subtle.importKey(
    "jwk",
    { kty: privateJwk.kty, crv: privateJwk.crv, x: privateJwk.x, y: privateJwk.y, d: privateJwk.d },
    { name: "ECDSA", namedCurve: ECDSA_CURVE },
    false,
    ["sign"],
  );
}

export async function importPublicKey(publicJwk) {
  return webCrypto().subtle.importKey(
    "jwk",
    cleanPublicJwk(publicJwk),
    { name: "ECDSA", namedCurve: ECDSA_CURVE },
    false,
    ["verify"],
  );
}

/** Sign a canonical payload object; returns a base64 signature. */
export async function signPayload(payload, privateJwk) {
  const api = webCrypto();
  const key = await importPrivateKey(privateJwk);
  const signature = await api.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, new TextEncoder().encode(canonicalJson(payload)));
  return bytesToBase64(new Uint8Array(signature));
}

/** Verify a canonical payload signature. Never throws for a bad signature. */
export async function verifyPayload(payload, signatureB64, publicJwk) {
  try {
    const api = webCrypto();
    const key = await importPublicKey(publicJwk);
    return await api.subtle.verify(
      { name: "ECDSA", hash: "SHA-256" },
      key,
      base64ToBytes(signatureB64),
      new TextEncoder().encode(canonicalJson(payload)),
    );
  } catch {
    return false;
  }
}

export { cleanPublicJwk };
