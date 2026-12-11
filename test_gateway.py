"""Routing and fallback tests. No network: the provider call is replaced with fakes."""

import pytest

import gateway_app as gw


class FakeResp(dict):
    def __init__(self, text):
        super().__init__(choices=[{"message": {"content": text}}])
        self.usage = None


@pytest.fixture
def calls(monkeypatch):
    """Record which models were called; models listed in `failing` raise."""
    seen = {"models": [], "failing": set()}

    def fake_complete(model, prompt, max_tokens=1024):
        seen["models"].append(model)
        if model in seen["failing"]:
            raise TimeoutError(f"{model} timed out")
        return FakeResp(f"answer from {model}")

    monkeypatch.setattr(gw, "_complete", fake_complete)
    monkeypatch.setattr(gw, "_cost", lambda resp, model="": 0.0)
    return seen


def test_easy_task_uses_easy_model(calls):
    result = gw.route("easy", "Reply with one word: great")
    assert calls["models"] == [gw.EASY_MODEL]
    assert result.model == gw.EASY_MODEL and not result.fell_back


def test_hard_task_uses_hard_model(calls):
    result = gw.route("hard", "Explain the bug")
    assert calls["models"] == [gw.HARD_MODEL]
    assert result.model == gw.HARD_MODEL


def test_primary_failure_falls_back_once(calls):
    calls["failing"].add(gw.HARD_MODEL)
    result = gw.route("hard", "Explain the bug")
    assert calls["models"] == [gw.HARD_MODEL, gw.FALLBACK_MODEL]
    assert result.model == gw.FALLBACK_MODEL and result.fell_back
    assert "timed out" in result.errors[0]


def test_fallback_failure_does_not_loop(calls):
    calls["failing"].update({gw.HARD_MODEL, gw.FALLBACK_MODEL})
    with pytest.raises(RuntimeError, match="all models failed"):
        gw.route("hard", "Explain the bug")
    assert calls["models"] == [gw.HARD_MODEL, gw.FALLBACK_MODEL]


def test_primary_equal_to_fallback_is_tried_once(calls, monkeypatch):
    monkeypatch.setattr(gw, "FALLBACK_MODEL", gw.EASY_MODEL)
    calls["failing"].add(gw.EASY_MODEL)
    with pytest.raises(RuntimeError):
        gw.call_model(gw.EASY_MODEL, "x")
    assert calls["models"] == [gw.EASY_MODEL]


def test_unknown_task_is_an_error(calls):
    with pytest.raises(ValueError, match="unknown task"):
        gw.route("medium", "x")
    assert calls["models"] == []
