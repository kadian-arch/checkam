"""How often each kind of answer was right, measured on an evaluation run, for the figure people see.

    python api/scripts/measure_accuracy.py [evals/results-....json]

An answer kind is the verdict plus the strongest reason behind it (strong, medium or weak). Kinds with fewer than
MIN_N answers fall back to the verdict alone. The figure shown is the lower end of the 95% Wilson interval, so a
small sample never reads as certainty: 26 right out of 26 is shown as "at least 87%", not 100%.
"""
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "evals" / "results-v1-13dec-model-nosender-all.json"  # text only, hosted model on: closest to real use
OUT = ROOT / "api" / "checkam" / "data" / "accuracy.json"
MIN_N = 20


def band(signals: list) -> str:
    weights = [s["weight"] for s in signals if s.get("direction") == "scam" and s.get("status") == "accepted"]
    return "strong" if "strong" in weights else "medium" if "medium" in weights else "weak" if weights else "none"


def right(r: dict) -> bool | None:
    if r["verdict"] in ("scam", "suspicious"):
        return r["label"] == "scam"
    if r["verdict"] == "looks_genuine":
        return r["label"] != "scam"
    return None  # "can't tell" claims nothing, so it is neither right nor wrong


def measure(results: list) -> dict:
    kinds, verdicts = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for r in results:
        ok = right(r)
        if ok is None:
            continue
        for table, key in ((kinds, f"{r['verdict']}/{band(r.get('signals', []))}"), (verdicts, r["verdict"])):
            table[key][0] += ok
            table[key][1] += 1
    pick = lambda t: {k: {"right": v[0], "n": v[1]} for k, v in sorted(t.items())}
    return {"kinds": {k: v for k, v in pick(kinds).items() if v["n"] >= MIN_N}, "verdicts": pick(verdicts)}


def main():
    run = Path(sys.argv[1]) if len(sys.argv) > 1 else RUN
    data = json.loads(run.read_text(encoding="utf-8"))
    out = {"run": run.name, "measured": str(date.today()), "min_n": MIN_N,
           "note": "Messages studied while the rules were built: read as an upper bound for messages CheckAm has never seen.",
           **measure(data["results"])}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
