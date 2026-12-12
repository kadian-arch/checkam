"""Scores CheckAm once on messages nobody has studied, and shows totals only.

The input is a CSV with the columns text, label (scam or genuine), and optionally sender and language. It should hold messages
people really received and that were never shown to anyone who works on the rules. The script never prints or stores a message
or which one was wrong: seeing the misses is what turns an unseen set into a tuned one. It refuses rows that copy a message we
already hold, records the file's fingerprint, and says when the same file has been scored before.

  api\\.venv\\Scripts\\python.exe api\\scripts\\score_blind.py blind.csv --out evals\\blind_v2.json
"""
import argparse
import csv
import hashlib
import json
import math
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "api"))
os.environ.setdefault("CHECKAM_SEED_ON_START", "false")

FLAGGED = ("scam", "suspicious")


def interval(hit: int, n: int) -> list[float] | None:
    """95% Wilson interval: with a small set the range matters more than the point."""
    if not n:
        return None
    z, p = 1.96, hit / n
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((mid - half) / (1 + z * z / n), 3), round((mid + half) / (1 + z * z / n), 3)]


def totals(pairs: list[tuple[str, str]]) -> dict:
    """pairs of (label, verdict)"""
    scams = [v for l, v in pairs if l == "scam"]
    real = [v for l, v in pairs if l == "genuine"]
    caught, wrong = sum(v in FLAGGED for v in scams), sum(v in FLAGGED for v in real)
    return {"scams": len(scams), "scams_caught": caught, "recall": round(caught / len(scams), 3) if scams else None, "recall_95": interval(caught, len(scams)),
            "genuine": len(real), "genuine_flagged": wrong, "false_alarm_rate": round(wrong / len(real), 3) if real else None, "false_alarm_95": interval(wrong, len(real)),
            "genuine_called_scam": sum(v == "scam" for v in real), "precision": round(caught / (caught + wrong), 3) if caught + wrong else None,
            "scams_cant_tell": sum(v == "cant_tell" for v in scams)}


def usable(rows: list[dict], known: list[str]) -> tuple[list[dict], Counter]:
    from checkam.similarity import is_near_copy
    kept, dropped = [], Counter()
    for r in rows:
        text, label = (r.get("text") or "").strip(), (r.get("label") or "").strip().lower()
        if not text or label not in ("scam", "genuine"):
            dropped["no text or no clear label"] += 1
        elif any(is_near_copy(text, k) for k in known):
            dropped["copy of a message we already hold"] += 1
        elif any(is_near_copy(text, k["text"]) for k in kept):
            dropped["copy of another row"] += 1
        else:
            kept.append({**r, "text": text, "label": label})
    return kept, dropped


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Score once on unseen messages; totals only.")
    p.add_argument("file", type=Path)
    p.add_argument("--out", type=Path, default=ROOT / "evals" / "blind_v2.json")
    p.add_argument("--also-known", type=Path, nargs="*", default=[], help="other CSV files whose messages were studied")
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args(argv)
    from checkam import agents, config, textlang
    from checkam.adapters.data import data
    from checkam.adapters import nvidia
    known = [r["text"] for r in data().sql(f"SELECT text FROM {config.ZETARIS_DB}.messages", why="messages already held")]
    for name in ("real_messages", "everyday", "pidgin_voice", "wide_scope", "redteam_scams", "hunt_genuine_candidates"):
        f = ROOT / "evals" / f"{name}.json"
        known += [r.get("text", "") for r in json.loads(f.read_text(encoding="utf-8"))] if f.exists() else []
    for f in a.also_known:
        with f.open(encoding="utf-8-sig", newline="") as fh:
            known += [r.get("text") or "" for r in csv.DictReader(fh)]
    with a.file.open(encoding="utf-8-sig", newline="") as fh:
        rows, dropped = usable(list(csv.DictReader(fh)), [k for k in known if k])
    mark = hashlib.sha256(a.file.read_bytes()).hexdigest()
    history = json.loads(a.out.read_text(encoding="utf-8")) if a.out.exists() else []
    before = sum(h["file_sha256"] == mark for h in history)

    def check(r, with_sender):
        return agents.run_check(r["text"], sender=(r.get("sender") or "") if with_sender else "", persist=False, echo=False).get("verdict") or "cant_tell"

    result = {"date": date.today().isoformat(), "file_sha256": mark, "run_number_on_this_file": before + 1, "hosted_model": bool(nvidia.enabled()),
              "dropped": dict(dropped), "rows": len(rows)}
    with ThreadPoolExecutor(a.workers) as pool:
        for name, sender in (("text_only", False), ("with_sender", True)):
            said = list(pool.map(lambda r: check(r, sender), rows))
            pairs = [(r["label"], v) for r, v in zip(rows, said)]
            by = {}
            for r, pair in zip(rows, pairs):
                by.setdefault(textlang.detect(r["text"]), []).append(pair)
            result[name] = {**totals(pairs), "by_language": {k: totals(v) for k, v in sorted(by.items())}}
    a.out.write_text(json.dumps(history + [result], ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if before:
        print(f"This file was already scored {before} time(s): only the first run counts as unseen.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
