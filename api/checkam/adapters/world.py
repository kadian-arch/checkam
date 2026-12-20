"""Client for the campaign graph (Meterless World Model engine, TypeScript service)."""
from . import breaker

from .. import config
from ..trace import Trace, timer

SOURCE = "stop-arnaque-237"
CHECKS = "checkam-check"


def _call(method: str, path: str, trace: Trace | None, agent: str, action: str, **kw):
    with timer() as t:
        r = breaker.request("world", method, f"{config.WORLD_MODEL_URL}{path}", **kw)
        if r is None:
            data, ok = {"error": "world model unreachable"}, False
        else:
            data = r.json() if r.status_code < 500 else None
            ok = r.status_code < 400
    if trace:
        summary = {k: v for k, v in (data or {}).items() if k not in ("campaigns", "campaign", "audit")} if isinstance(data, dict) else data
        trace.log(agent, action, input=path, output=summary, status="ok" if ok else "error", sponsor="meterless", latency_ms=t.ms)
    return data if ok else None


def health() -> dict | None:
    return _call("GET", "/health", None, "", "")


def ingest(observations: list[dict], trace: Trace | None = None, agent: str = "Investigator") -> dict | None:
    return _call("POST", "/ingest", trace, agent, "world_ingest", json={"observations": observations})


def campaigns(trace: Trace | None = None, agent: str = "Investigator") -> list[dict]:
    out = _call("GET", "/campaigns", trace, agent, "world_campaigns")
    return (out or {}).get("campaigns", [])


def set_aside_kind(verdict: str) -> str:
    """How the graph files a check that is not a scam or a warning, so it never seeds or joins a campaign."""
    return "genuine" if verdict == "looks_genuine" else "unclear"


def check_observation(row: dict) -> dict:
    """A saved check as the campaign graph receives it when the check is made: masked text, number codes, links and scam types."""
    import json

    def arr(v):
        return v if isinstance(v, list) else json.loads(v or "[]")
    kind = "check" if row.get("verdict") in ("scam", "suspicious") else set_aside_kind(row.get("verdict") or "")
    return {"externalId": row.get("case_id") or row["id"], "kind": kind, "at": row["created"], "text": row.get("masked_text") or "",
            "source": {"kind": CHECKS, "at": row["created"], "runId": row.get("run_id") or ""},
            "entities": [{"type": "number", "name": n} for n in arr(row.get("numbers")) if n] + [{"type": "link", "name": h} for h in arr(row.get("links")) if h] +
                        [{"type": "scam_type", "name": t} for t in arr(row.get("scam_types")) if t]}


def context(obs_id: str, source: str = CHECKS, trace: Trace | None = None, agent: str = "Investigator") -> dict | None:
    return _call("GET", f"/context?source={source}&id={obs_id}", trace, agent, "world_context")


def observation(obs_id: str, source: str = SOURCE) -> dict | None:
    return _call("GET", f"/observation?source={source}&id={obs_id}", None, "", "")


def forget(before: str | None = None, ids: list[str] | None = None) -> dict | None:
    """Ask the campaign graph to forget old citizen checks (or named ones). The open dataset is never touched."""
    return _call("POST", "/forget", None, "", "", json={"system": CHECKS, "before": before, "ids": ids or []})
