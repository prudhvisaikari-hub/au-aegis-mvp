"""Module 3: multilingual voice agent. Gemini does ASR + intent + reply; credentials and policy stay local."""
import base64
import hashlib
import hmac
import json
import re
import time
import uuid
from fastapi import HTTPException
from .brain import ROOT, llm, audit, active_campaign, screen, mask_pii, STORE
from .chat import answer, detect_language

CUSTOMERS = {
    "9999900001": {
        "name": "Demo Customer",
        "balance": 125000.50,
        "card": "4321",
        "blocked": False,
        "otp": "123456",
        "pin": "1234",
        "secret": "sharma",
    }  # sample demo data only
}
SESS = {}
NEED = {"get_balance": 1, "block_card": 2}
PLAN = """Classify the caller's request. Return JSON {"intent": one of
["info","get_balance","block_card","high_risk_action","handoff","smalltalk"], "lang": "BCP-47 code like en-IN, hi-IN, ta-IN, mr-IN, hi-Latn",
"text": "the caller's words (transcribed if audio)"}.
high_risk_action = transfers, adding beneficiaries, changing limits or mobile number. Hinglish is common."""

PROMPTS = {
    "otp": "Please say the one-time password sent to your registered mobile.",
    "pin": "Thank you. Now please say your 4 digit phone banking PIN.",
    "stepup": "We have an active fraud alert, so for extra security please tell me your mother's maiden name.",
}

_SPOKEN_DIGITS = {
    # English
    "0": "0", "zero": "0", "oh": "0", "o": "0",
    "1": "1", "one": "1", "won": "1",
    "2": "2", "two": "2", "to": "2", "too": "2",
    "3": "3", "three": "3",
    "4": "4", "four": "4", "for": "4",
    "5": "5", "five": "5",
    "6": "6", "six": "6",
    "7": "7", "seven": "7",
    "8": "8", "eight": "8",
    "9": "9", "nine": "9",
    # Hindi (Latin & Devanagari)
    "shunya": "0", "sunya": "0", "शून्य": "0", "जीरो": "0", "०": "0",
    "ek": "1", "एक": "1", "१": "1",
    "do": "2", "दो": "2", "२": "2",
    "teen": "3", "tin": "3", "तीन": "3", "३": "3",
    "char": "4", "chaar": "4", "चार": "4", "४": "4",
    "paanch": "5", "panch": "5", "पांच": "5", "पाँच": "5", "५": "5",
    "chhe": "6", "chhah": "6", "che": "6", "छह": "6", "छः": "6", "छे": "6", "६": "6",
    "saat": "7", "sat": "7", "सात": "7", "७": "7",
    "aath": "8", "ath": "8", "आठ": "8", "८": "8",
    "nau": "9", "no": "9", "नौ": "9", "९": "9",
}
_REPEATERS = {"double": 2, "triple": 3}
_DEVANAGARI_TRANS = str.maketrans("०१२३४५६७८९", "0123456789")


def parse_spoken_digits(text: str) -> str:
    """Extract numeric digits from spoken English/Hindi number words and numerals."""
    normalized = (text or "").translate(_DEVANAGARI_TRANS).lower()
    tokens = re.findall(r"[^\s,.\-?!]+", normalized)
    out = []
    repeat = 1
    for tok in tokens:
        if tok in _REPEATERS:
            repeat = _REPEATERS[tok]
            continue
        if tok in _SPOKEN_DIGITS:
            out.append(_SPOKEN_DIGITS[tok] * repeat)
            repeat = 1
            continue
        digits_only = re.sub(r"\D", "", tok)
        if digits_only:
            out.append(digits_only * repeat)
        repeat = 1
    return "".join(out)


def _mask_mobile(mobile: str) -> str:
    m = re.sub(r"\D", "", mobile or "")
    return f"******{m[-4:]}" if len(m) >= 4 else "******"


def _normalize_mime(mime: str) -> str:
    base = (mime or "audio/webm").split(";")[0].strip().lower()
    aliases = {"audio/x-wav": "audio/wav", "audio/wave": "audio/wav", "audio/x-m4a": "audio/mp4"}
    return aliases.get(base, base or "audio/webm")


