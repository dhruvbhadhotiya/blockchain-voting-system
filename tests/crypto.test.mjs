import test from "node:test";
import assert from "node:assert/strict";

import {
  sha256Hex,
  canonicalJson,
  bytesToHex,
  hexToBytes,
  bytesToBase64,
  base64ToBytes,
  shortHash,
  hashPassword,
  verifyPassword,
  generateVoterKeys,
  addressFromPublicKey,
  encryptPrivateKey,
  decryptPrivateKey,
  signPayload,
  verifyPayload,
  publicKeyId,
  PASSWORD_ITERATIONS,
} from "../assets/crypto.js";

test("SHA-256 matches standard vectors", () => {
  assert.equal(sha256Hex(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  assert.equal(sha256Hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  assert.equal(
    sha256Hex("The quick brown fox jumps over the lazy dog"),
    "d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592",
  );
  assert.equal(
    sha256Hex("a".repeat(1000)),
    "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3",
  );
  assert.equal(sha256Hex("héllo 🧠"), sha256Hex("héllo 🧠"));
});

test("byte, hex and base64 helpers round-trip", () => {
  const bytes = new Uint8Array([0, 1, 15, 16, 127, 128, 200, 255]);
  assert.equal(bytesToHex(bytes), "00010f107f80c8ff");
  assert.deepEqual(hexToBytes("00010f107f80c8ff"), bytes);
  assert.deepEqual(base64ToBytes(bytesToBase64(bytes)), bytes);
  assert.equal(shortHash("abcdefghijklmnopqrstuvwxyz"), "abcdefgh…uvwxyz");
  assert.equal(shortHash("short"), "short");
  assert.throws(() => hexToBytes("abc"));
});

test("canonical JSON sorts keys at every depth and preserves arrays", () => {
  assert.equal(canonicalJson({ b: 1, a: 2 }), '{"a":2,"b":1}');
  assert.equal(canonicalJson({ z: { y: 1, x: [3, { b: 2, a: 1 }] }, a: null }), '{"a":null,"z":{"x":[3,{"a":1,"b":2}],"y":1}}');
  assert.equal(canonicalJson([{ b: 1, a: 2 }]), '[{"a":2,"b":1}]');
  assert.equal(canonicalJson({ a: 1, b: undefined }), '{"a":1}');
  assert.equal(canonicalJson("text"), '"text"');
});

test("PBKDF2 password hashing is salted and verifies", async () => {
  const record = await hashPassword("Correct-Horse#2026", { iterations: 1000 });
  assert.equal(record.algo, "PBKDF2-SHA-256");
  assert.equal(record.iterations, 1000);
  assert.equal(record.hash.length, 64);
  assert.notEqual(record.salt, undefined);
  assert.equal(await verifyPassword("Correct-Horse#2026", record), true);
  assert.equal(await verifyPassword("wrong-password", record), false);
  const again = await hashPassword("Correct-Horse#2026", { iterations: 1000 });
  assert.notEqual(again.salt, record.salt, "a fresh salt is generated");
  assert.notEqual(again.hash, record.hash);
  assert.equal(PASSWORD_ITERATIONS >= 200000, true);
});

test("ECDSA P-256 keys produce a stable address and verify signatures", async () => {
  const { publicJwk, privateJwk } = await generateVoterKeys();
  assert.equal(publicJwk.kty, "EC");
  assert.equal(publicJwk.crv, "P-256");
  assert.equal(publicJwk.d, undefined, "public JWK has no private component");
  assert.equal(privateJwk.d.length > 20, true);
  const address = addressFromPublicKey(publicJwk);
  assert.match(address, /^0x[0-9a-f]{40}$/);
  assert.equal(address, addressFromPublicKey({ ...publicJwk }));
  assert.equal(addressFromPublicKey(publicJwk), address);
  assert.equal(publicKeyId(publicJwk).length, 64);
  const other = await generateVoterKeys();
  assert.notEqual(addressFromPublicKey(other.publicJwk), address);

  const payload = { electionId: "e1", candidateId: "c1", voterAddress: address, nonce: 4 };
  const signature = await signPayload(payload, privateJwk);
  assert.equal(await verifyPayload(payload, signature, publicJwk), true);
  assert.equal(await verifyPayload({ ...payload, candidateId: "c2" }, signature, publicJwk), false, "payload tampering fails");
  assert.equal(await verifyPayload(payload, signature, other.publicJwk), false, "wrong key fails");
  assert.equal(await verifyPayload(payload, "not-a-signature", publicJwk), false, "malformed signature fails");
});

test("the voter private key is encrypted with AES-GCM and survives a round-trip", async () => {
  const { publicJwk, privateJwk } = await generateVoterKeys();
  const encrypted = await encryptPrivateKey(privateJwk, "Vote#2026", { iterations: 1000 });
  assert.equal(encrypted.algo, "AES-GCM-256");
  assert.equal(encrypted.iterations, 1000);
  assert.equal(JSON.stringify(encrypted).includes(privateJwk.d), false, "private scalar is not stored in plaintext");
  const decrypted = await decryptPrivateKey(encrypted, "Vote#2026");
  assert.equal(decrypted.d, privateJwk.d);
  const payload = { test: true };
  const signature = await signPayload(payload, decrypted);
  assert.equal(await verifyPayload(payload, signature, publicJwk), true);
  assert.equal(await decryptPrivateKey(encrypted, "wrong-password"), null);
  const tampered = { ...encrypted, ciphertext: encrypted.ciphertext.slice(0, -4) + "AAAA" };
  assert.equal(await decryptPrivateKey(tampered, "Vote#2026"), null);
});

test("wrong password and modified ciphertext fail closed", async () => {
  const { privateJwk } = await generateVoterKeys();
  const encrypted = await encryptPrivateKey(privateJwk, "Passw0rd!", { iterations: 500 });
  assert.equal(await decryptPrivateKey(encrypted, "Passw0rd"), null);
  assert.equal(await decryptPrivateKey({ ...encrypted, iv: "AAAA" }, "Passw0rd!"), null);
});
