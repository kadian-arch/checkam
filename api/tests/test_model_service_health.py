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


@pytest.fixture
def one_key(monkeypatch):
    monkeypatch.setattr(config, "MODEL_API_KEY", "k")
    monkeypatch.setattr(nvidia, "_pacers", [nvidia.Pacer("k", 1000)])
    nvidia.gone.clear()
    yield
    nvidia.gone.clear()


def test_a_retired_model_is_remembered_and_the_reason_is_said(monkeypatch, one_key):
    monkeypatch.setattr(nvidia._client, "post", lambda *a, **k: _resp(410, {"title": "Gone", "detail": "The model has reached its end of life"}))
    with pytest.raises(RuntimeError, match="410 The model has reached its end of life"):
        nvidia._post("/chat/completions", {"model": "old/model"}, 10)
    assert "old/model" in nvidia.gone


def test_the_overview_names_models_the_service_no_longer_lists(monkeypatch, one_key):
    listed = {"data": [{"id": m} for m in (config.MODEL_REASON, config.MODEL_FAST, config.MODEL_EMBED)]}
    monkeypatch.setattr(nvidia._client, "get", lambda *a, **k: httpx.Response(200, json=listed, request=httpx.Request("GET", "https://x/v1/models")))
    monkeypatch.setattr(nvidia, "_listed", (None, None))
    monkeypatch.setattr(nvidia.time, "monotonic", lambda: 60.0)  # a machine started a minute ago must still ask on the first look
    assert nvidia.missing_models() == [config.MODEL_SAFETY]
    nvidia.gone.add(config.MODEL_FAST)
    assert set(nvidia.missing_models()) == {config.MODEL_SAFETY, config.MODEL_FAST}


@pytest.mark.parametrize("reply,safe", [("User Safety: unsafe\nResponse Safety: safe", True),
                                        ('{"User Safety": "unsafe", "Response Safety": "unsafe", "Safety Categories": "Fraud"}', False),
                                        ("I cannot tell", None)])
def test_the_safety_verdict_is_read_in_both_shapes(monkeypatch, one_key, reply, safe):
    monkeypatch.setattr(nvidia, "chat", lambda *a, **k: reply)
    assert nvidia.safety("message", "answer") is safe
