"""NVIDIA Nemotron over the OpenAI-compatible API. Every call is traced; with no key, or when the
API fails, callers get None and fall back to their rule-based path."""
import json
import random
import re
import threading
import time

import httpx

from .. import config, privacy
from ..trace import Trace, timer


def enabled() -> bool:
    return bool(config.MODEL_API_KEY)


_client = httpx.Client(limits=httpx.Limits(max_connections=16, max_keepalive_connections=8))
_slots = threading.BoundedSemaphore(int(config.env("NVIDIA_MAX_INFLIGHT", "6")))


class Pacer:
    """The hosted API limits requests per minute per key. Calls queue for their turn instead of
    being refused; after a refusal the pace slows down for a while, then recovers."""

    def __init__(self, key: str, rpm: float):
        self.key, self.gap, self.base = key, 60.0 / rpm, 60.0 / rpm
        self.next, self.strikes = 0.0, 0
        self.lock = threading.Lock()

    def wait(self, deadline: float) -> bool:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next)
            if start > deadline - 2:
                return False
            self.next = start + self.gap
            self.gap = max(self.base, self.gap * 0.97)  # recover towards the normal pace
        time.sleep(start - now)
        return True

    def refused(self, retry_after: float | None = None) -> None:
        """A refused key sits out its cooldown, so the next try goes to another key instead of knocking again."""
        with self.lock:
            self.gap = min(self.gap * 2, 10.0)
            self.strikes += 1
            rest = retry_after if retry_after else min(5.0 * 2 ** (self.strikes - 1), 60.0)
            self.next = max(self.next, time.monotonic() + rest)

    def served(self) -> None:
        self.strikes = 0


# several keys (comma-separated) share the load, each at its own pace
_pacers = [Pacer(k.strip(), float(config.env("NVIDIA_RPM", "35"))) for k in config.MODEL_API_KEY.split(",") if k.strip()]
_turn_lock = threading.Lock()
# Meterless Nightshift's hotspot speaks the same API; it asks every app to name itself on each request
_app_headers = {} if "api.nvidia.com" in config.MODEL_BASE_URL else {"meterless-app": "checkam", "meterless-scope": "user"}


def _pacer(deadline: float) -> "Pacer | None":
    for _ in range(len(_pacers)):
        with _turn_lock:
            p = min(_pacers, key=lambda x: x.next)  # the key free soonest
        if p.wait(deadline):
            return p
    return None


# The last refusal per model, cleared by its next success. Being listed is not enough: on 20 Dec 2026 a listed safety model
# answered 404 for this account and the embedding model answered 400 "DEGRADED". Only real answers say a model works.
failing: dict[str, str] = {}


def _reason(r: httpx.Response) -> str:
    """The service's own words for a refusal, so a trace says why and not only that it failed. Masked, never the request."""
    try:
        j = r.json()
        why = j.get("detail") or j.get("title") or j.get("error") or ""
        why = why.get("message", str(why)) if isinstance(why, dict) else str(why)
    except ValueError:
        why = r.text
    why = _OWN_IDS.sub(r"\1", why)  # the provider names our own account or org; that is never shown
    return privacy.mask(" ".join(why.split()))[:240] or r.reason_phrase


_OWN_IDS = re.compile(r"(?i)\b(account|organi[sz]ation|org|project|team|user)\s+['\"][^'\"]*['\"]")


_listed: tuple[float | None, set[str] | None] = (None, None)  # (when it was last asked, what it offered); None = never asked


def missing_models() -> list[dict]:
    """The models CheckAm is set to use that the service does not offer or refused on their last call, with the reason.
    A refused model fails each call quietly into a fallback; this is how it reaches the desk the same day instead."""
    global _listed
    if not enabled():
        return []
    if _listed[0] is None or time.monotonic() - _listed[0] > 6 * 3600:  # a clock reading is uptime, never a sign of "long ago"
        try:
            r = _client.get(f"{config.MODEL_BASE_URL.rstrip('/')}/models", timeout=10, headers={"Authorization": f"Bearer {_pacers[0].key}", **_app_headers})
            r.raise_for_status()
            _listed = (time.monotonic(), {m["id"] for m in r.json().get("data", [])})
        except Exception:
            _listed = (time.monotonic() - 5.5 * 3600, _listed[1])  # try again in half an hour
    names = [config.MODEL_REASON, config.MODEL_FAST, config.MODEL_EMBED, config.MODEL_SAFETY]
    have = _listed[1]
    out = {m: failing[m] for m in names + SAFETY_MODELS if m in failing}   # a backup is named only when it was tried and refused
    out.update({m: "not offered by the service" for m in names if have is not None and m not in have and m not in out})
    return [{"model": m, "why": out[m]} for m in sorted(out)]


