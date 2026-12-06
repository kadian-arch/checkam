"""Write everything CheckAm gathered for the next dataset release into one CSV: the checks analysts confirmed or
corrected, and the checks people gave. One row per check. An analyst's decision is the label when there is one; the
person's own label otherwise. Columns are those of dataset_curate.py; text is the masked text CheckAm stored.

  api\.venv\Scripts\python.exe api\scripts\export_dataset.py candidates.csv
  api\.venv\Scripts\python.exe api\scripts\dataset_curate.py candidates.csv --out clean.csv
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "api"))
from checkam import store  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Export analyst decisions and contributions for dataset curation.")
    p.add_argument("out", type=Path, help="where to write the CSV")
    a = p.parse_args(argv)
    rows = store.dataset_records()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(store.contributions_csv(rows), encoding="utf-8", newline="")
    print(f"{len(rows)} rows written to {a.out}")
    for name, field in (("source", "source"), ("label", "label"), ("language", "language")):
        counts = Counter(r[field] or "unknown" for r in rows)
        print(f"by {name}: " + (", ".join(f"{k} {v}" for k, v in counts.most_common()) or "none"))
    print("Read the file by eye for leftover personal details before it goes anywhere else.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
