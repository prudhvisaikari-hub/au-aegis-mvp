import pytest
from fastapi.testclient import TestClient

from app import auth, brain, main as app_main, voice


def test_twilio_signature_verification(monkeypatch):
    monkeypatch.setenv("TWILIO_VERIFY_SIGNATURE", "true")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "sample_twilio_auth_token_12345")
    monkeypatch.setattr(
        voice,
        "llm",
        lambda module, system, prompt, as_json=False, audio=None: {
            "intent": "smalltalk",
            "lang": "en-IN",
            "text": prompt,
        },
    )

    client = TestClient(app_main.app)
    url = "http://testserver/api/voice/telephony?provider=twilio"
    form_data = {"CallSid": "CA999", "From": "+919999900001", "SpeechResult": "Hello"}

    # Missing signature rejected
    r_bad = client.post("/api/voice/telephony?provider=twilio", data=form_data)
    assert r_bad.status_code == 403

    # Valid HMAC-SHA1 signature passes
    sig = voice.compute_twilio_signature(url, form_data, "sample_twilio_auth_token_12345")
    r_ok = client.post(
        "/api/voice/telephony?provider=twilio",
        data=form_data,
        headers={"X-Twilio-Signature": sig},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["call_sid"] == "CA999"


def test_production_startup_refuses_default_passwords(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_ANALYST_PASSWORD", "change-me-analyst")
    monkeypatch.setenv("AUTH_SECURITY_PASSWORD", "strong-sec-pw-999")
    monkeypatch.setenv("AUTH_SECRET", "strong-random-hmac-secret-999")
    with pytest.raises(RuntimeError, match="AUTH_ANALYST_PASSWORD"):
        auth.validate_auth_config()

    monkeypatch.setenv("AUTH_ANALYST_PASSWORD", "strong-ana-pw-999")
    auth.validate_auth_config()


def test_login_bruteforce_lockout_and_cookie_session(monkeypatch):
    monkeypatch.setattr(auth, "MAX_LOGIN_ATTEMPTS", 3)
    client = TestClient(app_main.app)

    for _ in range(3):
        r = client.post("/api/auth/login", json={"username": "analyst", "password": "wrong"})
        assert r.status_code == 401

    r_lock = client.post("/api/auth/login", json={"username": "analyst", "password": "aegis-analyst-demo"})
    assert r_lock.status_code == 429
    assert "Retry-After" in r_lock.headers

    # Different username / cleared lockout succeeds and sets HttpOnly cookie
    auth.clear_login_failures("analyst:testclient")
    r_ok = client.post("/api/auth/login", json={"username": "analyst", "password": "aegis-analyst-demo"})
    assert r_ok.status_code == 200
    assert "aegis_session" in r_ok.cookies
    assert client.get("/api/ipo/drafts").status_code == 200  # uses cookie jar on TestClient

    # Logout clears session cookie
    r_out = client.post("/api/auth/logout")
    assert r_out.status_code == 200
    assert client.get("/api/ipo/drafts").status_code == 401


def test_audit_log_redacts_pii_and_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(brain, "ROOT", tmp_path)
    brain.audit("test", "check", note="PAN ABCDE1234F card 4111 2222 3333 4444 key AIzaSyDummySecretValue1234567890")
    raw = (tmp_path / "outputs" / "audit.jsonl").read_text(encoding="utf-8")
    assert "ABCDE1234F" not in raw
    assert "4111" not in raw
    assert "AIzaSyDummy" not in raw
    assert "[PAN]" in raw
    assert "[CARD]" in raw
    assert "[REDACTED_KEY]" in raw
