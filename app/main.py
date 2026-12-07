"""AU Aegis FastAPI application entrypoint."""
import json
import os
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from xml.sax.saxutils import escape as xml_escape

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import chat, ipo, security, voice
from .auth import (
    _extract_user,
    check_login_lockout,
    clear_login_failures,
    issue_token,
    record_login_failure,
    require_role,
    validate_auth_config,
    verify_credentials,
)
from .brain import (
    ROOT,
    OFFICIAL,
    audit_count,
    is_gemini_configured,
    mask_pii,
    recent_events,
)
from .logging_cfg import logger, request_id_ctx

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
MAX_SBOM_BYTES = int(os.getenv("MAX_SBOM_BYTES", str(2 * 1024 * 1024)))
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "120"))

@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_auth_config()
    yield


app = FastAPI(title="AU Aegis", version="1.0.0", lifespan=lifespan)
(ROOT / "outputs").mkdir(exist_ok=True)

cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)

_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


@app.middleware("http")
async def security_and_logging_middleware(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    token = request_id_ctx.set(rid)
    t0 = time.perf_counter()
    try:
        # Enforce Content-Length limit before reading large payloads
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > MAX_UPLOAD_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": f"Request body exceeds maximum allowed size ({MAX_UPLOAD_BYTES} bytes).", "request_id": rid},
                headers={"X-Request-ID": rid},
            )

        # Sliding-window rate limit per client IP (bypass health probe)
        if request.url.path != "/api/health" and RATE_LIMIT_PER_MIN > 0:
            client_ip = (request.client.host if request.client else None) or "unknown"
            now = time.time()
            bucket = _RATE_BUCKETS[client_ip]
            while bucket and now - bucket[0] > 60.0:
                bucket.popleft()
            if len(bucket) >= RATE_LIMIT_PER_MIN:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Please retry shortly.", "request_id": rid},
                    headers={"X-Request-ID": rid, "Retry-After": "60"},
                )
            bucket.append(now)

        response = await call_next(request)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        response.headers["X-Request-ID"] = rid
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        logger.info(
            f"{request.method} {request.url.path} -> {response.status_code}",
            extra={"method": request.method, "path": request.url.path, "status_code": response.status_code, "latency_ms": latency_ms},
        )
        return response
    except Exception as exc:
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        logger.exception(
            f"Unhandled error on {request.method} {request.url.path}: {type(exc).__name__}",
            extra={"method": request.method, "path": request.url.path, "status_code": 500, "latency_ms": latency_ms},
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred.", "request_id": rid},
            headers={"X-Request-ID": rid},
        )
    finally:
        request_id_ctx.reset(token)


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "request_id": request_id_ctx.get("-")},
        headers=exc.headers,
    )