def sess(sid, mobile):
    if sid in SESS:
        return SESS[sid]
    saved = STORE.get_voice_session(sid)
    if saved:
        SESS[sid] = saved
        return saved
    s = {
        "mobile": mobile,
        "level": 0,
        "stepup": False,
        "pending": None,
        "awaiting": None,
        "fails": 0,
        "lang": "en-IN",
        "history": [],
        "actions": [],
        "handoff": None,
    }
    SESS[sid] = s
    STORE.save_voice_session(sid, s)
    return s


def reset_session(sid: str):
    SESS.pop(sid, None)
    STORE.delete_voice_session(sid)


def next_step(s):
    i = s["pending"]
    if not i:
        return None
    if s["level"] < 1:
        return "otp"
    if NEED[i] >= 2 and s["level"] < 2:
        return "pin"
    if i == "block_card" and active_campaign() and not s["stepup"]:
        return "stepup"
    return "run"


def run(s, c):
    i, s["pending"], s["awaiting"] = s["pending"], None, None
    s["actions"].append(i)
    audit("voice", "tool", action=i, decision="allow", level=s["level"], stepup=s["stepup"])
    if i == "get_balance":
        return f"Your available balance is rupees {c['balance']:,.2f}."
    c["blocked"] = True
    return f"Done. Your card ending {c['card']} is now blocked."


def advance(s, c):
    st = next_step(s)
    if st == "run":
        return run(s, c)
    s["awaiting"] = st
    return PROMPTS[st]


def _build_summary(s, reason: str):
    intents = [h["intent"] for h in s.get("history", []) if h.get("intent")]
    summary_text = (
        f"Caller ({_mask_mobile(s['mobile'])}) interacted in {s['lang']} across {len(s.get('history', []))} turn(s). "
        f"Intents: {', '.join(intents) or 'none'}. Actions completed: {', '.join(s.get('actions', [])) or 'none'}. "
        f"Auth level reached: L{s['level']}. Step-up active: {bool(active_campaign())}. Reason: {reason}."
    )
    return {
        "ticket_id": f"CRM-{uuid.uuid4().hex[:8].upper()}",
        "sid": next((k for k, v in SESS.items() if v is s), "call"),
        "mobile_masked": _mask_mobile(s["mobile"]),
        "lang": s["lang"],
        "auth_level": s["level"],
        "stepup_completed": s["stepup"],
        "campaign_active": bool(active_campaign()),
        "actions_taken": list(s.get("actions", [])),
        "intents": intents,
        "turns_count": len(s.get("history", [])),
        "handoff_reason": reason,
        "summary": summary_text,
    }


