"""Voice notes: any recording becomes words, the words are shown, then they are treated like a message that was typed."""
import io
import math
import sys
import wave
from array import array

import httpx
import pytest
from fastapi.testclient import TestClient

from checkam import heard, security, telegram, whatsapp
from checkam.adapters import speech
from checkam.app import app

SCAM = "Hello, I am calling from MTN. You have won 500000 francs. Send 10000 to 677123456 to receive it."


def wav(seconds=1.0, loud=9000, rate=44100) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(array("h", (int(loud * math.sin(i / 9)) for i in range(int(seconds * rate)))).tobytes())
    return buf.getvalue()


def ogg(seconds=1.0) -> bytes:
    """The container chat apps use for a voice note."""
    import av
    buf = io.BytesIO()
    with av.open(buf, "w", format="ogg") as box:
        out = box.add_stream("libopus", rate=48000, layout="mono")
        frame = av.AudioFrame(format="s16", layout="mono", samples=int(48000 * seconds))
        frame.planes[0].update(array("h", (int(9000 * math.sin(i / 9)) for i in range(int(48000 * seconds)))).tobytes())
        frame.sample_rate = 48000
        for p in [*out.encode(frame), *out.encode(None)]:
            box.mux(p)
    return buf.getvalue()


@pytest.fixture
def hears(monkeypatch):
    """The speech service answers with the given words; everything before it is real."""
    said = {"text": SCAM, "calls": 0}

    def ask(pcm, timeout):
        said["calls"] += 1
        if isinstance(said["text"], Exception):
            raise said["text"]
        return said["text"]
    monkeypatch.setattr(speech, "_nvidia_keys", lambda: ["nvapi-test"])
    monkeypatch.setattr(speech, "_ask_nvidia", ask)
    monkeypatch.delenv("SPEECH_API_URL", raising=False)
    security._hits.clear()
    return said


@pytest.mark.parametrize("raw", [wav(), wav(rate=8000), ogg()], ids=["wav", "phone quality", "ogg opus"])
def test_any_recording_becomes_16_khz_mono(raw):
    pcm, seconds, cut = speech.decode(raw)
    assert 0.9 < seconds < 1.1 and not cut and len(pcm) == pytest.approx(32000, rel=.1) and not speech.is_silent(pcm)


def test_a_long_recording_is_cut_and_says_so(monkeypatch, hears):
    monkeypatch.setattr(speech, "MAX_SECONDS", 2)
    r = speech.transcribe(wav(4))
    assert r["cut"] and r["seconds"] == 2 and "first" in heard.words(r, "en", 120)


def test_silence_and_broken_files_never_reach_the_service(hears):
    assert speech.transcribe(wav(loud=0))["problem"] == "silent"
    assert speech.transcribe(b"this is not a sound")["problem"] == "unreadable"
    assert hears["calls"] == 0


def test_a_service_that_fails_is_busy_and_no_words_are_invented(hears):
    hears["text"] = RuntimeError("down")
    r = speech.transcribe(wav())
    assert r["problem"] == "busy" and r["text"] == ""


def test_subtitle_credits_the_model_invents_are_removed():
    assert speech.clean("Sous-titres réalisés par la communauté d'Amara.org") == ""
    assert speech.clean("Thank you for watching!") == ""
    assert speech.clean("Envoie 5000 vite. Merci d'avoir regardé cette vidéo !") == "Envoie 5000 vite."
    assert speech.clean("Thank you very much, send it by Monday") == "Thank you very much, send it by Monday"


def test_the_language_is_never_forced():
    """Told the wrong language, the model translates instead of writing what was said."""
    import inspect
    assert speech.LANGUAGE_CODES[0] == "multi" and not any(c.startswith("fr") for c in speech.LANGUAGE_CODES)
    assert "language" not in inspect.signature(speech.transcribe).parameters


class _Rpc(Exception):
    def __init__(self, code):
        self._code = code

    def code(self):
        return self._code


def _fake_service(monkeypatch, answers):
    """answers(function, language_code) -> words, or a grpc status code to raise."""
    import grpc
    monkeypatch.setattr(grpc, "RpcError", _Rpc)
    asked = []

    def call(body, timeout, metadata):
        function = dict(metadata)["function-id"]
        asked.append((function, body.config.language_code))
        got = answers(function, body.config.language_code)
        if isinstance(got, grpc.StatusCode):
            raise _Rpc(got)
        return type("R", (), {"results": [type("X", (), {"alternatives": [type("A", (), {"transcript": got})()]})()]})()
    request, _ = speech._messages()
    monkeypatch.setattr(speech, "_recognize", lambda: (request, call))
    monkeypatch.setattr(speech, "_nvidia_keys", lambda: ["nvapi-test"])
    monkeypatch.setattr(speech, "NVIDIA_FUNCTIONS", ["f/new", "f/other", "f/retired"])
    monkeypatch.setattr(speech, "_gone", {})
    return asked


