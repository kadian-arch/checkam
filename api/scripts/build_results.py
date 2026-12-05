"""Build the measured results page data (web/src/content/results.json) from the evaluation output files.

Nothing here is typed by hand: every figure is read from a result file, and every date from the document
that reported the run. If a figure and the document disagree, the script stops.

  python api/scripts/build_results.py                    # uses the saved synthetic screenshot run if there is one
  python api/scripts/build_results.py --run-forensics    # also re-runs the synthetic screenshot test (about a minute)
"""
import argparse
import datetime
import json
import random
import re
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
EVALS = ROOT / "evals"
DATA = ROOT / "data" / "sample" / "messages.parquet"
DOC = ROOT / "docs" / "source" / "project_document.json"
README = ROOT / "README.md"
OUT = ROOT / "web" / "src" / "content" / "results.json"
FORENSICS_RAW = ROOT / "web" / "src" / "content" / "forensics-synthetic-run.json"

POS = {"scam", "suspicious"}

# the tuned runs the README names as current; change these tags when a newer full run is published
TUNED = [
    ("tuned_rules_model", "results-v6-modelon-all.json"),
    ("tuned_rules_only", "results-v5-modeloff-all.json"),
]


def metrics(pairs):
    """pairs: (label, verdict) for each message"""
    tp = sum(1 for l, v in pairs if l == "scam" and v in POS)
    fn = sum(1 for l, v in pairs if l == "scam" and v not in POS)
    fp = sum(1 for l, v in pairs if l != "scam" and v in POS)
    tn = sum(1 for l, v in pairs if l != "scam" and v not in POS)
    return {"n": len(pairs), "scams": tp + fn, "genuine": fp + tn, "caught": tp, "missed": fn, "false_alarms": fp,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            "false_alarm_rate": round(fp / (fp + tn), 3) if fp + tn else None,
            "need_more_details": sum(1 for _, v in pairs if v == "cant_tell")}


def doc_rows():
    """every table row of the project document, flattened to its strings"""
    doc = json.loads(DOC.read_text(encoding="utf-8"))

    def strings(x):
        if isinstance(x, str):
            yield x
        elif isinstance(x, dict):
            if isinstance(x.get("t"), str):
                yield x["t"]
            for v in x.values():
                if isinstance(v, (list, dict)):
                    yield from strings(v)
        elif isinstance(x, list):
            for v in x:
                yield from strings(v)

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("rows"), list):
                for row in x["rows"]:
                    yield [" ".join(strings(c)) for c in row]
            for v in x.values():
                yield from walk(v)
        elif isinstance(x, list):
            for v in x:
                yield from walk(v)

    return list(walk(doc))


def date_from_doc(m, rows):
    """the project document reports each run in a table row: label (with its date), precision, recall, false alarms"""
    want = [f"{m['precision']:.3f}", f"{m['recall']:.3f}", str(m["false_alarms"])]
    for r in rows:
        if len(r) >= 4 and [c.strip() for c in r[1:4]] == want:
            d = re.search(r"\((\d{1,2} \w{3} \d{4})", r[0])
            if d:
                return datetime.datetime.strptime(d.group(1), "%d %b %Y").date().isoformat(), r[0]
    return None, None


def tuned_run(key, fname, rows):
    path = EVALS / fname
    d = json.loads(path.read_text(encoding="utf-8"))
    s = d["summary"]
    m = metrics([(r["label"], r["verdict"]) for r in d["results"]])
    # the stored summary and a recount from the per-message verdicts must agree
    for k in ("precision", "recall", "false_alarm_rate"):
        if abs(m[k] - s[k]) > 0.0006:
            raise SystemExit(f"{fname}: {k} recount {m[k]} differs from the stored {s[k]}")
    date, label = date_from_doc(m, rows)
    if not date:
        raise SystemExit(f"{fname}: no row in {DOC.name} reports {m['precision']}/{m['recall']}/{m['false_alarms']}; cannot date it")
    return {"key": key, "kind": "tuned", "model": "on" in s["mode"].split("nemotron=")[1], "date": date,
            "file": f"evals/{fname}", "date_from": f"{DOC.relative_to(ROOT).as_posix()}: {label}",
            "near_copies_hidden": s.get("near_copies_hidden"), "sender_given": s.get("with_sender"),
            "recall_checkable": s.get("recall_checkable_messages"), **m}


