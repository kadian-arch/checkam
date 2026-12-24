"""A voice note turned into text, so it can be checked like any other message.

Two ways to reach a speech model, tried in this order:
  1. SPEECH_API_URL: any service with the OpenAI-style /audio/transcriptions route (a self-hosted Whisper, Groq and others).
  2. NVIDIA's hosted speech models (Parakeet first), with the model key the service already has. They speak gRPC and want plain
     16 kHz sound. NVIDIA retires models and sometimes runs none (23 Dec 2026), so a set SPEECH_API_URL is what keeps voice up.

The sound is decoded here, whatever the phone recorded (ogg, m4a, mp3, webm, wav), so no phone or app is left out. Nothing is
saved: the bytes live for the length of one check.

The language is never forced. Told "English" about a French note, the model translates it instead of writing what was said. Pidgin
is heard as English, and "you don win" can come back as "you don't win": every place that takes a voice note therefore shows the
person what was heard, and the checks judge what is asked, not how it is written."""
import importlib.util
import io
import re
import threading
import time
import wave
from array import array

import httpx

from .. import config
from ..trace import Trace, timer

# loaded at the first voice note, not at start: the service runs in little memory and most checks have no sound
_PACKAGES = all(importlib.util.find_spec(m) for m in ("av", "grpc"))

RATE = 16_000
MAX_BYTES = 12_000_000
MAX_SECONDS = 180          # what is heard of one voice note; the longer part is left out and the person is told
SILENCE = 120              # loudest moment below this (of 32767) is a recording with nothing in it
TIMEOUT = 45

NVIDIA_SERVER = config.env("SPEECH_NVIDIA_SERVER", "grpc.nvcf.nvidia.com:443")
# Hosted speech models, best first. NVIDIA retires hosted endpoints (whisper-large-v3 answered NOT_FOUND on 23 Dec 2026), so
# the call walks down this list and keeps the first that answers; one set on the host leads. Each id is the function-id on the
# model's "Try API" page at build.nvidia.com.
NVIDIA_FUNCTIONS = list(dict.fromkeys(f for f in (
    config.env("SPEECH_NVIDIA_FUNCTION"),
    "2b940e91-a70e-4483-a958-d50408b96589",   # nvidia/parakeet-tdt-0.6b: 25 European languages, English and French included
    "71203149-d3b7-4460-8231-1be2543a1fca",   # nvidia/parakeet-1.1b-rnnt-multilingual-asr
    "b702f636-f60c-4a3d-a6f4-f3568c13bd7d",   # openai/whisper-large-v3, deprecated; kept last in case it is restored
) if f))
# "multi" lets the model recognise the language; a model that wants a code is asked with "" and then en-US, never a guessed French
LANGUAGE_CODES = ("multi", "", "en-US")
GONE_FOR = 30 * 60
PER_CALL = 15              # one model may not spend the whole wait: a model with no worker running never answers
RESTING_FOR = 5 * 60      # a model that did not answer in time is skipped this long, then asked again
_gone: dict[str, float] = {}   # function-id -> when the service last said it does not exist
METHOD = "/nvidia.riva.asr.RivaSpeechRecognition/Recognize"

# Whisper was trained on film subtitles: over noise or music it can write a subtitle credit nobody said
INVENTED = re.compile(r"(?i)\s*(?:(?:sous-titr\w*|subtitl\w*|captions?)\b[^.!?\n]*(?:amara|communaut[ée]|community|radio-canada|by|par|soci[ée]t[ée])[^.!?\n]*(?:\.\w+)?|"
                      r"(?:thanks?|thank you)(?: very much| so much)? for watching[^.!?\n]*|merci d'avoir regard[ée][^.!?\n]*|abonnez-vous[^.!?\n]*)[.!?\s]*")


def _own_url() -> str:
    return config.env("SPEECH_API_URL").rstrip("/")


def _nvidia_keys() -> list[str]:
    return [k.strip() for k in config.MODEL_API_KEY.split(",") if k.strip().startswith("nvapi")]


def enabled() -> bool:
    return bool(_PACKAGES and (_own_url() or _nvidia_keys()))


class Unreadable(ValueError):
    """The file is not a sound we can open."""


