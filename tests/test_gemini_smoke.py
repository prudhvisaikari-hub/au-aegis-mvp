import io
import math
import os
import struct
import wave
import pytest

from app import brain

pytestmark = pytest.mark.skipif(
    not (os.getenv("GEMINI_API_KEY") or "").strip(),
    reason="GEMINI_API_KEY is not set; skipping live Gemini integration smoke test.",
)


def _tiny_wav_bytes(seconds: float = 0.5, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(int(seconds * sample_rate)):
            val = int(12000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def test_gemini_chat_smoke():
    out = brain.llm("smoke", "Reply concisely.", "Say hello in three words.")
    assert isinstance(out, str) and len(out.strip()) > 0


def test_gemini_embeddings_smoke():
    vecs = brain._embed(["AU Bank savings account", "debit card block"])
    assert vecs.shape[0] == 2
    assert vecs.shape[1] > 100


def test_gemini_json_extraction_smoke():
    res = brain.llm(
        "smoke",
        "Extract fields into JSON.",
        'Return JSON {"company": "Acme", "year": 2025}',
        as_json=True,
    )
    assert isinstance(res, dict)
    assert res.get("company") == "Acme"


def test_gemini_audio_input_smoke():
    wav = _tiny_wav_bytes()
    res = brain.llm(
        "smoke",
        'Describe or transcribe this audio as JSON {"text": str, "has_speech": bool}.',
        "Listen to the audio.",
        as_json=True,
        audio=(wav, "audio/wav"),
    )
    assert isinstance(res, dict)

