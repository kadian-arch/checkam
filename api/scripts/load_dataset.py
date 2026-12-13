"""Load a Stop Arnaque 237 release into CheckAm: check the files against the release's own checksums, copy the tables the
agents read and write down which version they are.

  python api/scripts/load_dataset.py path/to/release/v1.0

Afterwards, in this order: evaluate.py, learn_weights.py --save on its results, offline_train.py, build_library.py.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "data" / "sample"
TABLES = {"messages": "messages.parquet", "reports": "details/reports.parquet", "public_alerts": "details/public_alerts.parquet",
          "genuine_messages": "details/genuine_messages.parquet", "scam_numbers": "details/scam_numbers.parquet"}


def checksums(release: Path) -> dict[str, str]:
    lines = (release / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    return {name: digest for digest, name in (ln.split(None, 1) for ln in lines if ln.strip())}


def problems(release: Path, sums: dict[str, str]) -> list[str]:
    out = []
    for file in TABLES.values():
        path = release / file
        if not path.exists():
            out.append(f"{file} is missing")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != sums.get(file):
            out.append(f"{file} does not match SHA256SUMS.txt")
    return out


def load(release: Path, target: Path = TARGET) -> dict:
    sums = checksums(release)
    bad = problems(release, sums)
    if bad:
        raise SystemExit("not loaded: " + "; ".join(bad))
    target.mkdir(parents=True, exist_ok=True)
    for table, file in TABLES.items():
        shutil.copyfile(release / file, target / f"{table}.parquet")
    rows = {t: duckdb.sql(f"SELECT count(*) FROM read_parquet('{(target / f'{t}.parquet').as_posix()}')").fetchone()[0] for t in TABLES}
    labels = dict(duckdb.sql(f"SELECT label, count(*) FROM read_parquet('{(target / 'messages.parquet').as_posix()}') GROUP BY label ORDER BY label").fetchall())
    note = {"dataset": "Stop Arnaque 237", "version": release.name.lstrip("v"), "doi": "10.5281/zenodo.23287617",
            "rows": rows, "labels": labels, "sha256": {t: sums[f] for t, f in TABLES.items()}}
    (target / "dataset.json").write_text(json.dumps(note, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return note


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("release", type=Path)
    done = load(ap.parse_args().release)
    print(f"loaded Stop Arnaque 237 version {done['version']} into {TARGET}")
    sys.exit(0)