def decode(raw: bytes) -> tuple[bytes, float, bool]:
    """Any recording as 16 kHz mono 16-bit samples: (samples, seconds kept, was it cut)."""
    import av
    out, size, limit, cut = [], 0, MAX_SECONDS * RATE * 2, False
    try:
        with av.open(io.BytesIO(raw)) as box:
            if not box.streams.audio:
                raise Unreadable("no sound in this file")
            to_mono = av.AudioResampler(format="s16", layout="mono", rate=RATE)
            for frame in box.decode(box.streams.audio[0]):
                for f in to_mono.resample(frame):
                    out.append(bytes(f.planes[0])[: f.samples * 2])
                    size += f.samples * 2
                if size >= limit:
                    cut = True
                    break
            if not cut:
                for f in to_mono.resample(None):
                    out.append(bytes(f.planes[0])[: f.samples * 2])
    except Unreadable:
        raise
    except Exception as e:  # the decoder has its own family of errors, one per container
        raise Unreadable(str(e)[:120]) from e
    pcm = b"".join(out)[:limit]
    return pcm, len(pcm) / 2 / RATE, cut


def is_silent(pcm: bytes) -> bool:
    samples = array("h", pcm[: len(pcm) // 2 * 2])
    return len(samples) < RATE // 4 or max(abs(s) for s in samples[::7]) < SILENCE


def clean(text: str) -> str:
    """What was said, without the subtitle credits the model sometimes adds over silence or music."""
    return re.sub(r"\s+", " ", INVENTED.sub(" ", text or "")).strip()


def _wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------- OpenAI-style service
def _own_keys() -> list[str]:
    """SPEECH_API_KEY may hold several keys separated by commas (two free accounts, say): each is tried in turn."""
    return [k.strip() for k in config.env("SPEECH_API_KEY").split(",") if k.strip()] or [""]


def _ask_own(pcm: bytes, timeout: float) -> str:
    data = {"model": config.env("SPEECH_MODEL", "whisper-large-v3"), "response_format": "json", "temperature": "0"}
    deadline, last = time.monotonic() + timeout, None
    for key in _own_keys():
        left = deadline - time.monotonic()
        if left < 2:
            break
        r = httpx.post(f"{_own_url()}/audio/transcriptions", data=data, files={"file": ("voice.wav", _wav(pcm), "audio/wav")},
                       headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=left)
        if r.status_code in (401, 403, 429) or r.status_code >= 500:
            last = r   # this key is refused, over its limit, or the service stumbled: the next key may be served
            continue
        r.raise_for_status()
        return str(r.json().get("text") or "")
    if last is not None:
        last.raise_for_status()
    raise RuntimeError("speech call failed: no key or no time left")


# ---------------------------------------------------------------------------------------------------- NVIDIA over gRPC
def _messages():
    """The four message types this call needs, with the field numbers of nvidia/riva/proto/riva_asr.proto. Written out here
    because the vendor package brings a compiler and a dozen services with it."""
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    F = descriptor_pb2.FieldDescriptorProto
    file = descriptor_pb2.FileDescriptorProto(name="checkam_speech.proto", package="checkam.speech", syntax="proto3")

    def add(name: str, *fields) -> None:
        m = file.message_type.add(name=name)
        for fname, number, kind, repeated in fields:
            f = m.field.add(name=fname, number=number, label=F.LABEL_REPEATED if repeated else F.LABEL_OPTIONAL)
            if isinstance(kind, str):
                f.type, f.type_name = F.TYPE_MESSAGE, f".checkam.speech.{kind}"
            else:
                f.type = kind
    add("Config", ("encoding", 1, F.TYPE_INT32, False), ("sample_rate_hertz", 2, F.TYPE_INT32, False), ("language_code", 3, F.TYPE_STRING, False),
        ("max_alternatives", 4, F.TYPE_INT32, False), ("audio_channel_count", 7, F.TYPE_INT32, False), ("enable_automatic_punctuation", 11, F.TYPE_BOOL, False))
    add("Request", ("config", 1, "Config", False), ("audio", 2, F.TYPE_BYTES, False))
    add("Alternative", ("transcript", 1, F.TYPE_STRING, False))
    add("Result", ("alternatives", 1, "Alternative", True))
    add("Response", ("results", 1, "Result", True))
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    return tuple(message_factory.GetMessageClass(pool.FindMessageTypeByName(f"checkam.speech.{n}")) for n in ("Request", "Response"))


_grpc_lock = threading.Lock()
_call = None


def _recognize():
    import grpc
    global _call
    with _grpc_lock:
        if _call is None:
            request, response = _messages()
            channel = grpc.secure_channel(NVIDIA_SERVER, grpc.ssl_channel_credentials(), options=[("grpc.max_send_message_length", 16_000_000)])
            _call = (request, channel.unary_unary(METHOD, request_serializer=request.SerializeToString, response_deserializer=response.FromString))
        return _call


def _ask_nvidia(pcm: bytes, timeout: float) -> str:
    import grpc
    request, call = _recognize()
    deadline, last = time.monotonic() + timeout, None
    usable = [f for f in NVIDIA_FUNCTIONS if time.monotonic() - _gone.get(f, -GONE_FOR) >= GONE_FOR] or NVIDIA_FUNCTIONS
    for function in usable:
        for code in LANGUAGE_CODES:
            moved_on = False
            for key in _nvidia_keys():
                left = deadline - time.monotonic()
                if left < 2:
                    raise RuntimeError(f"speech call failed: {last or 'no time left'}")
                body = request(config={"encoding": 1, "sample_rate_hertz": RATE, "language_code": code,
                                       "max_alternatives": 1, "audio_channel_count": 1, "enable_automatic_punctuation": True}, audio=pcm)
                try:
                    out = call(body, timeout=min(left, PER_CALL), metadata=(("function-id", function), ("authorization", f"Bearer {key}")))
                    _gone.pop(function, None)
                    return " ".join(r.alternatives[0].transcript.strip() for r in out.results if r.alternatives)
                except grpc.RpcError as e:
                    last = e.code().name
                    if e.code() in (grpc.StatusCode.RESOURCE_EXHAUSTED, grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.UNAVAILABLE,
                                    grpc.StatusCode.PERMISSION_DENIED):
                        continue          # this key is refused or busy; another key may be served
                    if e.code() == grpc.StatusCode.NOT_FOUND:
                        _gone[function] = time.monotonic()   # retired: the next model, and this one again in half an hour
                        moved_on = True
                    elif e.code() == grpc.StatusCode.DEADLINE_EXCEEDED:
                        # no answer in time, often "failed to establish link to worker": the next model, this one after a rest
                        _gone[function] = time.monotonic() - GONE_FOR + RESTING_FOR
                        moved_on = True
                    elif e.code() != grpc.StatusCode.INVALID_ARGUMENT:
                        raise RuntimeError(f"speech call failed: {last}")   # the same sound will be refused again
                    break             # NOT_FOUND: next model; INVALID_ARGUMENT: next language code
            if moved_on:
                break
    raise RuntimeError(f"speech call failed: {last or 'no key or no time left'}")


def transcribe(raw: bytes, trace: Trace | None = None) -> dict:
    """{"text", "seconds", "cut", "problem"}. problem is "", "off", "unreadable", "silent" or "busy", so each place that takes a
    voice note can say exactly what went wrong."""
    out = {"text": "", "seconds": 0.0, "cut": False, "problem": ""}
    if not enabled():
        return {**out, "problem": "off"}
    with timer() as t:
        try:
            pcm, out["seconds"], out["cut"] = decode(raw)
            if is_silent(pcm):
                out["problem"] = "silent"
            else:
                for ask in ([_ask_own] if _own_url() else []) + ([_ask_nvidia] if _nvidia_keys() else []):
                    try:
                        out["text"], out["problem"] = clean(ask(pcm, TIMEOUT)), ""
                        out["problem"] = "" if out["text"] else "silent"
                        break
                    except Exception as e:
                        out["problem"] = "busy"
                        print(f"speech: {ask.__name__} {type(e).__name__} {str(e)[:120]}", flush=True)  # what failed, never a word that was said
        except Unreadable:
            out["problem"] = "unreadable"
    if trace:
        trace.log("Intake", "hear_voice_note", input=f"{out['seconds']:.0f} s of sound", output=out["text"][:300] or out["problem"],
                  status="ok" if out["text"] else "error", sponsor="nvidia" if not _own_url() else "none", latency_ms=t.ms,
                  model=config.env("SPEECH_MODEL", "whisper-large-v3") if _own_url() else "nvidia speech")
    return out
