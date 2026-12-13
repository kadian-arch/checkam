"""A second lock on what a person sends, under the one HTTPS already puts. HTTPS ends at the company that carries the traffic (the host's
proxy), which could read what passes. Here the phone seals the request with a key only this process holds, and the answer comes back sealed
the same way, so the carriers see which page was called and how big it was, never the words, the pictures or the password.

It is not end-to-end encryption between two people: CheckAm must read a message to check it. And the page that does the sealing comes over
the same HTTPS, so this protects against somebody reading the traffic, not against somebody able to replace the page.

  key       a P-256 key made in memory, never written anywhere, replaced every day (the last one is still accepted). Traffic recorded
            today cannot be opened later, even by us
  request   X-CheckAm-Sealed: 1, body = key id (8) | the phone's one-time public key (65) | nonce (12) | AES-256-GCM(headers, body)
  answer    X-CheckAm-Sealed: 1, body = frames of length (4) | AES-256-GCM, numbered, the last one marked, so a live answer still
            arrives step by step and a cut or reordered one is refused
A phone that cannot do this, or a key the server no longer holds, falls back to HTTPS alone."""
import json
import os
import struct
import threading
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

HEADER = b"x-checkam-sealed"
DAY = 86_400
CARRIED = ("content-type", "authorization")  # what the request says about itself that is worth hiding
_keys: list[tuple[float, bytes, ec.EllipticCurvePrivateKey]] = []
_lock = threading.Lock()


def _raw(public) -> bytes:
    return public.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _current() -> tuple[float, bytes, ec.EllipticCurvePrivateKey]:
    with _lock:
        if not _keys or time.time() - _keys[0][0] > DAY:
            _keys.insert(0, (time.time(), os.urandom(8), ec.generate_private_key(ec.SECP256R1())))
            del _keys[2:]
        return _keys[0]


def public() -> dict:
    """What the phone needs to seal: the id of the key and its public half."""
    import base64
    _, kid, key = _current()
    return {"id": base64.b64encode(kid).decode(), "key": base64.b64encode(_raw(key.public_key())).decode()}


def _derive(shared: bytes, salt: bytes, use: bytes) -> AESGCM:
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"checkam sealed v1 " + use).derive(shared))


def open_request(body: bytes, where: bytes) -> tuple[dict, bytes, AESGCM]:
    """(headers, body, the cipher for the answer). Raises ValueError when it cannot be opened."""
    kid, theirs, nonce, sealed = body[:8], body[8:73], body[73:85], body[85:]
    key = next((k for _, i, k in list(_keys) if i == kid), None)
    if key is None:
        raise ValueError("unknown key")
    try:
        shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
        plain = _derive(shared, theirs, b"request").decrypt(nonce, sealed, where)
        size = struct.unpack(">H", plain[:2])[0]
        headers = json.loads(plain[2:2 + size])
    except (InvalidTag, ValueError, struct.error) as e:
        raise ValueError("cannot be opened") from e
    return {k: str(v) for k, v in headers.items() if k in CARRIED}, plain[2 + size:], _derive(shared, theirs, b"answer")


class Sealed:
    """Opens a sealed request before the app sees it and seals the answer. Everything else passes untouched. It sits inside the limits on
    size and number of requests, which need no more than the address and the length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or dict(scope["headers"]).get(HEADER) != b"1":
            return await self.app(scope, receive, send)
        body, more = bytearray(), True
        from .security import MAX_BODY_SPEECH
        while more:
            m = await receive()
            if m["type"] == "http.disconnect":
                return
            body += m.get("body", b"")
            more = m.get("more_body", False)
            if len(body) > MAX_BODY_SPEECH:
                return await _refuse(send, 413, "Request too large.")
        try:
            headers, plain, cipher = open_request(bytes(body), f"{scope['method']} {scope['path']}".encode())
        except ValueError:
            return await _refuse(send, 409, "sealed: ask for the key again")
        hidden = {k.encode() for k in headers} | {HEADER, b"content-length"}
        inner = [(k, v) for k, v in scope["headers"] if k not in hidden and k != b"content-type"]
        inner += [(k.encode(), v.encode("latin-1", "replace")) for k, v in headers.items()] + [(b"content-length", str(len(plain)).encode())]
        given, n = False, 0

        async def read():
            nonlocal given
            if given:
                return await receive()  # only a disconnect can follow
            given = True
            return {"type": "http.request", "body": plain, "more_body": False}

        async def write(m):
            nonlocal n
            if m["type"] == "http.response.start":
                kind = next((v for k, v in m["headers"] if k.lower() == b"content-type"), b"application/json")
                out = [(k, v) for k, v in m["headers"] if k.lower() not in (b"content-length", b"content-type")]
                # no-transform: a proxy must not compress or rewrite it; the kind of answer is not a secret
                out += [(b"content-type", b"application/octet-stream"), (HEADER, b"1"), (b"x-checkam-type", kind)]
                return await send({**m, "headers": out})
            last = not m.get("more_body", False)
            data = m.get("body", b"")
            if data or last:
                frame = cipher.encrypt(struct.pack(">IQ", 0, n), data, b"last" if last else b"more")
                n += 1
                data = struct.pack(">I", len(frame)) + frame
            await send({"type": "http.response.body", "body": data, "more_body": not last})

        await self.app({**scope, "headers": inner}, read, write)


async def _refuse(send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
