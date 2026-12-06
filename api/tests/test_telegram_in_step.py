"""The checkpoint: the Telegram bot must say what the website says. Each test fails when the bot drifts from the site
(a renamed section, a page that no longer exists, a menu that no longer matches /help, a claim that is not true)."""
import importlib.util
import json
import re

from checkam import config, store, telegram
from checkam.wording import typeset_fr

LANGS = ("en", "fr")
SCRIPT = config.ROOT / "api" / "scripts" / "telegram_profile.py"


def site(lang: str) -> dict:
    return json.loads((config.ROOT / "web" / "src" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))


def public_pages() -> tuple:
    from checkam import app
    pages = getattr(app, "PUBLIC_PAGES", None)
    if pages is None:  # defined only when the web build is present; read it from the source otherwise
        m = re.search(r"PUBLIC_PAGES = (\(.*?\))", (config.ROOT / "api" / "checkam" / "app.py").read_text(encoding="utf-8"))
        pages = eval(m.group(1))  # a literal tuple of strings
    return pages


def profile_script():
    spec = importlib.util.spec_from_file_location("telegram_profile", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _words(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _words(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from _words(v)
    elif isinstance(x, str):
        yield x


def everything_the_bot_says(monkeypatch=None) -> list[str]:
    """Every fixed text, every command reply in both languages, the profile and the steps after an action."""
    from checkam import advice
    out = list(_words([telegram.TEXT, telegram.LABEL, telegram.EVIDENCE, telegram.ALERTME, telegram.COMMANDS]))
    for lang in LANGS:
        out += [fn(lang) for fn, _ in telegram.INFO.values()]
        p = telegram.profile(lang)
        out += [p["short"], p["long"]] + [c["description"] for c in p["commands"]]
        out += [b["text"] for row in telegram.menu(lang) for b in row] + [b.get("url", "") for row in telegram.menu(lang) for b in row]
        for acted in advice.ACTED:
            out += advice.after_action(acted, ["mtn"], lang)
    out += list(telegram.PAGE.values())
    return out


def _capture(monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "_send", lambda chat, text, *a, **k: sent.append(text))
    monkeypatch.setattr(telegram, "_call", lambda method, **kw: {})
    monkeypatch.setattr(telegram, "_check", lambda *a: None)
    monkeypatch.setattr(telegram.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda self: target(*args)})())
    return sent


def test_every_command_in_help_is_handled(monkeypatch):
    sent = _capture(monkeypatch)
    for lang in LANGS:
        telegram._prefs.pop(7001, None)
        for command, *_ in telegram.COMMANDS:
            telegram.handle({"message": {"chat": {"id": 7001}, "from": {"language_code": lang}, "text": f"/{command}"}})
            assert sent and telegram.TEXT[lang]["unknown_cmd"] not in sent[-1], f"/{command} ({lang}) is in /help but not handled"
            telegram._prefs.pop(7001, None)   # /language switches; keep each run in its language


def test_help_lists_exactly_the_commands_and_the_telegram_menu_is_the_same_list():
    script = profile_script()
    for lang in LANGS:
        listed = re.findall(r"^/(\w+) ", telegram.help_text(lang), flags=re.M)
        assert listed == [c[0] for c in telegram.COMMANDS]
        menu = [c["command"] for c in telegram.profile(lang)["commands"]]
        assert menu == listed
        assert all(re.fullmatch(r"[a-z0-9_]{1,32}", c) for c in menu)   # what Telegram accepts as a command
    assert script.problems() == []                                     # within Telegram's length limits


def test_the_bot_uses_the_sites_names():
    for lang in LANGS:
        st = site(lang)
        for key in telegram.SITE_KEYS:
            want = typeset_fr(st[key]) if lang == "fr" else st[key]
            assert telegram.TEXT[lang][key] == want, (lang, key, telegram.TEXT[lang][key], want)
        names = {c: (fr if lang == "fr" else en) for c, en, fr in telegram.COMMANDS}
        assert names["radar"] == telegram.TEXT[lang]["radar_title"]
        assert names["pay"] == telegram.TEXT[lang]["nav_pay"] and names["call"] == telegram.TEXT[lang]["nav_call"]
        assert names["library"] == telegram.TEXT[lang]["nav_library"] and names["alerts"] == telegram.TEXT[lang]["alerts_title"]
        for verdict in ("scam", "suspicious", "looks_genuine", "cant_tell", "quiet"):
            assert telegram.LABEL[lang][verdict].split(" ", 1)[1] == typeset_fr(st[f"verdict_{verdict}"]).upper(), (lang, verdict)


def test_radar_title_matches_the_site_and_counts_are_read_live(monkeypatch):
    for lang in LANGS:
        assert typeset_fr(site(lang)["radar_title"]) in telegram._radar_text(lang)
    store.save_check({"id": "C-7ada0001", "created": store.now(), "masked_text": "radar test", "verdict": "scam", "confidence": 0.9, "language": "en",
                      "numbers": [], "links": [], "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text", "operator": "mtn",
                      "amount_fcfa": None, "scheme": "parcel"})
    n = next(r["n"] for r in store.radar()["top"] if r["scheme"] == "parcel")
    en, fr = telegram._radar_text("en"), telegram._radar_text("fr")
    assert f"{site('en')['schemes']['parcel']}: {n}" in en
    assert typeset_fr(site("fr")["schemes"]["parcel"]) in fr
    assert str(store.radar()["flagged"]) in en


def test_alerts_are_read_from_the_store_and_point_to_the_home_page_section():
    for lang in LANGS:
        text = telegram._alerts_text(lang)
        assert typeset_fr(site(lang)["alerts_title"]) in text
    assert telegram.PAGE["alerts"].endswith("/#alerts")


def test_every_checkam_link_is_a_page_the_site_serves():
    pages = public_pages()
    found = set()
    for text in everything_the_bot_says():
        for path in re.findall(r"(?:https?://)?checkam\.me(/[^\s#?)\"<,]*)?", text):
            p = (path or "").strip("/")
            if p.startswith("v/"):
                continue   # a signed answer's own link, served by its own route
            found.add(p)
            assert p in pages, f"the bot links to checkam.me/{p}, which the site does not serve"
    assert {"pay", "call", "paid", "library", "privacy"} <= found


def test_no_text_says_whatsapp_is_live():
    claim = re.compile(r"(?i)checkam (?:is )?(?:on|sur) whatsapp|(?:me|moi|us|nous) (?:on|sur) whatsapp|our whatsapp|notre whatsapp|whatsapp (?:channel|bot)|"
                       r"(?:cha[iî]ne|bot) whatsapp|wa\.me/")
    for text in everything_the_bot_says():
        assert not claim.search(text), text


def test_no_dashes_and_french_is_typeset():
    for text in everything_the_bot_says():
        assert chr(0x2014) not in text and chr(0x2013) not in text, text  # no em dash, no en dash
    for lang in ("fr",):
        texts = list(_words([telegram.TEXT[lang], telegram.ALERTME[lang], telegram.PROFILE[lang]])) + [fn(lang) for fn, _ in telegram.INFO.values()]
        for text in texts:
            plain = re.sub(r"https?://\S+|\b\d{1,2}:\d{2}\b|\*\d[\d*#]*#", "", text)
            assert not re.search(r" [:;?!»]|« |\w[:;?!]", plain), text


def test_profile_version_is_shown_where_the_owner_can_see_it(capsys):
    v = telegram.PROFILE_VERSION
    assert re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", v)  # semver MAJOR.MINOR.PATCH
    for lang in LANGS:
        assert v in telegram.profile(lang)["long"] and v in telegram.about_text(lang)
    assert profile_script().main(["--dry-run"]) == 0
    printed = capsys.readouterr().out
    assert f"version {v}" in printed and "/radar" in printed


def test_paid_gives_the_official_steps_and_the_page():
    from checkam import advice
    for lang in LANGS:
        text = telegram._paid_text(lang)
        assert "*126#" in text and "8787" in text and "8900" in text and "8202" in text and telegram.PAGE["paid"] in text
        for brand in ("mtn", "orange"):
            assert telegram._wa_number(brand) and telegram._wa_number(brand) in advice.OPERATOR[brand]["en"]
            assert telegram._wa_number(brand) in text
