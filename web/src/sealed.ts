// The phone's side of api/checkam/sealed.py: what is sent is locked with a key only CheckAm's server holds, under the lock HTTPS
// already puts, so the companies that carry the traffic cannot read it. Where it cannot be done, the request goes over HTTPS as before.
type Key = { id: Uint8Array<ArrayBuffer>; key: CryptoKey; at: number };

const HEADER = "X-CheckAm-Sealed";
const HOUR = 3_600_000;
let held: Promise<Key | null> | null = null;

const bytes = (b64: string) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
const enc = (s: string) => new TextEncoder().encode(s);

function join(...parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}

async function ask(): Promise<Key | null> {
  if (!globalThis.crypto?.subtle || typeof ReadableStream === "undefined") return null;
  try {
    const r = await fetch("/sealed/key", { cache: "no-store" });
    if (!r.ok) return null;
    const j = await r.json();
    return { id: bytes(j.id), at: Date.now(), key: await crypto.subtle.importKey("raw", bytes(j.key), { name: "ECDH", namedCurve: "P-256" }, false, []) };
  } catch {
    return null;
  }
}

async function serverKey(): Promise<Key | null> {
  const k = await (held ??= ask());
  if (k && Date.now() - k.at < HOUR) return k;
  held = ask();
  return held;
}

async function derive(shared: CryptoKey, salt: Uint8Array<ArrayBuffer>, use: string, how: KeyUsage) {
  return crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt, info: enc(`checkam sealed v1 ${use}`) }, shared, { name: "AES-GCM", length: 256 }, false, [how]);
}

function open(r: Response, key: CryptoKey): Response {
  const reader = r.body!.getReader();
  let buf = new Uint8Array(0);
  let n = 0;
  const body = new ReadableStream<Uint8Array>({
    async pull(out) {
      for (;;) {
        if (buf.length >= 4) {
          const size = new DataView(buf.buffer, buf.byteOffset).getUint32(0);
          if (buf.length >= 4 + size) {
            const frame = buf.slice(4, 4 + size);
            buf = buf.slice(4 + size);
            const iv = new Uint8Array(12);
            new DataView(iv.buffer).setUint32(8, n++);
            const read = (mark: string) => crypto.subtle.decrypt({ name: "AES-GCM", iv, additionalData: enc(mark) }, key, frame);
            const more = await read("more").catch(() => null);
            const plain = new Uint8Array(more ?? (await read("last")));  // neither: changed on the way, and the reader gets an error
            if (plain.length) out.enqueue(plain);
            if (!more) { out.close(); return; }
            if (plain.length) return;
            continue;
          }
        }
        const { value, done } = await reader.read();
        if (done) { out.error(new Error("The answer was cut on the way. Try again.")); return; }
        buf = join(buf, value);
      }
    },
    cancel: () => reader.cancel(),
  });
  return new Response(body, { status: r.status, statusText: r.statusText, headers: { "Content-Type": r.headers.get("X-CheckAm-Type") ?? "application/json" } });
}

// fetch, sealed. Same arguments for the calls we make (a path and a body), same answer.
export async function sealedFetch(path: string, init: RequestInit): Promise<Response> {
  for (let again = 0; again < 2; again++) {
    const server = init.body ? await serverKey() : null;
    if (!server) break;
    let sent: RequestInit;
    let answer: CryptoKey;
    try {
      const mine = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, false, ["deriveBits"]);
      const point = new Uint8Array(await crypto.subtle.exportKey("raw", mine.publicKey));
      const shared = await crypto.subtle.importKey("raw", await crypto.subtle.deriveBits({ name: "ECDH", public: server.key }, mine.privateKey, 256), "HKDF", false, ["deriveKey"]);
      const plain = new Request(new URL(path, location.href), init);  // the browser writes a form with files the way it would send it
      const about: Record<string, string> = {};
      for (const h of ["content-type", "authorization"]) { const v = plain.headers.get(h); if (v) about[h] = v; }
      const head = enc(JSON.stringify(about));
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const where = `${init.method ?? "GET"} ${decodeURIComponent(new URL(plain.url).pathname)}`;
      const locked = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: enc(where) }, await derive(shared, point, "request", "encrypt"),
        join(new Uint8Array([head.length >> 8, head.length & 255]), head, new Uint8Array(await plain.arrayBuffer())));
      answer = await derive(shared, point, "answer", "decrypt");
      sent = { method: init.method, signal: init.signal, headers: { [HEADER]: "1", "Content-Type": "application/octet-stream" }, body: join(server.id, point, iv, new Uint8Array(locked)) };
    } catch {
      break;  // this browser cannot do it
    }
    const r = await fetch(path, sent);
    if (r.headers.get(HEADER) === "1" && r.body) return open(r, answer);
    if (r.status !== 409) return r;  // refused before it was opened: too many requests, too large
    held = null;  // the server restarted or changed its key: nothing was read, ask for the new one
  }
  return fetch(path, init);
}

// Asked early, so the first check does not wait for it.
export const prepareSeal = () => void serverKey();
