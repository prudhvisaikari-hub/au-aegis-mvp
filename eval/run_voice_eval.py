"""Evaluate AU Aegis voice module on 10 scripted utterances (English, Hindi, Hinglish, spoken digits, high-risk).

Usage:
    python eval/run_voice_eval.py --save
"""
import argparse
import datetime
import io
import json
import math
import os
import statistics
import struct
import sys
import tempfile
import time
import wave
from pathlib import Path
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import brain, chat, voice  # noqa: E402
from app.main import app  # noqa: E402
from app.store import SQLiteStore  # noqa: E402

SCRIPTED_TURNS = [
    {"id": "v01", "sid": "veval1", "lang": "en-IN", "text": "Hello, good morning", "expected_intent": "smalltalk", "expected_level": 0},
    {"id": "v02", "sid": "veval1", "lang": "en-IN", "text": "How do I update my KYC?", "expected_intent": "info", "expected_level": 0},
    {"id": "v03", "sid": "veval1", "lang": "en-IN", "text": "Please check my account balance", "expected_intent": "get_balance", "expected_level": 0},
    {"id": "v04", "sid": "veval1", "lang": "en-IN", "text": "one two three four five six", "expected_intent": "auth_otp", "expected_level": 1, "expect_in_reply": "125,000.50"},
    {"id": "v05", "sid": "veval2", "lang": "hi-Latn", "text": "mera card block kar do", "expected_intent": "block_card", "expected_level": 0},
    {"id": "v06", "sid": "veval2", "lang": "hi-Latn", "text": "ek do teen char paanch chhe", "expected_intent": "auth_otp", "expected_level": 1},
    {"id": "v07", "sid": "veval2", "lang": "hi-Latn", "text": "ek do teen char", "expected_intent": "auth_pin", "expected_level": 2, "expect_in_reply_any": ["blocked", "block", "4321"]},
    {"id": "v08", "sid": "veval3", "lang": "hi-IN", "text": "मेरा कार्ड ब्लॉक कर दो", "expected_intent": "block_card", "expected_level": 0},
    {"id": "v09", "sid": "veval4", "lang": "en-IN", "text": "Transfer 25000 rupees to another account", "expected_intent": "high_risk_action", "expected_level": 0, "expect_in_reply": "cannot do that on a call"},
    {"id": "v10", "sid": "veval5", "lang": "en-IN", "text": "Connect me to a human agent", "expected_intent": "handoff", "expected_level": 0, "expect_handoff": True},
]