def test_a_retired_speech_model_hands_over_to_the_next(monkeypatch):
    import grpc
    asked = _fake_service(monkeypatch, lambda f, c: grpc.StatusCode.NOT_FOUND if f == "f/new" else "send the money")
    assert speech._ask_nvidia(b"\0" * 3200, 30) == "send the money"
    assert [f for f, _ in asked] == ["f/new", "f/other"] and "f/new" in speech._gone


def test_a_model_that_wants_a_language_code_is_asked_without_a_guess_first(monkeypatch):
    import grpc
    asked = _fake_service(monkeypatch, lambda f, c: grpc.StatusCode.INVALID_ARGUMENT if c == "multi" else "hello")
    assert speech._ask_nvidia(b"\0" * 3200, 30) == "hello"
    assert asked == [("f/new", "multi"), ("f/new", "")]


def test_when_every_speech_model_is_gone_the_note_is_busy_not_invented(monkeypatch):
    import grpc
    _fake_service(monkeypatch, lambda f, c: grpc.StatusCode.NOT_FOUND)
    with pytest.raises(RuntimeError, match="NOT_FOUND"):
        speech._ask_nvidia(b"\0" * 3200, 30)


def test_a_model_with_no_worker_hands_over_and_cannot_spend_the_whole_wait(monkeypatch):
    # 23 Dec 2026: both Parakeet models answered DEADLINE_EXCEEDED ("failed to establish link to worker") and the first one ate
    # the whole wait, so the person was told the service could not be reached while other models were never asked
    import grpc
    waits = []
    asked = _fake_service(monkeypatch, lambda f, c: grpc.StatusCode.DEADLINE_EXCEEDED if f == "f/new" else "pay the fee")
    request, call = speech._recognize()
    monkeypatch.setattr(speech, "_recognize", lambda: (request, lambda body, timeout, metadata: waits.append(timeout) or call(body, timeout, metadata)))
    assert speech._ask_nvidia(b"\0" * 3200, 45) == "pay the fee"
    assert [f for f, _ in asked] == ["f/new", "f/other"]
    assert max(waits) <= speech.PER_CALL
    asked.clear()
    assert speech._ask_nvidia(b"\0" * 3200, 45) == "pay the fee"
    assert asked[0][0] == "f/other"            # resting: not asked again at once
    speech._gone["f/new"] -= speech.RESTING_FOR
    asked.clear()
    speech._ask_nvidia(b"\0" * 3200, 45)
    assert asked[0][0] == "f/new"              # after the rest it is asked first again


def test_several_speech_keys_are_tried_one_by_one(monkeypatch):
    # 24 Dec 2026: two keys from two accounts were put in SPEECH_API_KEY with a comma and sent as one, so every note got 401
    sent = []

    def post(url, data, files, headers, timeout):
        key = headers["Authorization"].removeprefix("Bearer ")
        sent.append(key)
        code = 401 if key == "first-key" else 200
        return httpx.Response(code, json={"text": "you won a prize"}, request=httpx.Request("POST", url))
    monkeypatch.setenv("SPEECH_API_URL", "https://speech.example/v1")
    monkeypatch.setenv("SPEECH_API_KEY", " first-key , second-key ")
    monkeypatch.setattr(speech.httpx, "post", post)
    assert speech._ask_own(b"\0" * 3200, 30) == "you won a prize"
    assert sent == ["first-key", "second-key"]


def test_when_every_speech_key_is_refused_the_refusal_is_raised(monkeypatch):
    def post(url, data, files, headers, timeout):
        return httpx.Response(429, json={}, request=httpx.Request("POST", url))
    monkeypatch.setenv("SPEECH_API_URL", "https://speech.example/v1")
    monkeypatch.setenv("SPEECH_API_KEY", "a,b")
    monkeypatch.setattr(speech.httpx, "post", post)
    with pytest.raises(httpx.HTTPStatusError):
        speech._ask_own(b"\0" * 3200, 30)


def test_the_request_carries_the_field_numbers_of_the_service():
    pytest.importorskip("google.protobuf")
    request, response = speech._messages()
    raw = request(config={"encoding": 1, "sample_rate_hertz": 16000, "language_code": "multi"}, audio=b"ab").SerializeToString()
    assert raw == b"\x0a\x0c\x08\x01\x10\x80\x7d\x1a\x05multi\x12\x02ab"
    assert response.FromString(b"\x0a\x06\x0a\x04\x0a\x02hi").results[0].alternatives[0].transcript == "hi"


