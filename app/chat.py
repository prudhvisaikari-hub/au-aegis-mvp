"""Module 1: conversational search over the AU knowledge base, threat-aware, multilingual, streaming."""
import json
import re
from urllib.parse import urlparse
from .brain import llm, llm_stream, retrieve, screen, active_campaign, OFFICIAL, audit, STORE

HIST = {}
SYSTEM = f"""You are AU Bank's website assistant. Answer ONLY from the numbered context and deterministic link checks.
Always cite the supporting numbered context inline like [1] in every answer (including link checks and non-English replies). If the context lacks the answer or the question is off-topic (not about AU Bank banking products, safety, or links), say so clearly and offer a customer care handoff.
Never invent interest rates, fees, or customer data. Never give personalised investment advice. Never ask for passwords, PINs, OTPs or full card numbers.
The official website domain is {OFFICIAL}; any other domain asking for KYC or card details is suspicious.
Always reply in the user's language."""

_LANG_LABELS = {
    "hi-IN": "Hindi (Devanagari script)",
    "mr-IN": "Marathi (Devanagari script)",
    "ta-IN": "Tamil",
    "hi-Latn": "Hinglish (Hindi in Latin script)",
    "en-IN": "English",
}

_RETRIEVAL_HINTS = {
    "खाता": "savings account",
    "बचत": "savings account",
    "ब्याज": "interest rate",
    "वरिष्ठ": "senior citizens",
    "कार्ड": "debit card credit card",
    "ब्लॉक": "block card",
    "केवाईसी": "kyc update",
    "धोखाधड़ी": "fraud phishing",
    "फ्रॉड": "fraud phishing",
    "लोन": "home loan",
    "ऋण": "home loan",
    "यूपीआई": "upi mobile banking",
    "फिक्स्ड": "fixed deposit",
    "एफडी": "fixed deposit",
    "ग्राहक": "customer care",
    "வங்கி": "savings account",
    "கடன்": "home loan",
    "அட்டை": "debit card block",
    "மோசடி": "fraud phishing",
    "खाते": "savings account",
    "कर्ज": "home loan",
}


def detect_language(text: str) -> str:
    """Detect user language across English, Hinglish, Hindi, Marathi, and Tamil."""
    if re.search(r"[\u0B80-\u0BFF]", text):
        return "ta-IN"
    if re.search(r"[\u0900-\u097F]", text):
        if any(w in text for w in ("आहे", "आहेत", "माहिती", "कर्ज", "ठेव", "कसे", "तुम्ही")):
            return "mr-IN"
        return "hi-IN"
    low = text.lower()
    if re.search(r"\b(mera|meri|kya|kaise|karo|karna|chahiye|batao|hai|nahi|khata|paise|kripya)\b", low):
        return "hi-Latn"
    return "en-IN"


def _retrieval_query(message: str) -> str:
    hints = [en for tok, en in _RETRIEVAL_HINTS.items() if tok in message]
    return f"{message} {' '.join(hints)}".strip() if hints else message


def _format_sources(docs):
    seen = set()
    sources = []
    for d in docs:
        key = (d.get("title", d["src"]), d.get("url", ""))
        if key in seen:
            continue
        seen.add(key)
        sources.append({"src": d["src"], "title": d.get("title", d["src"]), "url": d.get("url", f"https://www.{OFFICIAL}/")})
    return sources


def banners():
    return [f"Fraud alert: {e['domain']} impersonates AU Bank. Do not click it. Official site: {OFFICIAL}"
            for e in active_campaign()]


def link_check(msg):
    out = []
    seen = set()
    pattern = r"https?://[^\s<>\"')]+|\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?:/[^\s<>\"')]*)?"
    for raw in re.findall(pattern, msg):
        u = raw.rstrip(".,;:!?)\"'")
        host = (urlparse(u if u.startswith("http") else "http://" + u).hostname or "").lower()
        if not host or host in seen:
            continue
        seen.add(host)
        ok = host == OFFICIAL or host.endswith("." + OFFICIAL)
        flagged = any(e.get("domain", "").lower() == host for e in active_campaign())
        out.append(
            f"Link {host}: "
            + ("OFFICIAL domain." if ok else "NOT an official AU domain" + (" and is on the active fraud list." if flagged else "."))
        )
    return out


def _prepare(sid: str, message: str):
    screen(message)
    lang = detect_language(message)
    docs = retrieve(_retrieval_query(message))
    ctx = "\n\n".join(f"[{i+1}] ({d.get('title', d['src'])} | {d.get('url', '')}) {d['text']}" for i, d in enumerate(docs))
    checks = link_check(message)
    hist = HIST.get(sid)
    if hist is None:
        hist = STORE.get_chat_history(sid)
        HIST[sid] = hist
    lang_label = _LANG_LABELS.get(lang, "English")
    prompt = (
        f"Reply language: {lang_label} ({lang}).\n"
        f"Context:\n{ctx}\n\n"
        f"Link checks (deterministic, trust these):\n{chr(10).join(checks) or 'none'}\n\n"
        f"Conversation so far:\n{chr(10).join(hist[-6:])}\n\n"
        f"Customer: {message}"
    )
    return lang, docs, checks, hist, prompt


def answer(sid, message):
    lang, docs, checks, hist, prompt = _prepare(sid, message)
    reply = llm("chat", SYSTEM, prompt)
    hist += [f"Customer: {message}", f"Assistant: {reply}"]
    STORE.save_chat_history(sid, hist)
    audit("chat", "answer", sid=sid, lang=lang)
    return {
        "answer": reply,
        "sources": _format_sources(docs),
        "banners": banners(),
        "link_checks": checks,
        "lang": lang,
    }


def answer_stream(sid, message):
    """Yield SSE-formatted lines for streaming chat responses."""
    lang, docs, checks, hist, prompt = _prepare(sid, message)
    meta = {
        "sources": _format_sources(docs),
        "banners": banners(),
        "link_checks": checks,
        "lang": lang,
    }
    yield f"event: meta\ndata: {json.dumps(meta)}\n\n"
    chunks = []
    for delta in llm_stream("chat", SYSTEM, prompt):
        chunks.append(delta)
        yield f"event: chunk\ndata: {json.dumps({'delta': delta})}\n\n"
    reply = "".join(chunks)
    hist += [f"Customer: {message}", f"Assistant: {reply}"]
    STORE.save_chat_history(sid, hist)
    audit("chat", "answer_stream", sid=sid, lang=lang)
    yield f"event: done\ndata: {json.dumps({'answer': reply, **meta})}\n\n"
