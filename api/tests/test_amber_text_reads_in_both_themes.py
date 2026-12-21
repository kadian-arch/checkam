"""The amber signal colour is made for dark backgrounds: as text on the light theme it fails contrast (1.7:1 against 4.5:1). Text in amber
uses --signal-text, which is a darker amber by day and the same amber by night. Borders, fills and focus rings may use --signal."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web" / "src"


def test_no_text_is_coloured_with_the_raw_signal():
    for css in ("styles.css", "desk.css"):
        bad = re.findall(r"[^\n]*(?<![-\w])color:\s*var\(--signal\)[^\n]*", (WEB / css).read_text(encoding="utf-8"))
        assert not bad, (css, bad[:3])


def test_the_text_amber_exists_for_both_themes():
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    assert re.search(r':root\[data-theme="light"\][^{]*\{[^}]*--signal-text:\s*#8a5200', css)
    assert re.search(r':root:not\(\[data-theme="light"\]\)\s*\{[^}]*--signal-text:\s*#f5a524', css)


def test_the_workspace_follows_the_same_theme_as_the_site():
    """The desk was forced dark in two places (Portal and public/theme.js); one rule now decides for both."""
    assert 'dataset.theme = "dark"' not in (WEB / "Portal.tsx").read_text(encoding="utf-8")
    assert '"/analyst") === 0) t = "dark"' not in (WEB.parent / "public" / "theme.js").read_text(encoding="utf-8")
    assert "ThemeSwitch" in (WEB / "DeskFrame.tsx").read_text(encoding="utf-8")