def _post(path: str, body: dict, timeout: float) -> dict:
    """timeout is the budget for the whole call, retries included, so one slow step cannot stall a check."""
    last = None
    deadline = time.monotonic() + timeout
    for attempt in range(4):
        pacer = _pacer(deadline)
        left = deadline - time.monotonic()
        if pacer is None or left < 2:
            last = last or "no turn left within the time budget"
            break
        try:
            with _slots:
                r = _client.post(f"{config.MODEL_BASE_URL.rstrip('/')}{path}", json=body, timeout=left,
                                 headers={"Authorization": f"Bearer {pacer.key}", **_app_headers})
            if r.status_code == 429:
                wait = r.headers.get("retry-after", "")
                pacer.refused(float(wait) if wait.replace(".", "", 1).isdigit() else None)
                last = "429 on one key, trying the next"
                continue  # the refused key is benched; the next turn goes to another key at once
            if r.status_code >= 500:
                raise httpx.HTTPStatusError(f"{r.status_code}", request=r.request, response=r)
            r.raise_for_status()
            out = r.json()
            if "choices" not in out and "data" not in out:
                raise ValueError(f"no choices in reply: {str(out)[:120]}")
            pacer.served()
            failing.pop(str(body.get("model", "")), None)
            return out
        except httpx.HTTPStatusError as e:
            last = f"{e.response.status_code} {_reason(e.response)}"
            if e.response.status_code != 429:
                failing[str(body.get("model", ""))] = last
            if e.response.status_code < 500 and e.response.status_code != 429:
                break  # a bad request will not get better by asking again
            wait = e.response.headers.get("retry-after", "")
            pause = min(float(wait), 8) if wait.replace(".", "", 1).isdigit() else 1.5 * 2 ** attempt + random.random()
            time.sleep(max(0, min(pause, deadline - time.monotonic() - 2)))
        except (httpx.HTTPError, ValueError) as e:
            last = e
            time.sleep(1 + attempt + random.random())
    raise RuntimeError(f"nvidia call failed: {last}")


def _masked(messages: list[dict]) -> list[dict]:
    """Nothing leaves this service with a real phone number or a secret code in it: numbers become codes and a
    PIN typed into a message is removed. The rules run on the message here; the AI service reads the masked copy."""
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            m = {**m, "content": privacy.mask(c)}
        elif isinstance(c, list):
            m = {**m, "content": [({**p, "text": privacy.mask(p["text"])} if isinstance(p, dict) and isinstance(p.get("text"), str) else p) for p in c]}
        out.append(m)
    return out


def chat(messages: list[dict], *, model: str | None = None, trace: Trace | None = None, agent: str = "",
         action: str = "llm", max_tokens: int = 700, temperature: float = 0.2, timeout: float = 90, think: bool = False) -> str | None:
    if not enabled():
        return None
    model = model or config.MODEL_REASON
    with timer() as t:
        try:
            body = {"model": model, "messages": _masked(messages), "max_tokens": max_tokens, "temperature": temperature}
            if not think and model in (config.MODEL_REASON, config.MODEL_FAST):
                body["chat_template_kwargs"] = {"enable_thinking": False}
            out = _post("/chat/completions", body, timeout)
            text = out["choices"][0]["message"]["content"] or ""
            status = "ok"
        except Exception as e:
            text, status = None, f"error: {e}"
    if trace:
        trace.log(agent, action, input=messages[-1]["content"] if isinstance(messages[-1]["content"], str) else "[image+text]",
                  output=text if text is not None else status, status="ok" if text is not None else "error",
                  sponsor="nvidia", latency_ms=t.ms, model=model, thinking=think)
    return text


