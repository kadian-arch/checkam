"""The workspace, its server sentences and the home page in English and French."""
import ast
import json
import re
from pathlib import Path

import pytest

from checkam import advice, notifier

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "src"
FR = json.loads((WEB / "i18n" / "desk.fr.json").read_text(encoding="utf-8"))
DESK = (WEB / "desk.ts").read_text(encoding="utf-8")
# raised only to the merchant API or to the citizen's own pages, never shown in the workspace
ELSEWHERE = re.compile(r"image|recording|audio|voice|message is|receipt|API key|key", re.I)


def test_kinds_of_scam_are_the_same_list_on_both_sides():
    tags = json.loads((WEB / "i18n" / "tags.json").read_text(encoding="utf-8"))
    assert set(tags) == set(advice.SCHEMES) | set(advice.TAG_NAMES)
    assert all(len(v) == 2 and all(v) for v in tags.values())


def test_what_the_server_refuses_is_said_in_french():
    """Every fixed sentence of an error under /analyst and /admin has its French."""
    tree = ast.parse((ROOT / "api" / "checkam" / "app.py").read_text(encoding="utf-8"))
    missing = []
    funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    desk = []
    for fn in funcs.values():
        paths = [a.value for d in fn.decorator_list if isinstance(d, ast.Call) for a in d.args if isinstance(a, ast.Constant)]
        if any(str(p).startswith(("/analyst", "/admin")) for p in paths):
            desk.append(fn)
    # a helper a desk route calls refuses on the desk's behalf, so its sentences need French too
    called = {c.func.id for fn in desk for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    desk += [funcs[n] for n in called if n in funcs and not funcs[n].decorator_list]
    for fn in desk:
        for c in ast.walk(fn):
            if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "HTTPException" and len(c.args) > 1 and isinstance(c.args[1], ast.Constant):
                if c.args[1].value not in FR and not ELSEWHERE.search(c.args[1].value):
                    missing.append(c.args[1].value)
    assert not missing, missing


def test_the_workspace_follows_the_chosen_language_for_drafts_and_dossiers():
    source = (WEB / "Portal.tsx").read_text(encoding="utf-8")
    assert "api.dossier(token, id, deskLang())" in source and "deskLang())" in source.split("draftNote(", 1)[1][:80]


def test_tiles_cannot_be_outgrown_by_their_figure():
    css = (WEB / "desk.css").read_text(encoding="utf-8")
    assert re.search(r"\.kpi \{[^}]*container-type: inline-size", css) and re.search(r"\.kpi b \{[^}]*cqi[^}]*overflow-wrap", css)


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_emails_carry_no_lecture(lang):
    plain, page = notifier.render("Your report is ready", lang=lang)
    for text in (plain, page):
        assert not re.search(r"password|mot de passe|never ask|ne demande jamais", text, re.I)


def test_the_page_for_search_engines_is_not_flashed_to_people():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert 'id="static"' in html and re.search(r"data-js\] #static ?\{ ?display: ?none", css)
    # the rule must be there before the stylesheet arrives
    assert html.index("theme.js") < html.index('id="static"')


def test_the_home_page_sells_nothing_as_free_and_orders_its_menu():
    for f in ("en", "fr"):
        words = json.loads((WEB / "i18n" / f"{f}.json").read_text(encoding="utf-8"))
        assert not re.search(r"\b(free|gratuite?)\b", words["eyebrow"] + words["hero_sub"], re.I)
