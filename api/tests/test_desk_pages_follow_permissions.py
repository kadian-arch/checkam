"""The workspace menu opens each page by a permission of access.py, never by a role's name. Every kind of account that exists, or
is added later as one more line of ROLES, gets the pages its permissions allow and no button the server would refuse."""
import re
from pathlib import Path

from checkam.access import Perm, ROLES

WEB = Path(__file__).resolve().parents[2] / "web" / "src"


def _pages() -> list[tuple[str, str]]:
    frame = (WEB / "DeskFrame.tsx").read_text(encoding="utf-8")
    table = frame[frame.index("const PAGES"):frame.index("export const pageAllowed")]
    return re.findall(r'\["(\w+)", "[^"]+", "(\w+)"\]', table)


def test_every_page_names_a_real_permission():
    pages = _pages()
    assert len(pages) >= 11
    assert {p for _, p in pages} <= {x.value for x in Perm}


def test_every_account_that_signs_in_has_a_first_page():
    for role, perms in ROLES.items():
        if role == "api_client":
            continue  # a system with an API key, it never signs in
        assert ("overview", "read_checks") in _pages() and Perm.READ_CHECKS in perms, role


def test_no_page_or_button_asks_for_a_role_by_name():
    for f in ("Portal.tsx", "DeskFrame.tsx"):
        text = (WEB / f).read_text(encoding="utf-8")
        found = re.findall(r'(?:\bs\.role|(?<![\w.])role)\s*[!=]==\s*"(?:admin|analyst|regulator|operator)"', text)  # the account being created (np.role) may be named
        assert not found, f"{f} decides by a role's name: {found}"
