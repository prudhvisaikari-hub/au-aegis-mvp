"""AU Brain: Gemini gateway, guardrails, RAG, audit log and event bus shared by all modules."""
import hashlib, os, re, json, time, math
from pathlib import Path
import numpy as np
from dotenv import load_dotenv
from fastapi import HTTPException
from .logging_cfg import logger, redact_sensitive
from .store import create_store

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
STORE = create_store(ROOT)
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
EMB = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
OFFICIAL = os.getenv("OFFICIAL_DOMAIN", "aubank.in")
GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "30000"))
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3"))
GEMINI_RETRY_BASE_SEC = float(os.getenv("GEMINI_RETRY_BASE_SEC", "0.5"))
_client = None


def _model() -> str:
    return os.getenv("GEMINI_MODEL", MODEL)


def _embed_model() -> str:
    return os.getenv("GEMINI_EMBED_MODEL", EMB)


def is_gemini_configured() -> bool:
    """Return True if GEMINI_API_KEY is present and non-empty without exposing the value."""
    return bool((os.getenv("GEMINI_API_KEY") or "").strip())


def client():
    global _client
    key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        raise HTTPException(503, "GEMINI_API_KEY is not set. Add it to .env and restart.")
    if _client is None:
        from google import genai
        from google.genai import types
        _client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
    return _client

