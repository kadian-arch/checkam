"""Take the team's own checks out of the public figures. Run it where the service runs (the Render shell):

    python api/scripts/mark_tests.py                                   the last 40 checks, newest first, with their ids
    python api/scripts/mark_tests.py --last 120                        more of them
    python api/scripts/mark_tests.py --between 2026-12-12T21:00 2026-12-12T23:59     only those, times in UTC
    python api/scripts/mark_tests.py --mark C-1234abcd C-5678ef01      leave these out of every figure
    python api/scripts/mark_tests.py --mark --between FROM TO          leave out all of that period
    python api/scripts/mark_tests.py --unmark C-1234abcd               count it again

Nothing is deleted: a marked check keeps its answer and its signed page. The texts shown are the masked copies."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checkam import store  # noqa: E402


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--last", type=int, default=40)
    ap.add_argument("--between", nargs=2, metavar=("FROM", "TO"))
    ap.add_argument("--mark", nargs="*")
    ap.add_argument("--unmark", nargs="+")
    a = ap.parse_args(argv)
    before = store.check_stats()
    if a.between:
        rows = store.checks_between(*a.between)
    else:
        rows = store.recent_checks(a.last, trials=True)
    if a.unmark:
        done = store.mark_tests(a.unmark, False)
    elif a.mark is not None:
        if not a.mark and not a.between:
            print("Give the ids to mark, or a period with --between.")
            return 1
        done = store.mark_tests(a.mark or [r["id"] for r in rows], True)
    else:
        for r in rows:
            flag = "TEST" if r.get("test") else "    "
            print(f"{flag} {r['id']}  {(r['created'] or '')[:16]}  {(r['verdict'] or ''):13} {(r['channel'] or ''):10} {' '.join((r['masked_text'] or '').split())[:90]}")
        print(f"\n{len(rows)} shown. Public figures now: {before['unique']} messages checked, {before['unique_flagged']} scams or warnings.")
        return 0
    after = store.check_stats()
    print(f"{done} changed. Messages checked: {before['unique']} -> {after['unique']}. Scams or warnings: {before['unique_flagged']} -> {after['unique_flagged']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
