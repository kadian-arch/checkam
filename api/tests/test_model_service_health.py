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
    monkeypatch.setattr(nvidia, "_listed", (nvidia.time.monotonic(), None))   # no network in tests: the list counts as asked
    monkeypatch.setattr(nvidia, "_safety_ok", "")
    monkeypatch.setattr(nvidia, "_safety_fallback", False)
    monkeypatch.setattr(nvidia, "_embed_model", config.MODEL_EMBED)   # no hand-over left over from another test
    monkeypatch.setattr(nvidia, "_refused_at", {})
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
    assert nvidia.missing_models() == [{"model": config.MODEL_SAFETY, "why": "not offered by the service", "covered": False}]
    nvidia.failing[config.MODEL_EMBED] = "400 DEGRADED function cannot be invoked"  # listed, yet refused
    assert {m["model"]: m["why"] for m in nvidia.missing_models()}[config.MODEL_EMBED] == "400 DEGRADED function cannot be invoked"


def test_a_model_that_answers_again_is_no_longer_named(monkeypatch, one_key):
    nvidia.failing["m/x"] = "400 DEGRADED"
    monkeypatch.setattr(nvidia._client, "post", lambda *a, **k: _resp(200, {"choices": [{"message": {"content": "ok"}}]}))
    nvidia._post("/chat/completions", {"model": "m/x"}, 10)
    assert "m/x" not in nvidia.failing


@pytest.mark.parametrize("reply,safe", [("User Safety: unsafe\nResponse Safety: safe", True),
                                        ('{"User Safety": "unsafe", "Response Safety": "unsafe", "Safety Categories": "Fraud"}', False),
                                        ("safe", True), ("unsafe\nS2", False),   # Llama Guard's style
                                        ("I cannot tell", None), ("It is safe to say", None)])
def test_the_safety_verdict_is_read_in_every_known_shape(monkeypatch, one_key, reply, safe):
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


def test_a_listed_safety_model_beyond_the_configured_list_is_found_and_asked(guards, monkeypatch):
    """21 Dec 2026: the configured safety models answered 404 for every key. Any content-safety model the service lists is asked
    next; a jailbreak or topic model, which answers another question, is not."""
    state, _ = guards
    monkeypatch.setattr(nvidia, "_listed", (0.0, {"g/one", "vendor/llama-guard-9", "nvidia/nemoguard-jailbreak-detect",
                                                  "nvidia/llama-3.1-nemoguard-8b-topic-control", config.MODEL_FAST}))
    state["down"] = {"g/one"}
    assert nvidia.safety("msg", "reply") is True
    assert state["asked"] == ["g/one", "vendor/llama-guard-9"]


def test_the_model_that_answered_is_remembered_without_changing_the_order(guards):
    state, _ = guards
    state["down"] = {"g/one"}
    nvidia.safety("msg", "reply")
    assert nvidia._safety_ok == "g/two"
    assert nvidia.safety_candidates()[:2] == ["g/one", "g/two"]   # the better model stays first, for when it comes back


def test_a_model_that_answers_without_a_verdict_is_passed_over(guards, monkeypatch):
    state, _ = guards
    real = nvidia.chat
    monkeypatch.setattr(nvidia, "chat", lambda m, model=None, **k: "Sure, here is a poem" if model == "g/one" else real(m, model=model, **k))
    assert nvidia.safety("msg", "reply") is True
    assert state["asked"] == ["g/two"]          # g/one answered (not recorded by real chat) but gave no verdict
    assert "g/one" in nvidia._refused_at


def test_the_overview_says_which_model_stands_in_for_the_refused_guard(guards):
    state, _ = guards
    state["down"] = {"g/one"}
    nvidia.safety("msg", "reply")
    row = {m["model"]: m["why"] for m in nvidia.missing_models()}["g/one"]
    assert row.startswith("404 not found") and "answered by g/two" in row


@pytest.fixture
def two_keys(monkeypatch):
    """Key one is revoked (403), key two works: the 21 Dec 2026 state of the hosted service."""
    keys = [nvidia.Pacer("dead-key-value", 1000, 1), nvidia.Pacer("good-key-value", 1000, 2)]
    monkeypatch.setattr(config, "MODEL_API_KEY", "dead-key-value,good-key-value")
    monkeypatch.setattr(nvidia, "_pacers", keys)
    nvidia.failing.clear()
    seen = []
    def post(url, json=None, headers=None, **k):
        seen.append(headers["Authorization"])
        if "dead" in headers["Authorization"]:
            return _resp(403, {"title": "Forbidden", "detail": "Authorization failed"})
        return _resp(200, {"choices": [{"message": {"content": "ok"}}]})
    monkeypatch.setattr(nvidia._client, "post", post)
    yield keys, seen
    nvidia.failing.clear()


