"""Write the checks people gave to improve CheckAm into a CSV for the next dataset release.

The columns are the input columns of dataset_curate.py (date, who, source, link, text, language, label,
organisation_or_scam_type, notes). The text is the masked text CheckAm stored, never the original message. The label is
what the person said it was (not_sure becomes unsure). The check number and CheckAm's own answer go in notes, which the
curation step does not write out. The file is UTF-8 with a byte order mark so Excel shows French accents.

Contributions are deleted with their check after the keep period, so run this before then.

  api\\.venv\\Scripts\\python.exe api\\scripts\\export_contributions.py contributions.csv
  api\\.venv\\Scripts\\python.exe api\\scripts\\dataset_curate.py contributions.csv --out clean.csv
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "api"))
from checkam import store  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Export contributed checks for dataset curation.")
    p.add_argument("out", type=Path, help="where to write the CSV")
    a = p.parse_args(argv)
    rows = store.contribution_records()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(store.contributions_csv(rows), encoding="utf-8", newline="")
    print(f"{len(rows)} contributions written to {a.out}")
    for name, field in (("label", "label"), ("language", "language")):
        counts = Counter(r[field] or "unknown" for r in rows)
        print(f"by {name}: " + (", ".join(f"{k} {v}" for k, v in counts.most_common()) or "none"))
    print("Read the file by eye for leftover personal details before it goes anywhere else.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
