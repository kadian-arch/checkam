"""Flagged checks that tell the same story in different words, shown to an analyst as a suggestion.

The campaign graph links records by a shared number, a shared link or near-identical wording, so a scam that changes all three
escapes it. Here the hosted model turns each masked message into a vector and messages close in meaning are put side by side.
It is a lead to read, never evidence: no verdict, count, campaign or alert uses it.

CLOSE was measured on 12 December 2026 on the 86 scam messages of Stop Arnaque 237 (3,655 pairs). At 0.75, 20 pairs were
found and all 20 shared a kind of scam; 14 of them were not near copies and 4 of those crossed from one language to another.
At 0.70 only 80% did. It is a small set, so measure again when the dataset grows."""
from __future__ import annotations

import hashlib
import threading
from operator import mul

from . import config, store
from .adapters import nvidia

CLOSE = 0.75
DAYS, MOST = 90, 200        # how far back, and how many flagged checks at most
BATCH = 50
_vecs: dict[str, list[float]] = {}
_lock = threading.Lock()


def _key(text: str, model: str | None = None) -> str:
    return hashlib.sha1(f"{model or nvidia.embed_model()}|{text}".encode()).hexdigest()


def _unit(v: list[float]) -> list[float]:
    """Length one, so that closeness is a plain product later."""
    n = sum(map(mul, v, v)) ** 0.5
    return [x / n for x in v] if n else v


def vectors(texts: list[str]) -> list[list[float]] | None:
    """One vector a text, or None when the model is not there. Kept in memory: an unchanged message is sent once."""
    with _lock:
        new = list(dict.fromkeys(t for t in texts if _key(t) not in _vecs))
        for i in range(0, len(new), BATCH):
            got = nvidia.embed(new[i:i + BATCH])
            if not got:
                return None
            _vecs.update({_key(t): _unit(v) for t, v in zip(new[i:i + BATCH], got)})   # keyed by the model that answered
        if any(_key(t) not in _vecs for t in texts):   # the model changed part way: the rest are made by the new one
            got = nvidia.embed([t for t in texts if _key(t) not in _vecs])
            if not got:
                return None
            _vecs.update({_key(t): _unit(v) for t, v in zip([t for t in texts if _key(t) not in _vecs], got)})
            if any(_key(t) not in _vecs for t in texts):
                return None
        out = [_vecs[_key(t)] for t in texts]
        for k in list(_vecs)[:-4 * MOST]:
            del _vecs[k]
        return out


def group(rows: list[dict], vecs: list[list[float]]) -> list[list[dict]]:
    """Every member is close to every other one, so a chain of small steps never joins two different stories."""
    groups: list[list[int]] = []
    for i in range(len(rows)):
        home = next((g for g in groups if all(sum(map(mul, vecs[i], vecs[j])) >= CLOSE for j in g)), None)
        home.append(i) if home is not None else groups.append([i])
    return [[rows[i] for i in g] for g in groups]


def suggest() -> dict:
    if not nvidia.enabled():
        return {"available": False, "groups": []}
    rows = store.flagged_texts(DAYS, MOST)
    vecs = vectors([r["masked_text"] for r in rows]) if rows else []
    if vecs is None:
        return {"available": False, "groups": []}
    out = []
    for g in group(rows, vecs):
        camps = {r["campaign_id"] for r in g}
        if len({r["masked_text"] for r in g}) < 2 or (len(camps) == 1 and None not in camps):
            continue   # the same text sent again, or a campaign the graph already shows
        out.append({"size": len(g), "first": min(r["created"] for r in g), "last": max(r["created"] for r in g), "checks": g[:10]})
    return {"available": True, "groups": sorted(out, key=lambda x: (-x["size"], x["last"]))[:20]}