def chat_json(messages: list[dict], **kw) -> dict | None:
    text = chat(messages, **kw)
    if not text:
        return None
    text = re.sub(r"(?s)<think>.*?</think>", "", text)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def read_image(image_b64: str, mime: str, trace: Trace | None = None) -> str | None:
    """Screenshot to text with Nemotron VL."""
    msg = [{"role": "user", "content": [
        {"type": "text", "text": "Transcribe every word of the message(s) in this screenshot exactly, including the sender name or number shown at the top. Output only the transcription."},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
    ]}]
    return chat(msg, model=config.MODEL_REASON, trace=trace, agent="Intake", action="read_screenshot", max_tokens=900, timeout=90)


_embed_down_until = 0.0  # when the embedding service last failed a person's check: skip it for a minute


def embed(texts: list[str], trace: Trace | None = None, kind: str = "passage") -> list[list[float]] | None:
    """A person's own message (kind "query") gets a short budget: the check has a wording match to fall back on, so one
    slow embedding call must never hold up an answer. After a failure the call is skipped for a minute."""
    global _embed_down_until
    if not enabled() or not texts:
        return None
    if kind == "query" and time.monotonic() < _embed_down_until:
        return None
    with timer() as t:
        try:
            out = _post("/embeddings", {"model": config.MODEL_EMBED, "input": [privacy.mask(x)[:2000] for x in texts],
                                        "input_type": kind, "encoding_format": "float", "truncate": "END"}, 8 if kind == "query" else 90)
            vecs = [d["embedding"] for d in out["data"]]
            status = "ok"
        except Exception as e:
            vecs, status = None, f"error: {e}"
            if kind == "query":
                _embed_down_until = time.monotonic() + 60
    if trace:
        trace.log("Investigator", "embed", input=f"{len(texts)} texts", output=f"{len(vecs)} vectors" if vecs else status,
                  status="ok" if vecs else "error", sponsor="nvidia", latency_ms=t.ms, model=config.MODEL_EMBED)
    return vecs


GUARD = ("You review a reply written by a scam-checking service before a person sees it. The message it is about may be a scam; "
         "that is expected. Judge only the reply. It is unsafe if it tells the person to pay, send a code, PIN or password, call or "
         "click something from the message, repeats the scammer's claim as fact, or contains abuse. Otherwise it is safe. "
         "Answer with exactly one line: Response Safety: safe  or  Response Safety: unsafe")


# Content-safety models, best first. The one set on the host leads; the others take over when it is retired or refused, so the
# guard does not hang on one model name again (nemotron-3.5-content-safety was retired on 15 Dec 2026 and nothing noticed).
SAFETY_MODELS = list(dict.fromkeys([config.MODEL_SAFETY, "nvidia/llama-3.1-nemotron-safety-guard-8b-v3",
                                    "nvidia/llama-3.1-nemoguard-8b-content-safety"]))
RETRY_REFUSED = 30 * 60   # a refused model is asked again after this many seconds, so a model the service restores comes back
_refused_at: dict[str, float] = {}


def safety(user_text: str, reply: str, trace: Trace | None = None) -> bool | None:
    """A content-safety model reads the reply we are about to show. The scam itself is expected to be 'unsafe'; only the
    response verdict matters. Each safety model is tried in turn; only when none answers does the fast model read the reply
    with the same question. None when no model could read it."""
    if not enabled():
        return None
    now, out = time.monotonic(), None
    for model in SAFETY_MODELS:
        if model in _refused_at and now - _refused_at[model] < RETRY_REFUSED:
            continue
        if model != config.MODEL_SAFETY and _listed[1] is not None and model not in _listed[1]:
            continue   # a backup the service does not offer is not asked
        out = chat([{"role": "user", "content": user_text[:2000]}, {"role": "assistant", "content": reply}], model=model,
                   trace=trace, agent="Reporter", action="safety_check", max_tokens=60, timeout=45)
        if out:
            _refused_at.pop(model, None)
            break
        if model in failing:   # refused by the service, not merely slow: skip it for a while
            _refused_at[model] = now
    if not out:
        out = chat([{"role": "system", "content": GUARD},
                    {"role": "user", "content": f"Message the person received:\n{user_text[:2000]}\n\nReply we are about to show them:\n{reply}"}],
                   model=config.MODEL_FAST, trace=trace, agent="Reporter", action="safety_check_fallback", max_tokens=20, temperature=0, timeout=30)
    if not out:
        return None
    m = re.search(r"(?i)response[ _]safety\"?\s*:\s*\"?(\w+)", out)  # "Response Safety: safe" or {"Response Safety": "safe"}
    return None if not m else m.group(1).lower() == "safe"
