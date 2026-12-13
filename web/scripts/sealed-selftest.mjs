// The phone's lock against a small pretend server that follows api/checkam/sealed.py. Run: npm run test:sealed
import assert from "node:assert/strict";
import { sealedFetch } from "../src/sealed.ts";

const s = crypto.subtle, enc = (x) => new TextEncoder().encode(x), dec = (x) => new TextDecoder().decode(x);
const b64 = (x) => Buffer.from(x).toString("base64");
globalThis.location = { href: "https://checkam.test/" };
let pair, id, calls, how;
const fresh = async () => { pair = await s.generateKey({ name: "ECDH", namedCurve: "P-256" }, false, ["deriveBits"]); id = crypto.getRandomValues(new Uint8Array(8)); };

globalThis.fetch = async (path, init = {}) => {
  if (path === "/sealed/key") return how === "old server" ? new Response("no", { status: 404 }) : Response.json({ id: b64(id), key: b64(await s.exportKey("raw", pair.publicKey)) });
  calls.push(init);
  if (init.headers?.["X-CheckAm-Sealed"] !== "1") return Response.json({ plain: true });
  const b = new Uint8Array(init.body);
  if (b64(b.slice(0, 8)) !== b64(id)) return Response.json({ detail: "sealed" }, { status: 409 });
  if (how === "busy") return Response.json({ detail: "Too many" }, { status: 429 });
  const point = b.slice(8, 73);
  const theirs = await s.importKey("raw", point, { name: "ECDH", namedCurve: "P-256" }, false, []);
  const shared = await s.importKey("raw", await s.deriveBits({ name: "ECDH", public: theirs }, pair.privateKey, 256), "HKDF", false, ["deriveKey"]);
  const key = (use) => s.deriveKey({ name: "HKDF", hash: "SHA-256", salt: point, info: enc(`checkam sealed v1 ${use}`) }, shared, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  const plain = new Uint8Array(await s.decrypt({ name: "AES-GCM", iv: b.slice(73, 85), additionalData: enc(`POST ${path}`) }, await key("request"), b.slice(85)));
  const n = plain[0] * 256 + plain[1];
  const about = JSON.parse(dec(plain.slice(2, 2 + n)));
  const parts = [enc(JSON.stringify(about) + "|"), plain.slice(2 + n), enc("|end")];
  const out = [];
  for (const [i, p] of parts.entries()) {
    const iv = new Uint8Array(12); iv[11] = i;
    const f = new Uint8Array(await s.encrypt({ name: "AES-GCM", iv, additionalData: enc(i === 2 ? "last" : "more") }, await key("answer"), p));
    const head = new Uint8Array(4); new DataView(head.buffer).setUint32(0, f.length);
    out.push(...head, ...f);
  }
  if (how === "cut") out.length -= 30;
  if (how === "changed") out[20] ^= 1;
  return new Response(new Uint8Array(out), { headers: { "X-CheckAm-Sealed": "1", "X-CheckAm-Type": "text/plain" } });
};
const go = (body = "bonjour é") => { calls = []; const headers = { Authorization: "Bearer t" }; if (typeof body === "string") headers["Content-Type"] = "application/json"; return sealedFetch("/check", { method: "POST", headers, body }); };

await fresh();
let r = await go();
assert.equal(await r.text(), '{"content-type":"application/json","authorization":"Bearer t"}|bonjour é|end');
assert.equal(calls[0].headers.Authorization, undefined);
assert.equal(dec(calls[0].body).includes("bonjour"), false);
const form = new FormData(); form.append("text", "salut");
assert.match(await (await go(form)).text(), /multipart\/form-data; boundary=.*salut/s);
await fresh();  // the server restarted: one refusal, then the new key
assert.match(await (await go()).text(), /bonjour/);
assert.equal(calls.length, 2);
for (how of ["cut", "changed"]) await assert.rejects((await go()).text(), how);
how = "busy";
assert.equal((await go()).status, 429);
how = "old server";
await fresh(); calls = [];
assert.deepEqual(await (await go()).json(), { plain: true });
console.log("sealed requests: ok");