def _persist_call_summary(sid: str, s: dict, reason: str) -> dict:
    payload = _build_summary(s, reason)
    payload["sid"] = sid
    s["handoff"] = payload
    audit("voice", "call_summary", **{k: v for k, v in payload.items() if k != "mobile_masked"}, mobile=payload["mobile_masked"])
    out_dir = ROOT / "outputs"
    out_dir.mkdir(exist_ok=True)
    with open(out_dir / "crm_tickets.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(payload) + "\n")
    return payload


def end_call(sid: str, reason: str = "call_ended") -> dict:
    """Finalize call, generate summary, log to audit and mock CRM ticket file."""
    s = SESS.get(sid) or STORE.get_voice_session(sid)
    if not s:
        raise HTTPException(404, "Call session not found.")
    SESS[sid] = s
    payload = _persist_call_summary(sid, s, reason)
    STORE.save_voice_session(sid, s)
    return payload


def credential(s, c, text, sid="call1"):
    a = s["awaiting"]
    d = parse_spoken_digits(text)
    checks = {
        "otp": d == c["otp"],
        "pin": d == c["pin"],
        "stepup": c["secret"] in (text or "").lower(),
    }
    ok = checks.get(a, False)
    if not ok:
        s["fails"] += 1
        audit("voice", "auth_fail", step=a)
        if s["fails"] >= 2:
            s["awaiting"] = s["pending"] = None
            _persist_call_summary(sid, s, reason="auth_failed_twice")
            return "I could not verify you. Let me transfer you to a human agent."
        return "That did not match. Please try again."
    s["fails"] = 0
    s["level"] = {"otp": 1, "pin": 2}.get(a, s["level"])
    if a == "stepup":
        s["stepup"] = True
    return advance(s, c)


def localize(text, lang):
    if (lang or "en").startswith("en"):
        return text
    return llm("voice", f"Translate to {lang}. Keep numbers and card digits. Output only the translation.", text)


def turn(sid, mobile, text=None, audio=None):
    t0 = time.perf_counter()
    if not text and not audio:
        raise HTTPException(400, "Provide either text or audio for a voice turn.")
    c = CUSTOMERS.get(mobile)
    if not c:
        return {
            "reply": "I could not find that number. Transferring you to an agent.",
            "text": text or "",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
    s = sess(sid, mobile)
    plan = None
    if audio:
        audio_bytes, raw_mime = audio
        norm_audio = (audio_bytes, _normalize_mime(raw_mime))
        if s["awaiting"]:
            asr = llm("voice", 'Transcribe the caller\'s exact words. Return JSON {"text": "transcription"}.', "Transcribe this audio.", as_json=True, audio=norm_audio)
            text = (asr or {}).get("text", "")
        else:
            plan = llm("voice", PLAN, "Transcribe and classify this audio.", as_json=True, audio=norm_audio)
            text = (plan or {}).get("text", "")
    if s["awaiting"] and text:  # credentials are checked locally, never sent for intent analysis
        reply_en = credential(s, c, text, sid=sid)
        reply = localize(reply_en, s["lang"])
        s["history"].append({"role": "caller", "text": "(credential)", "intent": f"auth_{s['awaiting'] or 'done'}"})
        s["history"].append({"role": "agent", "text": mask_pii(reply)})
        res = {
            "reply": reply,
            "text": "(credential)",
            "level": s["level"],
            "lang": s["lang"],
            "campaign_active": bool(active_campaign()),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
        if s.get("handoff"):
            res["handoff"] = s["handoff"]
        STORE.save_voice_session(sid, s)
        return res
    if not audio:
        screen(text)
        plan = llm("voice", PLAN, text, as_json=True)
    detected_lang = (plan or {}).get("lang") or detect_language(text or "")
    s["lang"] = detected_lang
    intent = (plan or {}).get("intent", "info")
    handoff_payload = None
    if intent in NEED:
        s["pending"] = intent
        en = advance(s, c)
    elif intent == "high_risk_action":
        audit("voice", "tool", action="high_risk_action", decision="deny")
        en = "For your safety I cannot do that on a call. I can connect you to an agent or you can use the app."
    elif intent == "handoff":
        en = "Connecting you to a human agent with a summary of this call."
        handoff_payload = _persist_call_summary(sid, s, reason="caller_requested_handoff")
    elif intent == "smalltalk":
        en = "Hello, this is AU Bank's assistant. How can I help you today?"
    else:
        en = answer(sid, text)["answer"]
    reply = localize(en, s["lang"]) if intent != "info" else en
    s["history"].append({"role": "caller", "text": mask_pii(text or ""), "intent": intent})
    s["history"].append({"role": "agent", "text": mask_pii(reply)})
    res = {
        "reply": reply,
        "text": mask_pii(text or ""),
        "lang": s["lang"],
        "intent": intent,
        "level": s["level"],
        "campaign_active": bool(active_campaign()),
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }
    if handoff_payload:
        res["handoff"] = handoff_payload
    STORE.save_voice_session(sid, s)
    return res


def telephony_turn(provider: str, call_sid: str, caller: str, speech_text: str = "", digits: str = "") -> dict:
    """Adapter stub for Twilio/Exotel webhooks mapping provider fields into voice.turn().

    No real provider credentials are used; suitable for local webhook testing or wiring
    behind a verified Twilio/Exotel webhook signature middleware in production.
    """
    mobile = re.sub(r"\D", "", caller or "")[-10:] or "9999900001"
    utterance = (digits or speech_text or "").strip()
    if not utterance:
        return {
            "provider": provider,
            "call_sid": call_sid,
            "reply": "Welcome to AU Bank phone banking. How can I help you today?",
            "lang": "en-IN",
            "level": 0,
            "handoff": None,
        }
    out = turn(call_sid, mobile, text=utterance)
    return {"provider": provider, "call_sid": call_sid, **out}


def compute_twilio_signature(url: str, params: dict, auth_token: str) -> str:
    """Compute standard Twilio X-Twilio-Signature (Base64 HMAC-SHA1 over URL + sorted key/value pairs)."""
    payload = url + "".join(f"{k}{params[k]}" for k in sorted(params.keys()))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_twilio_signature(url: str, params: dict, signature: str, auth_token: str) -> bool:
    """Verify X-Twilio-Signature using constant-time comparison."""
    if not signature or not auth_token:
        return False
    expected = compute_twilio_signature(url, params, auth_token)
    return hmac.compare_digest(signature.strip(), expected)
