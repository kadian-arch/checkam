import re
import pathlib

from checkam import app as appmod

SITE = (pathlib.Path(__file__).parents[2] / "web" / "src" / "Site.tsx").read_text(encoding="utf-8")


def test_policy_text_is_in_the_html_in_both_languages():
    for name in appmod.LEGAL_PARTS:
        for lang in ("en", "fr"):
            page = appmod.legal_html(name, lang)
            assert page.count("<h2>") == appmod.LEGAL_PARTS[name]
            assert not re.search(r"\{\w+\}", page), f"{name}/{lang}: a placeholder was left unfilled"
            assert "groundtruth.cm@gmail.com" in page


def test_server_and_site_show_the_same_sections():
    # the site maps over a list of section numbers; the server must render the same number
    for name, n in appmod.LEGAL_PARTS.items():
        fn = {"privacy": "PrivacyPage", "terms": "TermsPage"}[name]
        body = SITE[SITE.index(f"function {fn}"):]
        shown = re.search(r"const parts = \[([\d, ]+)\]", body).group(1)
        assert len(shown.split(",")) == n, f"{fn} shows {shown}, server renders {n}"


def test_terms_never_claim_a_channel_that_is_not_open():
    for lang in ("en", "fr"):
        assert "WhatsApp" not in appmod.legal_html("terms", lang)