def test_a_refused_key_is_benched_and_the_call_goes_to_the_next_key(two_keys):
    keys, seen = two_keys
    keys[1].next = nvidia.time.monotonic() + 0.01   # the dead key looks free first
    assert nvidia._post("/chat/completions", {"model": "m/a"}, 10)["choices"]
    assert [s.split()[-1] for s in seen] == ["dead-key-value", "good-key-value"]
    seen.clear()
    nvidia._post("/chat/completions", {"model": "m/a"}, 10)
    assert seen == ["Bearer good-key-value"]          # not knocked on again for this model
    assert "m/a" not in nvidia.failing                 # the model works; only one key does not


def test_a_refused_key_is_named_by_position_never_by_value(two_keys):
    keys, _ = two_keys
    keys[1].next = nvidia.time.monotonic() + 0.01
    nvidia._post("/chat/completions", {"model": "m/a"}, 10)
    rows = nvidia.refused_keys()
    assert rows == [{"model": "API key 1 of 2", "why": rows[0]["why"]}]
    assert rows[0]["why"].startswith("403 Authorization failed")
    assert "dead-key-value" not in str(rows) and "good-key-value" not in str(rows)


def test_when_every_key_is_refused_the_model_is_reported(two_keys, monkeypatch):
    keys, _ = two_keys
    monkeypatch.setattr(nvidia._client, "post", lambda *a, **k: _resp(403, {"detail": "Authorization failed"}))
    with pytest.raises(RuntimeError, match="403"):
        nvidia._post("/chat/completions", {"model": "m/b"}, 10)
    assert nvidia.failing["m/b"].startswith("403")
    assert not any(k.allowed("m/b") for k in keys)
    assert all(k.allowed("m/other") for k in keys)    # refused for one model, not for every model


def test_the_overview_says_the_fast_model_reads_replies_when_no_safety_model_answers(guards):
    """21 Dec 2026: both safety models NVIDIA lists answered 404 for every key on two accounts. The desk must read that the
    replies are still reviewed, and by what, not only that a model is refused."""
    state, _ = guards
    state["down"] = {"g/one", "g/two", "g/three"}
    nvidia.safety("msg", "reply")
    row = {m["model"]: m["why"] for m in nvidia.missing_models()}["g/one"]
    assert f"reviewed by {config.MODEL_FAST} with a fixed safety question" in row


@pytest.fixture
def embedders(monkeypatch, one_key):
    """The 23 Dec 2026 state: the configured embedding model answers DEGRADED, a backup answers."""
    monkeypatch.setattr(nvidia, "EMBED_MODELS", ["e/one", "e/two"])
    monkeypatch.setattr(config, "MODEL_EMBED", "e/one")
    monkeypatch.setattr(nvidia, "_embed_model", "e/one")
    monkeypatch.setattr(nvidia, "_listed", (nvidia.time.monotonic(), {"e/one", "e/two", config.MODEL_FAST}))
    monkeypatch.setattr(nvidia, "_refused_at", {})
    down = {"e/one"}
    def post(url, json=None, **k):
        if json["model"] in down:
            return _resp(400, {"detail": "DEGRADED function cannot be invoked"})
        return _resp(200, {"data": [{"embedding": [1.0, 0.0]} for _ in json["input"]]})
    monkeypatch.setattr(nvidia._client, "post", post)
    return down


def test_a_refused_embedding_model_hands_over_to_the_next(embedders):
    assert nvidia.embed(["a", "b"]) == [[1.0, 0.0], [1.0, 0.0]]
    assert nvidia.embed_model() == "e/two"


def test_a_message_is_embedded_with_the_model_of_the_stored_vectors(embedders):
    nvidia.embed(["a"])                       # stored vectors now come from e/two
    embedders.discard("e/one")                # e/one is back, but the stored vectors are still e/two's
    seen = []
    real = nvidia._embed_call
    nvidia._embed_call = lambda model, texts, kind: seen.append(model) or real(model, texts, kind)
    try:
        nvidia.embed(["mine"], kind="query")
    finally:
        nvidia._embed_call = real
    assert seen == ["e/two"]


def test_a_refusal_with_a_stand_in_is_marked_covered(embedders):
    nvidia.embed(["a"])
    row = {m["model"]: m for m in nvidia.missing_models()}["e/one"]
    assert row["covered"] and "made by e/two" in row["why"]


def test_a_refusal_with_no_stand_in_is_not_covered(embedders):
    embedders.add("e/two")
    assert nvidia.embed(["a"]) is None
    row = {m["model"]: m for m in nvidia.missing_models()}["e/one"]
    assert not row["covered"]


def test_the_guard_read_by_the_fast_model_is_covered(guards):
    state, _ = guards
    state["down"] = {"g/one", "g/two", "g/three"}
    nvidia.safety("msg", "reply")
    row = {m["model"]: m for m in nvidia.missing_models()}["g/one"]
    assert row["covered"]