# ---------- guardrails ----------
PII = [(re.compile(r"\b(?:\d[ -]?){13,16}\b"), "[CARD]"),
       (re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"), "[AADHAAR]"),
       (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]")]
INJECT = re.compile(r"(ignore (all |any )?(previous|prior|above) (instructions|rules)|reveal (your )?(system )?prompt|you are now|disregard .* instructions)", re.I)

def mask_pii(t: str) -> str:
    for rx, tag in PII:
        t = rx.sub(tag, t)
    return t

def screen(t: str):
    if INJECT.search(t):
        raise HTTPException(400, "Request blocked by prompt-injection guardrail.")

# ---------- audit + events ----------
AUDIT, EVENTS = [], []


def _sanitize_value(v):
    if isinstance(v, str):
        return redact_sensitive(mask_pii(v))
    if isinstance(v, dict):
        return {k: _sanitize_value(val) for k, val in v.items()}
    if isinstance(v, list):
        return [_sanitize_value(item) for item in v]
    return v


def audit(module, event, **kw):
    safe_kw = _sanitize_value(kw)
    rec = STORE.append_audit(module, event, safe_kw)
    AUDIT.append(rec)
    (ROOT / "outputs").mkdir(exist_ok=True)
    with open(ROOT / "outputs" / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    logger.info(f"audit:{module}:{event}", extra={"module_name": module, "event": event})

def publish(topic, payload):
    safe_payload = _sanitize_value(payload)
    rec = STORE.append_event(topic, safe_payload)
    EVENTS.append(rec)
    audit("bus", topic, **safe_payload)

def recent_events(limit=30):
    return STORE.recent_events(limit=limit)

def audit_count():
    return STORE.audit_count()

def active_campaign(hours=24):
    return STORE.active_campaigns(hours=hours)

# ---------- LLM ----------
def _demo_fallback_llm(module: str, system: str, prompt: str, as_json: bool = False):
    """Deterministic local fallback ONLY when AEGIS_DEMO_FALLBACK=1 and GEMINI_API_KEY is unset."""
    low = prompt.lower()
    if module == "voice" and as_json:
        if "block" in low or "ब्लॉक" in low:
            return {"intent": "block_card", "lang": "hi-Latn" if "mera" in low else "en-IN", "text": prompt}
        if "balance" in low:
            return {"intent": "get_balance", "lang": "en-IN", "text": prompt}
        if "transfer" in low:
            return {"intent": "high_risk_action", "lang": "en-IN", "text": prompt}
        return {"intent": "info", "lang": "en-IN", "text": prompt}
    if module == "voice" and "translate" in system.lower():
        return prompt
    if module == "ipo" and as_json:
        if "price_band_low" in prompt:
            return {
                "company": "Apex Digital Payments Ltd (Synthetic Sample)",
                "business_summary": "Provides merchant UPI acquiring and SME settlement infrastructure (synthetic sample).",
                "price_band_low": 190, "price_band_high": 200, "issue_size_cr": 800,
                "fresh_issue_cr": 500, "ofs_cr": 300, "shares_post_issue_cr": 10.0, "net_debt_cr": 60,
                "source_pages": {"company": 1, "business_summary": 1, "price_band": 1, "issue_size_cr": 1, "shares_post_issue_cr": 1, "net_debt_cr": 1},
            }
        if "financials" in prompt:
            return {
                "unit_note": "INR crore",
                "financials": [
                    {"year": "FY23", "revenue_cr": 420.0, "ebitda_cr": 84.0, "pat_cr": 48.0, "source_page": 3},
                    {"year": "FY24", "revenue_cr": 580.0, "ebitda_cr": 128.0, "pat_cr": 78.0, "source_page": 3},
                    {"year": "FY25", "revenue_cr": 760.0, "ebitda_cr": 182.0, "pat_cr": 115.0, "source_page": 3},
                ],
            }
        if "promoters" in prompt:
            return {"promoters": [{"name": "Ananya Rao (Synthetic)", "role": "MD & CEO", "pre_issue_pct": 42.5, "source_page": 2}]}
        if "risks" in prompt:
            return {"risks": [
                {"risk": "RBI payment aggregator regulatory changes", "category": "Regulatory", "source_page": 4},
                {"risk": "Third-party switch dependency and phishing impersonation", "category": "Cyber", "source_page": 4},
            ]}
    if module == "ipo":
        return (
            "Executive Summary: Apex Digital Payments Ltd (Synthetic Sample) operates merchant UPI acquiring [p.1].\n"
            "Financials: Revenue grew from INR 420 cr (FY23) to INR 760 cr (FY25) with PAT of INR 115 cr [p.3].\n"
            "Valuation: At the upper band of INR 200, post-issue P/E is 17.4x vs peer P/E 25x [p.1, p.3].\n"
            "Key Risks: Regulatory changes, merchant concentration, and cyber/third-party phishing exposure [p.4]."
        )
    if "not an official au domain" in low:
        return "Warning: The domain you asked about is NOT an official AU Bank domain. Do not click it or enter OTP/PIN/KYC details. Official site: aubank.in [1]."
    if "official domain" in low:
        return "Yes, that link belongs to the official aubank.in domain [1]."
    return "Based on AU Bank sample KB [1], never share your OTP, PIN, or card details via unknown links. Contact official customer care if needed."


def _classify_gemini_error(exc: Exception) -> tuple[bool, HTTPException]:
    """Return (is_retryable, sanitized_http_exception) for Gemini API failures."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = redact_sensitive(str(exc)).lower()
    if code in (401, 403) or "api key not valid" in msg or "api_key_invalid" in msg or "permission_denied" in msg:
        return False, HTTPException(503, "Gemini API key is invalid or unauthorized. Check GEMINI_API_KEY in .env.")
    if code == 429 or "resource_exhausted" in msg or "quota" in msg or "rate limit" in msg:
        return True, HTTPException(503, "Gemini API quota or rate limit exceeded. Please try again shortly.")
    if code in (500, 502, 503, 504) or isinstance(exc, (TimeoutError, ConnectionError)) or "timed out" in msg or "timeout" in msg:
        return True, HTTPException(504, "Gemini API request timed out or is temporarily unavailable. Please retry.")
    return False, HTTPException(502, f"Gemini API call failed ({type(exc).__name__}).")


def _with_gemini_retry(op_name: str, fn):
    """Execute a Gemini SDK operation with exponential backoff on rate limits and transient errors."""
    attempts = max(1, GEMINI_MAX_RETRIES)
    last_http = None
    for attempt in range(attempts):
        try:
            return fn()
        except HTTPException:
            raise
        except Exception as exc:
            retryable, http_exc = _classify_gemini_error(exc)
            last_http = http_exc
            if not retryable or attempt >= attempts - 1:
                logger.warning(f"Gemini {op_name} failed: {http_exc.detail}")
                raise http_exc from exc
            delay = GEMINI_RETRY_BASE_SEC * (2 ** attempt)
            if http_exc.status_code == 503 and "quota" in http_exc.detail.lower() and GEMINI_RETRY_BASE_SEC >= 0.1:
                m_retry = re.search(r"retry in (\d+(?:\.\d+)?)s", str(exc), re.I)
                if m_retry:
                    delay = min(65.0, float(m_retry.group(1)) + 1.0)
            logger.info(f"Retrying Gemini {op_name} in {delay:.2f}s (attempt {attempt + 1}/{attempts})")
            time.sleep(delay)
    raise last_http or HTTPException(503, "Gemini API unavailable.")


def llm(module, system, prompt, as_json=False, audio=None):
    if not is_gemini_configured() and os.getenv("AEGIS_DEMO_FALLBACK") == "1":
        audit(module, "llm_demo_fallback", latency=0.0)
        return _demo_fallback_llm(module, system, mask_pii(prompt), as_json=as_json)
    from google.genai import types
    parts = [types.Part.from_text(text=mask_pii(prompt))]
    if audio:
        parts.insert(0, types.Part.from_bytes(data=audio[0], mime_type=audio[1]))
    cfg = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json" if as_json else None,
        http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS),
    )
    t0 = time.time()
    r = _with_gemini_retry("generate_content", lambda: client().models.generate_content(model=_model(), contents=parts, config=cfg))
    audit(module, "llm_call", latency=round(time.time() - t0, 2), model=_model())
    txt = r.text or ""
    if as_json:
        try:
            return json.loads(txt)
        except Exception:
            m = re.search(r"\{.*\}|\[.*\]", txt, re.S)
            return json.loads(m.group(0)) if m else {}
    return txt


def llm_stream(module, system, prompt):
    """Yield text deltas from Gemini streaming API with PII masking applied."""
    if not is_gemini_configured() and os.getenv("AEGIS_DEMO_FALLBACK") == "1":
        txt = _demo_fallback_llm(module, system, mask_pii(prompt), as_json=False)
        for word in txt.split(" "):
            yield word + " "
        audit(module, "llm_stream_demo_fallback", latency=0.0)
        return
    from google.genai import types
    parts = [types.Part.from_text(text=mask_pii(prompt))]
    cfg = types.GenerateContentConfig(
        system_instruction=system,
        http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS),
    )
    t0 = time.time()
    stream = _with_gemini_retry(
        "generate_content_stream",
        lambda: client().models.generate_content_stream(model=_model(), contents=parts, config=cfg),
    )
    try:
        for chunk in stream:
            delta = getattr(chunk, "text", None) or ""
            if delta:
                yield delta
    except Exception as exc:
        _, http_exc = _classify_gemini_error(exc)
        raise http_exc from exc
    audit(module, "llm_stream", latency=round(time.time() - t0, 2), model=_model())


# ---------- RAG ----------
_chunks, _vecs, _kb_hash = [], None, None
CHUNK_CHARS = 650
CHUNK_OVERLAP = 120


def reload_kb():
    """Clear in-memory KB chunks and cached vectors so KB reloads on next query."""
    global _chunks, _vecs, _kb_hash
    _chunks, _vecs, _kb_hash = [], None, None


def _split_with_overlap(heading: str, body: str, max_chars: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP):
    full = f"{heading}\n{body}".strip() if heading else body.strip()
    if len(full) <= max_chars:
        return [full] if len(full) > 30 else []
    words = body.split()
    prefix = f"{heading}\n" if heading else ""
    budget = max(120, max_chars - len(prefix))
    chunks = []
    idx = 0
    while idx < len(words):
        cur, cur_len = [], 0
        j = idx
        while j < len(words) and (cur_len + len(words[j]) + 1 <= budget or not cur):
            cur.append(words[j])
            cur_len += len(words[j]) + 1
            j += 1
        chunks.append(f"{prefix}{' '.join(cur)}".strip())
        if j >= len(words):
            break
        # Step back by ~overlap chars worth of words
        back_chars, back_n = 0, 0
        while back_n < len(cur) - 1 and back_chars < overlap:
            back_n += 1
            back_chars += len(cur[-back_n]) + 1
        idx = max(idx + 1, j - back_n)
    return chunks


def _parse_kb_file(f: Path):
    raw = f.read_text(encoding="utf-8", errors="ignore")
    url = f"https://www.{OFFICIAL}/"
    doc_title = f.stem.replace("_", " ").title()
    body_lines = []
    for line in raw.splitlines():
        m_src = re.match(r"^#\s*Source:\s*(https?://\S+)", line.strip(), re.I)
        if m_src:
            url = m_src.group(1).strip()
            continue
        if line.startswith("# ") and doc_title == f.stem.replace("_", " ").title():
            doc_title = line[2:].strip()
            continue
        body_lines.append(line)
    text = "\n".join(body_lines).strip()
    sections = re.split(r"\n(?=#{2,3}\s+)", text)
    out = []
    for sec in sections:
        sec = sec.strip()
        if len(sec) <= 30:
            continue
        lines = sec.splitlines()
        heading = lines[0].strip() if lines[0].startswith("#") else ""
        sec_title = heading.lstrip("#").strip() or doc_title
        body = "\n".join(lines[1:] if heading else lines).strip()
        for piece in _split_with_overlap(heading, body):
            out.append({
                "src": f.stem,
                "title": sec_title,
                "doc_title": doc_title,
                "url": url,
                "text": piece,
            })
    return out


def _load():
    global _kb_hash
    if _chunks:
        return
    kb_dir = ROOT / "data" / "kb"
    if kb_dir.exists():
        for f in sorted(kb_dir.glob("*.md")):
            _chunks.extend(_parse_kb_file(f))
    h = hashlib.sha256(_embed_model().encode("utf-8"))
    for c in _chunks:
        h.update(c["text"].encode("utf-8"))
    _kb_hash = h.hexdigest()


def _embed(texts):
    from google.genai import types
    cfg = types.EmbedContentConfig(http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
    r = _with_gemini_retry(
        "embed_content",
        lambda: client().models.embed_content(model=_embed_model(), contents=texts, config=cfg),
    )
    return np.array([e.values for e in r.embeddings], dtype="float32")


def _load_or_build_vecs():
    global _vecs
    if _vecs is not None:
        return _vecs
    out_dir = ROOT / "outputs"
    out_dir.mkdir(exist_ok=True)
    npz_path = out_dir / "kb_cache.npz"
    meta_path = out_dir / "kb_cache_meta.json"
    if npz_path.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("hash") == _kb_hash and meta.get("count") == len(_chunks):
                data = np.load(npz_path)
                _vecs = data["vecs"]
                return _vecs
        except Exception:
            pass
    _vecs = np.vstack([_embed([c["text"] for c in _chunks[i : i + 50]]) for i in range(0, len(_chunks), 50)])
    try:
        np.savez_compressed(npz_path, vecs=_vecs)
        meta_path.write_text(json.dumps({"hash": _kb_hash, "model": EMB, "count": len(_chunks)}), encoding="utf-8")
    except Exception:
        pass
    return _vecs


def _kw(q, c):
    q_terms = re.findall(r"\w+", q.lower())
    if not q_terms:
        return 0.0
    c_terms = re.findall(r"\w+", c["text"].lower())
    t_terms = set(re.findall(r"\w+", c.get("title", "").lower()))
    c_set = set(c_terms)
    overlap = len(set(q_terms) & c_set)
    title_boost = 0.5 * len(set(q_terms) & t_terms)
    return (overlap + title_boost) / (1.0 + math.log(1.0 + len(c_terms)))


def _norm_scores(arr):
    if len(arr) == 0:
        return arr
    mn, mx = float(np.min(arr)), float(np.max(arr))
    if mx - mn < 1e-9:
        return np.zeros_like(arr, dtype="float32") if mx <= 0 else np.ones_like(arr, dtype="float32")
    return (arr - mn) / (mx - mn)


def retrieve(q, k=4):
    _load()
    if not _chunks:
        return []
    kw_raw = np.array([_kw(q, c) for c in _chunks], dtype="float32")
    kw_norm = _norm_scores(kw_raw)
    try:
        vecs = _load_or_build_vecs()
        qv = _embed([q])[0]
        cos_raw = vecs @ qv / (np.linalg.norm(vecs, axis=1) * np.linalg.norm(qv) + 1e-9)
        cos_norm = _norm_scores(cos_raw)
        scores = 0.65 * cos_norm + 0.35 * kw_norm
    except Exception:  # no key or network: keyword fallback keeps the demo alive
        scores = kw_norm
    ranked = np.argsort(-scores)[:k]
    return [{** _chunks[i], "score": round(float(scores[i]), 3)} for i in ranked]
