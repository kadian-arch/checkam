"""The figure behind an answer: how often answers of the same kind were right when we measured them.

It replaces a confidence made by a formula. Source: data/accuracy.json, written by api/scripts/measure_accuracy.py
from an evaluation run. The figure shown is the lower end of the 95% Wilson interval, never the raw rate.
"""
import functools
import json
import math
from pathlib import Path

FILE = Path(__file__).parent / "data" / "accuracy.json"


@functools.lru_cache(maxsize=1)
def table() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def floor(right: int, n: int, z: float = 1.96) -> float:
    """Lower end of the Wilson score interval: what we can claim at least, given how few answers were measured."""
    if n <= 0:
        return 0.0
    p = right / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - spread) / (1 + z * z / n))


def band(findings: list) -> str:
    weights = [f["weight"] for f in findings if f.get("direction") == "scam" and f.get("status") == "accepted"]
    return "strong" if "strong" in weights else "medium" if "medium" in weights else "weak" if weights else "none"


def measured(verdict: str, findings: list | None = None) -> dict | None:
    """{"right", "n", "at_least", "run"} for answers like this one, or None when nothing comparable was measured."""
    t = table()
    if verdict not in ("scam", "suspicious", "looks_genuine") or not t:
        return None
    m = (t.get("kinds", {}).get(f"{verdict}/{band(findings or [])}") if findings is not None else None) or t.get("verdicts", {}).get(verdict)
    if not m or not m.get("n"):
        return None
    return {"right": m["right"], "n": m["n"], "at_least": round(floor(m["right"], m["n"]), 2), "run": t.get("run", "")}
