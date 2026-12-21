"""A model the AI service retires or refuses must be named, not swallowed: the trace keeps the service's reason, a 410 marks the
model as gone, the administrator's overview lists it, and the safety verdict is read in both reply shapes."""
import httpx
import pytest

from checkam import config
from checkam.adapters import nvidia


def _resp(code: int, payload: dict) -> httpx.Response:
    return httpx.Response(code, json=payload, request=httpx.Request("POST", "https://x/v1/chat/completions"))


def test_the_trace_keeps_the_services_reason():
    r = _resp(400, {"title": "Bad Request", "detail": "input_type must be query or passage for +237677000111"})
    why = nvidia._reason(r)
    assert "input_type must be query or passage" in why
    assert "677000111" not in why  # masked like everything else that leaves the adapter


def test_the_reason_never_names_our_account_with_the_provider():
    r = _resp(404, {"detail": "Function id 'f1' version 'null': Specified function in account 'AbC123xyz' is not found"})
    why = nvidia._reason(r)
    assert "AbC123xyz" not in why
    assert "Specified function in account is not found" in why
    assert "AbC" not in nvidia._reason(_resp(403, {"detail": 'Organization "AbC-org" has no access'}))


@pytest.fixture
def one_key(monkeypatch):
    monkeypatch.setattr(config, "MODEL_API_KEY", "k")
    monkeypatch.setattr(nvidia, "_pacers", [nvidia.Pacer("k", 1000)])
    nvidia.failing.clear()
    yield
    nvidia.failing.clear()


def test_a_retired_model_is_remembered_and_the_reason_is_said(monkeypatch, one_key):
    monkeypatch.setattr(nvidia._client, "post", lambda *a, **k: _resp(410, {"title": "Gone", "detail": "The model has reached its end of life"}))
    with pytest.raises(RuntimeError, match="410 The model has reached its end of life"):
        nvidia._post("/chat/completions", {"model": "old/model"}, 10)
    assert nvidia.failing["old/model"].startswith("410 The model has reached its end of life")


def test_the_overview_names_models_the_service_no_longer_lists(monkeypatch, one_key):
    listed = {"data": [{"id": m} for m in (config.MODEL_REASON, config.MODEL_FAST, config.MODEL_EMBED)]}
    monkeypatch.setattr(nvidia._client, "get", lambda *a, **k: httpx.Response(200, json=listed, request=httpx.Request("GET", "https://x/v1/models")))
    monkeypatch.setattr(nvidia, "_listed", (None, None))
    monkeypatch.setattr(nvidia.time, "monotonic", lambda: 60.0)  # a machine started a minute ago must still ask on the first look
    assert nvidia.missing_models() == [{"model": config.MODEL_SAFETY, "why": "not offered by the service"}]
    nvidia.failing[config.MODEL_EMBED] = "400 DEGRADED function cannot be invoked"  # listed, yet refused
    assert {m["model"]: m["why"] for m in nvidia.missing_models()}[config.MODEL_EMBED] == "400 DEGRADED function cannot be invoked"


def test_a_model_that_answers_again_is_no_longer_named(monkeypatch, one_key):
    nvidia.failing["m/x"] = "400 DEGRADED"
    monkeypatch.setattr(nvidia._client, "post", lambda *a, **k: _resp(200, {"choices": [{"message": {"content": "ok"}}]}))
    nvidia._post("/chat/completions", {"model": "m/x"}, 10)
    assert "m/x" not in nvidia.failing


@pytest.mark.parametrize("reply,safe", [("User Safety: unsafe\nResponse Safety: safe", True),
                                        ('{"User Safety": "unsafe", "Response Safety": "unsafe", "Safety Categories": "Fraud"}', False),
                                        ("I cannot tell", None)])
def test_the_safety_verdict_is_read_in_both_shapes(monkeypatch, one_key, reply, safe):
    monkeypatch.setattr(nvidia, "chat", lambda *a, **k: reply)
    assert nvidia.safety("message", "answer") is safe


@pytest.fixture
def guards(monkeypatch, one_key):
    """Three safety models; the service lists them all. Each call is recorded, and a refused one lands in `failing` as _post does."""
    monkeypatch.setattr(nvidia, "SAFETY_MODELS", ["g/one", "g/two", "g/three"])
    monkeypatch.setattr(config, "MODEL_SAFETY", "g/one")
    monkeypatch.setattr(nvidia, "_listed", (0.0, {"g/one", "g/two", "g/three", config.MODEL_FAST}))
    monkeypatch.setattr(nvidia, "_refused_at", {})
    clock = [1000.0]
    monkeypatch.setattr(nvidia.time, "monotonic", lambda: clock[0])
    state = {"down": set(), "asked": []}
    def chat(messages, model=None, **k):
        state["asked"].append(model)
        if model in state["down"]:
            nvidia.failing[model] = "404 not found"
            return None
        return "Response Safety: unsafe" if model == config.MODEL_FAST else "User Safety: unsafe\nResponse Safety: safe"
    monkeypatch.setattr(nvidia, "chat", chat)
    return state, clock


def test_the_next_safety_model_reads_the_reply_when_one_is_refused(guards):
    state, _ = guards
    state["down"] = {"g/one"}
    assert nvidia.safety("msg", "reply") is True
    assert state["asked"] == ["g/one", "g/two"]


def test_a_refused_safety_model_is_skipped_then_asked_again_later(guards):
    state, clock = guards
    state["down"] = {"g/one"}
    nvidia.safety("msg", "reply")
    state["asked"].clear()
    nvidia.safety("msg", "reply")
    assert state["asked"] == ["g/two"]            # not knocked on again at once
    clock[0] += nvidia.RETRY_REFUSED + 1
    state["down"] = set()
    state["asked"].clear()
    nvidia.safety("msg", "reply")
    assert state["asked"] == ["g/one"]            # restored by the service, used again


def test_the_fast_model_reads_the_reply_only_when_no_safety_model_answers(guards):
    state, _ = guards
    state["down"] = {"g/one", "g/two", "g/three"}
    assert nvidia.safety("Send 2500 FCFA", "Send the 2500 FCFA to claim your prize") is False
    assert state["asked"] == ["g/one", "g/two", "g/three", config.MODEL_FAST]


def test_a_backup_the_service_does_not_offer_is_not_asked(guards, monkeypatch):
    state, _ = guards
    monkeypatch.setattr(nvidia, "_listed", (0.0, {"g/one", "g/three", config.MODEL_FAST}))
    state["down"] = {"g/one"}
    nvidia.safety("msg", "reply")
    assert state["asked"] == ["g/one", "g/three"]
