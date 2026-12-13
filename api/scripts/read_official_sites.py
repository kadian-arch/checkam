"""Read the official sites CheckAm knows and keep the links they publish, with the date: api/checkam/data/official_links.json

    python api/scripts/read_official_sites.py             read every site again
    python api/scripts/read_official_sites.py mtn.cm      only these

The service reads a site itself when it needs it. This file is what it falls back on when a site is slow, down or refuses programs. A site
that cannot be read keeps its earlier entry and date. Sites that only open in a browser are added by hand with "read": "browser".
A site whose certificate is expired is never read: nobody can tell who is answering."""
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checkam.adapters import linkcheck, linkopen  # noqa: E402

FILE = linkopen.OFFICIAL
# put there by the people who built the site, a test copy, a video or a share button: none of it is the organisation's own address
NOISE = re.compile(r"^(?:firefox\.com|google\.com|windows\.microsoft\.com|apple\.com|(?:\w+\.)?wordpress\.org|html5box\.com|addthis\.com|mundi\.cm|stage\.|ec2-|https//|youtu\.be/|youtube\.com/watch|facebook\.com/sharer|twitter\.com/intent|get\.adobe\.com|joomla)")


def main(argv: list[str]) -> int:
    kept = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}
    sites = argv or sorted({d for *_, domains in linkcheck.INSTITUTIONS for d in domains if d.endswith(".cm") and d != "gov.cm" or d in linkcheck.LOCAL_SITES})
    for d in sites:
        links = sorted(x for x in linkopen._home_links(d, 30) if not NOISE.match(x) and not linkcheck.belongs(re.split(r"[/?]", x)[0], (d,)))
        if links:
            kept[d] = {"read": "program", "on": date.today().isoformat(), "links": links}
        print(f"{d}: {len(links)} links" + ("" if links else ", not read" + (f", keeping {kept[d]['on']}" if d in kept else "")), flush=True)
    FILE.write_text(json.dumps(dict(sorted(kept.items())), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
