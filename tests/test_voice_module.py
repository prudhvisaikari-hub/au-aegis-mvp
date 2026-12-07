import json
from fastapi.testclient import TestClient

from app import brain, voice
from app.main import app


def test_parse_spoken_digits_english_and_hindi():
    assert voice.parse_spoken_digits("one two three four five six") == "123456"
    assert voice.parse_spoken_digits("mera otp ek do teen char paanch chhe hai") == "123456"
    assert voice.parse_spoken_digits("एक दो तीन चार") == "1234"
    assert voice.parse_spoken_digits("double one two three") == "1123"
    assert voice.parse_spoken_digits("triple zero nine") == "0009"


def test_voice_audio_webm_ogg_and_spoken_otp(monkeypatch):
    seen_calls = []

    def fake_llm(module, system, prompt, as_json=False, audio=None):
        seen_calls.append({"system": system, "audio": audio})
        if audio:
            mime = audio[1]
            assert mime in ("audio/webm", "audio/ogg")
            if "exact words" in system:
                return {"text": "ek do teen char paanch chhe"}
            return {"intent": "get_balance", "lang": "hi-IN", "text": "mera balance batao"}
        return "आपका बैलेंस 125,000.50 रुपये है।"

    monkeypatch.setattr(voice, "llm", fake_llm)
    client = TestClient(app)

    r1 = client.post(
        "/api/voice/turn",
        data={"sid": "aud1", "mobile": "9999900001"},
        files={"audio": ("clip.webm", b"OggS_fake_audio", "audio/webm;codecs=opus")},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["lang"] == "hi-IN"
    assert "latency_ms" in d1 and d1["latency_ms"] >= 0

    # Turn 2: spoken Hindi OTP via ogg audio -> uses ASR-only prompt, verified locally!
    r2 = client.post(
        "/api/voice/turn",
        data={"sid": "aud1", "mobile": "9999900001"},
        files={"audio": ("otp.ogg", b"OggS_fake_otp", "audio/ogg;codecs=opus")},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["level"] == 1
    assert d2["text"] == "(credential)"
    assert "125,000.50" in d2["reply"]
    # Ensure credential text was never sent back into LLM prompt
    assert all("ek do teen" not in c.get("system", "") for c in seen_calls)


def test_voice_telephony_adapter_and_call_summary(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setattr(
        voice,
        "llm",
        lambda module, system, prompt, as_json=False, audio=None: {
            "intent": "get_balance",
            "lang": "en-IN",
            "text": prompt,
        },
    )
    client = TestClient(app)

    # Twilio-style form webhook
    r1 = client.post(
        "/api/voice/telephony?provider=twilio&format=twiml",
        data={"CallSid": "CA123", "From": "+919999900001", "SpeechResult": "check balance"},
    )
    assert r1.status_code == 200
    assert "<Response><Say" in r1.text
    assert "one-time password" in r1.text.lower()

    # End call summary & mock CRM ticket file
    r_end = client.post("/api/voice/end", data={"sid": "CA123", "reason": "demo_complete"})
    assert r_end.status_code == 200
    summary = r_end.json()
    assert summary["ticket_id"].startswith("CRM-")
    assert summary["mobile_masked"] == "******0001"
    crm_file = tmp_path / "outputs" / "crm_tickets.jsonl"
    assert crm_file.exists()
    rec = json.loads(crm_file.read_text(encoding="utf-8").strip())
    assert rec["ticket_id"] == summary["ticket_id"]
    assert any(a["event"] == "call_summary" for a in brain.AUDIT)
