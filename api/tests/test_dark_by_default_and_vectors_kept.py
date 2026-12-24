"""Two fixes of 24 Dec 2026.
CheckAm opens dark until a person picks light; the choice stays theirs. Before, the device setting decided, so most visitors
saw the light theme first.
The vectors of the scam records were never written to disk: the save sat after a return, so every restart asked the
embedding service for all of them again."""
import json
from pathlib import Path

from checkam import agents

WEB = Path(__file__).resolve().parents[2] / "web"


def test_the_site_and_the_workspace_open_dark_unless_the_person_chose_light():
    early = (WEB / "public" / "theme.js").read_text(encoding="utf-8")
    app = (WEB / "src" / "theme.ts").read_text(encoding="utf-8")
    assert 't = "dark";' in early and "prefers-color-scheme" not in early
    assert 'savedTheme() ?? "dark"' in app and "prefers-color-scheme" not in app
    assert "prefers-color-scheme" not in (WEB / "index.html").read_text(encoding="utf-8")


def test_the_record_vectors_are_kept_on_disk(tmp_path, monkeypatch):
    target = tmp_path / "embeddings.json"
    monkeypatch.setattr(agents, "EMBED_FILE", target)
    monkeypatch.setattr(agents.nvidia, "embed_model", lambda: "model-a")
    monkeypatch.setattr(agents.nvidia, "embed", lambda texts, trace=None, kind="passage": [[0.1, 0.2] for _ in texts])
    monkeypatch.setattr(agents, "_cache", dict(agents._cache))
    agents.warm_embeddings([{"id": "R-1", "text": "invented scam text one"}, {"id": "R-2", "text": "invented scam text two"}])
    assert target.exists()
    assert len(json.loads(target.read_text(encoding="utf-8"))) == 2