def blind_run():
    """The first strict run (26 Oct 2026) scored the training split. 70 of those messages had been studied while the
    rules were written (evaluate.py --sample 70: seed 7, stratified); the other 148 had never been looked at, and they
    are the blind set. The log keeps every miss, so every verdict can be rebuilt."""
    log = EVALS / "strict-train.log"
    text = log.read_text(encoding="utf-8", errors="replace")
    s = json.loads(text[text.index("{"): text.index("\nmisses:")])
    misses = {m.group(1): m.group(3) for m in re.finditer(r"^\s+(\S+) (scam|not_scam) -> (\w+) \|", text, re.M)}

    rows = duckdb.connect().execute("SELECT id, label FROM read_parquet(?) WHERE split = 'train' ORDER BY id", [str(DATA)]).fetchall()
    rows = [{"id": i, "label": l} for i, l in rows]
    if len(rows) != s["n"]:
        raise SystemExit(f"train split has {len(rows)} messages, the log scored {s['n']}")
    # the same draw as evaluate.py --sample 70
    rnd, k = random.Random(7), 70
    pos = [r for r in rows if r["label"] == "scam"]
    neg = [r for r in rows if r["label"] != "scam"]
    studied = rnd.sample(pos, min(len(pos), k * len(pos) // len(rows) + 1)) + rnd.sample(neg, min(len(neg), k - k * len(pos) // len(rows) - 1))
    studied_ids = {r["id"] for r in studied}

    def verdict(r):  # anything not listed as a miss was answered right
        if r["id"] in misses:
            return misses[r["id"]]
        return "scam" if r["label"] == "scam" else "looks_genuine"

    every = metrics([(r["label"], verdict(r)) for r in rows])
    if abs(every["precision"] - s["precision"]) > 0.0006 or abs(every["recall"] - s["recall"]) > 0.0006:
        raise SystemExit("rebuilt verdicts do not match the log summary")
    blind = metrics([(r["label"], verdict(r)) for r in rows if r["id"] not in studied_ids])
    # the log lists only misses, so a genuine message answered "need more details" (a right answer) cannot be placed
    blind["need_more_details"] = None

    readme = README.read_text(encoding="utf-8")
    m = re.search(r"first blind run \((\d{1,2} \w+ \d{4})\) scored precision (\d+\.\d+) and recall (\d+\.\d+)", readme)
    if not m:
        raise SystemExit("README no longer states the first blind run")
    if round(blind["precision"], 2) != float(m.group(2)) or round(blind["recall"], 2) != float(m.group(3)):
        raise SystemExit(f"rebuilt blind figures {blind['precision']}/{blind['recall']} differ from the README {m.group(2)}/{m.group(3)}")
    date = datetime.datetime.strptime(m.group(1), "%d %B %Y").date().isoformat()
    return {"key": "blind_first", "kind": "blind", "model": "on" in s["mode"].split("nemotron=")[1], "date": date,
            "file": "evals/strict-train.log", "date_from": "README.md: first blind run",
            "near_copies_hidden": s.get("near_copies_hidden"), "sender_given": s.get("with_sender"),
            "method": "training split minus the 70 messages studied while writing rules (evaluate.py --sample 70, seed 7)",
            **blind}


def forensics(rerun: bool):
    if rerun:
        p = subprocess.run([sys.executable, str(ROOT / "api" / "scripts" / "offline_forensics_eval.py")], capture_output=True, text=True, cwd=ROOT)
        if p.returncode:
            raise SystemExit(f"offline_forensics_eval.py failed: {p.stderr[-500:]}")
        raw = json.loads(p.stdout)
        FORENSICS_RAW.write_text(json.dumps({"ran": datetime.date.today().isoformat(), "script": "api/scripts/offline_forensics_eval.py",
                                             "result": raw}, indent=1) + "\n", encoding="utf-8")
    if not FORENSICS_RAW.exists():
        return None
    saved = json.loads(FORENSICS_RAW.read_text(encoding="utf-8"))
    cases = [{"case": name, "tampered": v["positive"], "n": v["n"], "flagged": v["flagged"]} for name, v in saved["result"].items()]
    return {"synthetic": True, "date": saved["ran"], "file": FORENSICS_RAW.relative_to(ROOT).as_posix(), "script": saved["script"], "cases": cases}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-forensics", action="store_true")
    a = ap.parse_args()

    con = duckdb.connect()
    total, scams = con.execute("SELECT count(*), count(*) FILTER (WHERE label = 'scam') FROM read_parquet(?)", [str(DATA)]).fetchone()
    rows = doc_rows()
    runs = [blind_run()] + [tuned_run(k, f, rows) for k, f in TUNED]
    out = {
        "generated": datetime.date.today().isoformat(),
        "set": {"name": "Stop Arnaque 237 labelled messages", "size": total, "scams": scams, "genuine": total - scams},
        "flagged_means": "scam or be careful (suspicious)",
        "runs": runs,
        "forensics": forensics(a.run_forensics),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(f"set: {total} labelled messages ({scams} scam, {total - scams} genuine)")
    print(f"{'run':18s} {'date':10s} {'n':>4s} {'prec':>6s} {'recall':>6s} {'false alarms':>14s}  source")
    for r in runs:
        print(f"{r['key']:18s} {r['date']:10s} {r['n']:4d} {r['precision']:6.3f} {r['recall']:6.3f} {r['false_alarms']:4d} of {r['genuine']:3d}  {r['file']}")
    f = out["forensics"]
    if f:
        print(f"synthetic screenshots ({f['date']}, {f['file']}):")
        for c in f["cases"]:
            print(f"  {c['case']:28s} {'tampered' if c['tampered'] else 'clean':8s} flagged {c['flagged']} of {c['n']}")
    else:
        print("synthetic screenshots: no saved run (use --run-forensics)")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