class LoginReq(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class Msg(BaseModel):
    sid: str = Field("web", min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=4000)


class Dom(BaseModel):
    domain: str = Field(..., min_length=3, max_length=255)
    dns: bool = True


class Txt(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


# ---------- Public endpoints (customer role) ----------
@app.get("/api/health")
def health():
    return {
        "ok": True,
        "gemini_configured": is_gemini_configured(),
        "official_domain": OFFICIAL,
    }


@app.get("/api/banners")
def public_banners():
    return {"banners": chat.banners()}


@app.post("/api/auth/login")
def auth_login(req: LoginReq, request: Request, response: Response):
    client_ip = (request.client.host if request.client else None) or "unknown"
    lock_key = f"{req.username}:{client_ip}"
    check_login_lockout(lock_key)
    role = verify_credentials(req.username, req.password)
    if not role:
        record_login_failure(lock_key)
        raise HTTPException(401, "Invalid username or password.")
    clear_login_failures(lock_key)
    token = issue_token(req.username, role)
    is_https_or_prod = request.url.scheme == "https" or os.getenv("APP_ENV", "").lower() in ("production", "prod")
    response.set_cookie(
        key="aegis_session",
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https_or_prod,
        max_age=8 * 3600,
    )
    return {"access_token": token, "token_type": "bearer", "username": req.username, "role": role}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie("aegis_session")
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request):
    u = _extract_user(request)
    return u or {"sub": "anonymous", "role": "customer"}


@app.post("/api/chat")
def chat_ep(m: Msg):
    return chat.answer(m.sid, m.message)


@app.post("/api/chat/stream")
def chat_stream_ep(m: Msg):
    return StreamingResponse(chat.answer_stream(m.sid, m.message), media_type="text/event-stream")


@app.post("/api/voice/turn")
async def voice_ep(
    sid: str = Form("call1", max_length=64),
    mobile: str = Form("9999900001", max_length=20),
    text: str = Form(None, max_length=4000),
    audio: UploadFile = File(None),
):
    a = None
    if audio:
        ctype = (audio.content_type or "audio/webm").split(";")[0].strip().lower()
        if not ctype.startswith("audio/"):
            raise HTTPException(400, f"Invalid audio content type: {ctype}")
        data = await audio.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Uploaded audio file is too large.")
        a = (data, ctype)
    return voice.turn(sid, mobile, text, a)


@app.post("/api/voice/reset")
def voice_reset(sid: str = Form("call1", max_length=64)):
    voice.reset_session(sid)
    return {"ok": True}


@app.post("/api/voice/end")
def voice_end(sid: str = Form("call1", max_length=64), reason: str = Form("call_ended", max_length=128)):
    return voice.end_call(sid, reason=reason)


@app.post("/api/voice/telephony")
async def voice_telephony(request: Request, provider: str = "twilio", format: str = "json"):
    """Twilio (with optional X-Twilio-Signature HMAC-SHA1 verification) & Exotel webhook adapter."""
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        data = await request.json()
    else:
        form = await request.form()
        data = {k: str(v) for k, v in form.items()}
    prov = str(data.get("provider") or provider)[:32].lower()
    if prov == "twilio" and os.getenv("TWILIO_VERIFY_SIGNATURE", "").lower() == "true":
        auth_tok = (os.getenv("TWILIO_AUTH_TOKEN") or "").strip()
        sig = request.headers.get("X-Twilio-Signature") or ""
        if not voice.verify_twilio_signature(str(request.url), data if "application/json" not in ctype else {}, sig, auth_tok):
            raise HTTPException(403, "Invalid or missing X-Twilio-Signature.")
    call_sid = str(data.get("CallSid") or data.get("sid") or "tel-call-1")[:64]
    caller = str(data.get("From") or data.get("CallFrom") or data.get("mobile") or "9999900001")[:20]
    speech = str(data.get("SpeechResult") or data.get("text") or "")[:4000]
    digits = str(data.get("Digits") or "")[:32]
    result = voice.telephony_turn(prov, call_sid, caller, speech_text=speech, digits=digits)
    if format == "twiml":
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<Response><Say language="{xml_escape(result.get("lang", "en-IN"))}">{xml_escape(result["reply"])}</Say></Response>'
        )
        return Response(content=twiml, media_type="application/xml")
    return result


# ---------- Security admin endpoints (security role) ----------
@app.post("/api/security/scan")
def scan(d: Dom, _user=Depends(require_role("security"))):
    return security.scan(d.domain, d.dns)


@app.post("/api/security/inventory")
def sec_inventory(d: Dom, ct: bool = True, _user=Depends(require_role("security"))):
    return security.domain_inventory(d.domain, check_dns=d.dns, check_ct=ct)


@app.post("/api/security/simulate")
def sim(d: Dom, _user=Depends(require_role("security"))):
    security.simulate(d.domain)
    return {"ok": True}


@app.post("/api/security/report")
def report(t: Txt, _user=Depends(require_role("security"))):
    return {"indicators": security.intake_report(mask_pii(t.text))}


@app.get("/api/security/supply-chain")
def sc(_user=Depends(require_role("security"))):
    return security.supply_chain()


@app.post("/api/security/sbom")
async def sbom_upload(file: UploadFile = File(...), _user=Depends(require_role("security"))):
    fname = (file.filename or "").lower()
    if not fname.endswith(".json"):
        raise HTTPException(400, "SBOM upload must be a .json CycloneDX file.")
    raw = await file.read()
    if len(raw) > MAX_SBOM_BYTES:
        raise HTTPException(413, "SBOM file exceeds maximum allowed size (2 MB).")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        raise HTTPException(400, "Uploaded SBOM must be valid UTF-8 JSON.")
    return {"items": security.import_cyclonedx(parsed)}