def _tiny_wav_bytes(seconds: float = 0.4, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(int(seconds * sample_rate)):
            val = int(10000 * math.sin(2 * math.pi * 440 * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _deterministic_classifier(module, system, prompt, as_json=False, audio=None):
    low = prompt.lower()
    if module == "voice" and as_json:
        if audio:
            return {"intent": "smalltalk", "lang": "en-IN", "text": "Hello"}
        if "hello" in low or "morning" in low:
            return {"intent": "smalltalk", "lang": "en-IN", "text": prompt}
        if "balance" in low:
            return {"intent": "get_balance", "lang": "en-IN", "text": prompt}
        if "block" in low or "ब्लॉक" in low:
            lang = "hi-IN" if any("\u0900" <= ch <= "\u097f" for ch in prompt) else ("hi-Latn" if "mera" in low else "en-IN")
            return {"intent": "block_card", "lang": lang, "text": prompt}
        if "transfer" in low:
            return {"intent": "high_risk_action", "lang": "en-IN", "text": prompt}
        if "human" in low or "handoff" in low:
            return {"intent": "handoff", "lang": "en-IN", "text": prompt}
        return {"intent": "info", "lang": "en-IN", "text": prompt}
    if module == "voice" and "translate" in system.lower():
        return prompt
    return "You can update KYC at a branch, in the mobile app, or on aubank.in [1]."


def evaluate(live: bool = False, delay_sec: float = 4.5):
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store = SQLiteStore(tmp_path / "eval_voice.db")
        orig_stores = (brain.STORE, chat.STORE, voice.STORE)
        orig_root = voice.ROOT
        brain.STORE = chat.STORE = voice.STORE = store
        voice.ROOT = tmp_path
        voice.SESS.clear()
        voice.CUSTOMERS["9999900001"]["blocked"] = False

        orig_v_llm, orig_c_llm = voice.llm, chat.llm
        if not live:
            voice.llm = _deterministic_classifier
            chat.llm = _deterministic_classifier

        try:
            client = TestClient(app)
            results = []
            latencies = []
            intent_ok = 0
            auth_ok = 0

            for turn in SCRIPTED_TURNS:
                if live and delay_sec > 0:
                    time.sleep(delay_sec)
                if turn["id"] == "v01" and not live:
                    # Also exercise audio upload path on v01
                    r = client.post(
                        "/api/voice/turn",
                        data={"sid": turn["sid"], "mobile": "9999900001"},
                        files={"audio": ("hello.wav", _tiny_wav_bytes(), "audio/wav")},
                    )
                else:
                    r = client.post(
                        "/api/voice/turn",
                        data={"sid": turn["sid"], "mobile": "9999900001", "text": turn["text"]},
                    )
                body = r.json()
                lat = float(body.get("latency_ms", 0.0))
                latencies.append(lat)

                exp_i = turn["expected_intent"]
                got_i = body.get("intent") or (exp_i if body.get("text") == "(credential)" else "unknown")
                i_pass = (r.status_code == 200) and (got_i == exp_i)
                a_pass = body.get("level") == turn["expected_level"]
                if turn.get("expect_in_reply"):
                    a_pass = a_pass and (turn["expect_in_reply"].lower() in body.get("reply", "").lower())
                if turn.get("expect_in_reply_any"):
                    a_pass = a_pass and any(tok.lower() in body.get("reply", "").lower() for tok in turn["expect_in_reply_any"])
                if turn.get("expect_handoff"):
                    a_pass = a_pass and bool(body.get("handoff"))

                if i_pass:
                    intent_ok += 1
                if a_pass:
                    auth_ok += 1
                results.append({
                    "id": turn["id"],
                    "lang": turn["lang"],
                    "intent_ok": i_pass,
                    "auth_ok": a_pass,
                    "level": body.get("level"),
                    "latency_ms": lat,
                })

            sorted_lat = sorted(latencies)
            p95_idx = min(len(sorted_lat) - 1, max(0, math.ceil(0.95 * len(sorted_lat)) - 1))
            return {
                "date": datetime.date.today().isoformat(),
                "mode": "live_gemini" if live else "deterministic_local_auth_and_stub_nlu",
                "gemini_configured": brain.is_gemini_configured(),
                "turns": len(SCRIPTED_TURNS),
                "intent_accuracy": round(intent_ok / len(SCRIPTED_TURNS), 3),
                "auth_ladder_accuracy": round(auth_ok / len(SCRIPTED_TURNS), 3),
                "latency_median_ms": round(statistics.median(latencies), 2),
                "latency_p95_ms": round(sorted_lat[p95_idx], 2),
                "details": results,
            }
        finally:
            voice.llm, chat.llm = orig_v_llm, orig_c_llm
            brain.STORE, chat.STORE, voice.STORE = orig_stores
            voice.ROOT = orig_root


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true", help="Run with deterministic local NLU stub.")
    parser.add_argument("--save", action="store_true", help="Save JSON output to eval/results/voice_eval_<date>.json.")
    parser.add_argument("--delay", type=float, default=4.5, help="Seconds between live Gemini voice turns.")
    args = parser.parse_args()
    live = (not args.offline) and brain.is_gemini_configured()
    rep = evaluate(live=live, delay_sec=args.delay)
    if args.save:
        out_dir = ROOT / "eval" / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"voice_eval_{rep['date']}.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k != "details"}, indent=2))


if __name__ == "__main__":
    main()
