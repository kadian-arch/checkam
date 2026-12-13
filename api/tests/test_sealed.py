"""The second lock on what a phone sends: opened only by this process, answered under the same lock, refused when touched."""
import base64
import json
import os
import struct

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from checkam import agents, app as web, sealed, security

client = TestClient(web.app)


def lock(path, body, kind="application/json", method="POST", **about):
    k = client.get("/sealed/key").json()
    mine = ec.generate_private_key(ec.SECP256R1())
    point = sealed._raw(mine.public_key())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.b64decode(k["key"])))
    head, iv = json.dumps({"content-type": kind, **about}).encode(), os.urandom(12)
    box = sealed._derive(shared, point, b"request").encrypt(iv, struct.pack(">H", len(head)) + head + body, f"{method} {path}".encode())
    return base64.b64decode(k["id"]) + point + iv + box, sealed._derive(shared, point, b"answer")


def send(path, body):
    return client.post(path, content=body, headers={"X-CheckAm-Sealed": "1", "Content-Type": "application/octet-stream"})


def read(cipher, raw):
    out, n, last = [], 0, False
    while raw:
        size = struct.unpack(">I", raw[:4])[0]
        frame, raw, last = raw[4:4 + size], raw[4 + size:], len(raw) == 4 + size
        out.append(cipher.decrypt(struct.pack(">IQ", 0, n), frame, b"last" if last else b"more"))
        n += 1
    assert last
    return out


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    security._hits.clear()
    monkeypatch.setattr(agents, "run_check", lambda text, on_step=None, **k: {"verdict": "scam", "said": text})


def test_a_sealed_check_is_read_and_answered_sealed():
    body, cipher = lock("/check", json.dumps({"text": "Envoyez 5000 à ce numéro"}).encode())
    assert b"Envoyez" not in body
    r = send("/check", body)
    assert r.status_code == 200 and r.headers["x-checkam-sealed"] == "1" and "arnaque" not in r.text and b"scam" not in r.content
    assert json.loads(b"".join(read(cipher, r.content)))["said"] == "Envoyez 5000 à ce numéro"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_the_live_answer_comes_in_steps_under_the_lock():
    body, cipher = lock("/check/stream", json.dumps({"text": "Bonjour"}).encode())
    r = send("/check/stream", body)
    parts = read(cipher, r.content)
    assert len(parts) >= 2 and b"event: card" in b"".join(parts) and r.headers["x-checkam-type"].startswith("text/event-stream")


def test_a_picture_form_travels_the_same_way():
    form = b'--x\r\nContent-Disposition: form-data; name="text"\r\n\r\nsalut\r\n--x\r\nContent-Disposition: form-data; name="image"; filename="a.txt"\r\nContent-Type: text/plain\r\n\r\nno\r\n--x--\r\n'
    body, cipher = lock("/check/image", form, "multipart/form-data; boundary=x")
    r = send("/check/image", body)
    assert r.headers["x-checkam-sealed"] == "1" and r.status_code in (200, 400, 415, 422)
    assert b"salut" not in r.content and read(cipher, r.content)


@pytest.mark.parametrize("spoil", [lambda b: b[:-1] + bytes([b[-1] ^ 1]), lambda b: b"00000000" + b[8:], lambda b: b[:40], lambda b: b""])
def test_a_touched_or_unknown_request_is_refused_before_the_app(spoil):
    body, _ = lock("/check", b'{"text": "x"}')
    r = send("/check", spoil(body))
    assert r.status_code == 409 and "x-checkam-sealed" not in r.headers


def test_a_request_sealed_for_one_page_does_not_open_on_another():
    body, _ = lock("/feedback", b'{"text": "x"}')
    assert send("/check", body).status_code == 409


def test_the_session_travels_inside_and_errors_come_back_sealed():
    body, cipher = lock("/analyst/lookup", b'{"number": "677000000"}', authorization="Bearer wrong")
    r = send("/analyst/lookup", body)
    assert r.status_code == 401 and read(cipher, r.content)


def test_the_key_changes_daily_and_yesterdays_still_opens(monkeypatch):
    body, cipher = lock("/check", b'{"text": "hier"}')
    first = client.get("/sealed/key").json()["id"]
    with sealed._lock:
        at, kid, key = sealed._keys[0]
        sealed._keys[0] = (at - sealed.DAY - 1, kid, key)
    assert client.get("/sealed/key").json()["id"] != first
    assert send("/check", body).status_code == 200 and len(sealed._keys) == 2


def test_limits_apply_to_sealed_requests_too():
    codes = []
    for _ in range(10):
        body, _c = lock("/check", b'{"text": "x"}')
        codes.append(send("/check", body).status_code)
    assert codes[:8] == [200] * 8 and codes[8:] == [429, 429]


def test_an_ordinary_request_is_untouched():
    r = client.post("/check", json={"text": "salut"})
    assert r.json()["said"] == "salut" and "x-checkam-sealed" not in r.headers