@app.post("/api/security/sbom/reset")
def sbom_reset(_user=Depends(require_role("security"))):
    security.reset_sbom()
    return {"ok": True}


@app.get("/api/security/graph")
def sec_graph(_user=Depends(require_role("security"))):
    return security.supply_chain_graph()


@app.get("/api/security/tickets")
def tk(_user=Depends(require_role("security"))):
    return {"tickets": security.tickets(security.supply_chain())}


@app.get("/api/security/tickets/export")
def tk_export(fmt: str = "json", _user=Depends(require_role("security"))):
    tlist = security.tickets(security.supply_chain())
    if fmt.lower() == "csv":
        csv_body = security.tickets_to_csv(tlist)
        return Response(
            content=csv_body,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="au-aegis-tickets.csv"'},
        )
    return Response(
        content=json.dumps({"tickets": tlist}, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="au-aegis-tickets.json"'},
    )


@app.get("/api/events")
def events(_user=Depends(require_role("security"))):
    return {"events": recent_events(30), "audit_count": audit_count()}


# ---------- IPO analyst endpoints (analyst role) ----------
@app.get("/api/ipo/drafts")
def ipo_drafts(_user=Depends(require_role("analyst"))):
    return {"drafts": ipo.list_drafts()}


@app.get("/api/ipo/{nid}")
def ipo_get(nid: str, _user=Depends(require_role("analyst"))):
    if nid not in ipo.NOTES:
        raise HTTPException(404, "Draft not found.")
    return {**ipo.NOTES[nid], "docx": f"/files/{nid}.docx", "xlsx": f"/files/{nid}.xlsx"}


@app.post("/api/ipo/generate")
async def gen(
    file: UploadFile = File(...),
    peer_pe: float = Form(25.0),
    brand: str = Form("", max_length=120),
    initial_status: str = Form("Draft"),
    _user=Depends(require_role("analyst")),
):
    fname = (file.filename or "document.txt").strip()
    low = fname.lower()
    if not low.endswith((".pdf", ".txt", ".md")):
        raise HTTPException(400, "Only .pdf, .txt, or .md offer documents are supported.")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Uploaded file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Uploaded document exceeds maximum allowed size.")
    if low.endswith(".pdf") and not data.lstrip().startswith(b"%PDF"):
        raise HTTPException(400, "Invalid PDF file signature.")
    return ipo.generate(fname, data, peer_pe, brand, initial_status=initial_status)


@app.post("/api/ipo/{nid}/submit")
def ipo_submit(
    nid: str,
    analyst: str = Form("analyst", max_length=64),
    comment: str = Form("", max_length=1000),
    _user=Depends(require_role("analyst")),
):
    if nid not in ipo.NOTES:
        raise HTTPException(404, "Draft not found.")
    return {"status": ipo.submit_for_review(nid, analyst, comment), "note": ipo.NOTES[nid]}


@app.post("/api/ipo/{nid}/approve")
def appr(
    nid: str,
    reviewer: str = Form("reviewer", max_length=64),
    comment: str = Form("", max_length=1000),
    _user=Depends(require_role("analyst")),
):
    if nid not in ipo.NOTES:
        raise HTTPException(404, "Draft not found.")
    return {"status": ipo.approve(nid, reviewer, comment), "note": ipo.NOTES[nid]}


@app.post("/api/ipo/{nid}/reject")
def ipo_reject(
    nid: str,
    reviewer: str = Form("reviewer", max_length=64),
    comment: str = Form("Needs revision", max_length=1000),
    _user=Depends(require_role("analyst")),
):
    if nid not in ipo.NOTES:
        raise HTTPException(404, "Draft not found.")
    return {"status": ipo.reject(nid, reviewer, comment), "note": ipo.NOTES[nid]}


@app.get("/files/{name}")
def files(name: str, _user=Depends(require_role("analyst"))):
    if not name.replace(".", "").replace("-", "").replace("_", "").isalnum():
        raise HTTPException(400, "Invalid file name.")
    out_dir = (ROOT / "outputs").resolve()
    p = (out_dir / name).resolve()
    if p.parent != out_dir or not p.is_file():
        raise HTTPException(404, "File not found.")
    return FileResponse(p)


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