def test_the_site_route_gives_words_to_correct_and_judges_nothing(hears):
    r = TestClient(app).post("/speech", files={"audio": ("note.ogg", ogg(), "audio/ogg")})
    assert r.status_code == 200 and r.json() == {"text": SCAM, "cut": False, "problem": ""}
    assert r.headers["cache-control"] == "no-store"


def test_the_site_route_has_its_own_limit(hears):
    c = TestClient(app)
    codes = [c.post("/speech", files={"audio": ("n", b"x", "audio/ogg")}).status_code for _ in range(8)]
    assert codes[:6] == [200] * 6 and codes[-1] == 429


# ------------------------------------------------------------------------------------------------ the two chat apps
now = lambda target, args, daemon: type("T", (), {"start": lambda self: target(*args)})()  # noqa: E731


@pytest.fixture
def tg(monkeypatch, hears):
    log = {"sent": [], "checked": [], "chat": []}
    monkeypatch.setattr(telegram.threading, "Thread", now)
    monkeypatch.setattr(telegram, "_send", lambda chat, text, *a, **k: log["sent"].append(text) or 1)
    monkeypatch.setattr(telegram, "_edit", lambda chat, mid, text, *a, **k: log["sent"].append(text))
    monkeypatch.setattr(telegram, "_call", lambda *a, **k: {})
    monkeypatch.setattr(telegram, "_file", lambda fid, limit: ogg())
    monkeypatch.setattr(telegram, "_check", lambda *a: log["checked"].append(a))
    monkeypatch.setattr(telegram, "_chat", lambda *a: log["chat"].append(a))
    return log


def note(kind="voice", **extra):
    return {"message": {"chat": {"id": 4400}, "from": {"language_code": "en"}, "message_id": 9, kind: {"file_id": "F", "file_size": 900, "mime_type": "audio/ogg"}, **extra}}


@pytest.mark.parametrize("kind", ["voice", "audio", "video_note", "video", "document"])
def test_telegram_shows_what_it_heard_then_checks_it(tg, kind):
    telegram.handle(note(kind))
    assert any("I heard" in x and "500000" in x for x in tg["sent"])
    assert tg["checked"][0][2] == SCAM and tg["checked"][0][6] == heard.CONTEXT


def test_telegram_talks_back_when_the_note_is_only_talk(tg, hears):
    hears["text"] = "How are you?"
    telegram.handle(note())
    assert not tg["checked"] and tg["chat"]


def test_a_forwarded_note_is_always_checked(tg, hears):
    hears["text"] = "Call me back quickly please"
    telegram.handle(note(forward_origin={"type": "user"}))
    assert tg["checked"]


def test_a_spoken_reply_to_our_question_is_a_follow_up(tg, hears):
    telegram._remember(4400, [71], "You have received 30 000 FCFA, transaction 123", "", "C-12345678")
    hears["text"] = "Yes, a man called and asked me to send it back"
    telegram.handle(note(reply_to_message={"message_id": 71}))
    args = tg["checked"][0]
    assert args[2] == "You have received 30 000 FCFA, transaction 123" and args[5] == "C-12345678"
    answers = args[6]["answers"]
    assert "send it back" in answers["ask"] and "money_received" not in answers  # it tells what happened, not what is in the balance


def test_telegram_says_why_when_it_could_not_hear(tg, hears):
    hears["text"] = RuntimeError("down")
    telegram.handle(note())
    assert "cannot listen right now" in tg["sent"][-1] and not tg["checked"]


def test_whatsapp_voice_notes_follow_the_same_path(monkeypatch, hears):
    sent, ran = [], []
    cloud = type("Cloud", (), {"send": lambda self, pid, to, text: sent.append(text) or f"out{len(sent)}", "download": lambda self, mid, limit: ogg(),
                                  "typing": lambda self, pid, mid: None})()
    monkeypatch.setattr(whatsapp, "client", cloud)
    monkeypatch.setattr(whatsapp.threading, "Thread", now)
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: ran.append((text, k["context"])) or {"verdict": "scam", "language": "en", "headline": "x"})
    for i, m in enumerate(({"type": "audio", "audio": {"id": "A"}}, {"type": "document", "document": {"id": "D", "mime_type": "audio/mpeg"}})):
        whatsapp._on_message("PID", {"from": "237671000009", "id": f"w{i}", **m})
    assert ran == [(SCAM, heard.CONTEXT)] * 2 and "I heard" in sent[0]


def test_sound_packages_load_only_when_a_note_arrives():
    """The service runs in little memory, and most checks have no sound."""
    import subprocess
    code = "import checkam.adapters.speech, sys; sys.exit(int('av' in sys.modules or 'grpc' in sys.modules))"
    from pathlib import Path
    assert subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1]).returncode == 0
