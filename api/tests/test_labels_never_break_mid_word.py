"""A label chip is one word or a short phrase. In a narrow table column the grade chip broke as "Conf / irme / d" at
laptop width (filmed 24 Dec 2026). The base chip rule keeps every chip on one line, so no grade, verdict or kind label can break."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web" / "src"


def test_the_base_chip_rule_keeps_its_text_on_one_line():
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    rule = re.search(r"^\.chip \{([^}]*)\}", css, re.M)
    assert rule, "the base .chip rule is missing"
    assert re.search(r"white-space:\s*nowrap", rule.group(1))


def test_no_chip_variant_lets_its_text_wrap_again():
    for css in ("styles.css", "desk.css"):
        text = (WEB / css).read_text(encoding="utf-8")
        bad = re.findall(r"[^\n]*\.chip[^{\n]*\{[^}]*white-space:\s*(?:normal|pre-wrap|break-spaces)[^}]*\}", text)
        assert not bad, (css, bad[:2])
