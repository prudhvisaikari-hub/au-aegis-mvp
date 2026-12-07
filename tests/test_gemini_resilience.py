from types import SimpleNamespace
import pytest
from fastapi import HTTPException

from app import brain


def test_gemini_retry_on_rate_limit_then_success(monkeypatch):
    calls = {"n": 0}
    monkeypatch.setenv("GEMINI_API_KEY", "test-dummy-key")
    monkeypatch.setattr(brain, "GEMINI_RETRY_BASE_SEC", 0.001)
    monkeypatch.setattr(brain, "_client", None)

    class FakeModels:
        def generate_content(self, **kwargs):
            calls["n"] += 1
            if calls["n"] < 3:
                err = RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
                err.code = 429
                raise err
            return SimpleNamespace(text="Recovered answer")

    monkeypatch.setattr(brain, "client", lambda: SimpleNamespace(models=FakeModels()))
    out = brain.llm("chat", "sys", "hello")
    assert out == "Recovered answer"
    assert calls["n"] == 3
    assert any(a["event"] == "llm_call" and "latency" in a for a in brain.AUDIT)


def test_gemini_invalid_key_fails_fast_with_clear_message(monkeypatch):
    calls = {"n": 0}
    monkeypatch.setenv("GEMINI_API_KEY", "bad-dummy-key")
    monkeypatch.setattr(brain, "GEMINI_RETRY_BASE_SEC", 0.001)

    class FakeModels:
        def generate_content(self, **kwargs):
            calls["n"] += 1
            err = RuntimeError("401 API_KEY_INVALID bad-dummy-key")
            err.code = 401
            raise err

    monkeypatch.setattr(brain, "client", lambda: SimpleNamespace(models=FakeModels()))
    with pytest.raises(HTTPException) as exc:
        brain.llm("chat", "sys", "hello")
    assert exc.value.status_code == 503
    assert "invalid or unauthorized" in exc.value.detail.lower()
    assert "bad-dummy-key" not in exc.value.detail
    assert calls["n"] == 1  # non-retryable auth failure


def test_gemini_timeout_exhausted_returns_504(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-dummy-key")
    monkeypatch.setattr(brain, "GEMINI_RETRY_BASE_SEC", 0.001)
    monkeypatch.setattr(brain, "GEMINI_MAX_RETRIES", 2)

    class FakeModels:
        def generate_content(self, **kwargs):
            raise TimeoutError("Request timed out")

    monkeypatch.setattr(brain, "client", lambda: SimpleNamespace(models=FakeModels()))
    with pytest.raises(HTTPException) as exc:
        brain.llm("chat", "sys", "hello")
    assert exc.value.status_code == 504
    assert "timed out" in exc.value.detail.lower()
