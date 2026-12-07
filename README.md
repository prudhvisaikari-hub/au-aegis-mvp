# AU Aegis (Pilot / Hackathon MVP)

AU Aegis is a unified AI and security pilot platform for banking workflows built on **FastAPI** and the official **`google-genai` SDK** (`gemini-2.5-flash` + `gemini-embedding-001`). Four modules share one guarded core ([`app/brain.py`](app/brain.py) + [`app/store.py`](app/store.py)) so security threats, customer interactions, and IPO due diligence reinforce one another.

## 5-Command Quickstart

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                # set GEMINI_API_KEY and change AUTH_* passwords
python scripts/seed_demo.py --clean                 # seeds synthetic DRHP PDFs + CycloneDX SBOM
uvicorn app.main:app --reload                       # open http://localhost:8000
```

*(Docker alternative: `cp .env.example .env && docker compose up --build`)*

## Architecture

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/architecture.svg`](docs/architecture.svg).

```mermaid
flowchart LR
  UI["Web UI (static/index.html)"] --> API["FastAPI Gateway (app/main.py)\nRequest ID · Rate Limit · Role Auth · Brute-Force Lockout"]
  API --> M1["Module 1: Ask AU\nHybrid RAG · SSE · Link Check · Multilingual"]
  API --> M2["Module 2: IPO Desk\npdfplumber · Lakhs/Crores Norm · Maker-Checker"]
  API --> M3["Module 3: Phone Agent\nAudio ASR · Spoken Digits · Policy Auth Ladder"]
  API --> M4["Module 4: Security\nLookalikes · crt.sh/DNS · CycloneDX SBOM · SVG Graph"]

  M1 & M2 & M3 & M4 --> Brain["Shared Core (app/brain.py)\nGemini Retry/Timeout · PII Masking · Injection Screen"]
  Brain --> Store["SQLite Store (app/store.py)\nEvents · Audit Log · Sessions · IPO Drafts"]
  M4 -- "threat.phishing_domain_detected" --> M1
  M4 -- "Raises Auth Bar (Step-Up)" --> M3
  M4 -- "Cyber Signals" --> M2
```

## Modules

1. **Ask AU (`app/chat.py`)**: Heading-aware chunking with overlap, disk-cached Gemini embeddings + keyword hybrid retrieval, clickable `# Source:` URLs, SSE streaming (`/api/chat/stream`), deterministic bare-domain link checking, active fraud banners, and multilingual responses (`en-IN`, `hi-IN`, `hi-Latn`, `ta-IN`, `mr-IN`).
2. **IPO Desk (`app/ipo.py`)**: Page-aware PDF/text ingestion with `pdfplumber` tables, split-table continuation context, 4 targeted extraction passes, INR lakhs/millions -> crore unit normalization, sanity checks (`EBITDA >= PAT`, `price_band_low <= high`), side-by-side `[p.N]` source verification UI, `.docx` memo (including cyber lens) + `.xlsx` workbook with live Excel formulas and WACC/terminal-growth DCF sensitivity, and persisted maker-checker workflow (`Draft`, `In Review`, `Approved`, `Rejected`).
3. **Phone Agent (`app/voice.py`)**: Browser `webm`/`ogg` audio ASR via Gemini, English & Hindi spoken-digit parsing (`"ek do teen char"` -> `1234`), deterministic L0/L1/L2 + campaign step-up auth ladder, high-risk transfer blocking, Twilio (`X-Twilio-Signature` HMAC-SHA1) / Exotel webhook adapter (`/api/voice/telephony`), call summary + mock CRM ticket (`outputs/crm_tickets.jsonl`), and per-turn latency display.
4. **Security (`app/security.py`)**: Passive lookalike permutations, `crt.sh` Certificate Transparency + `dnspython` (`A`, `MX`, `NS`, `TXT`) inventory, SSRF-safe page-similarity scoring, CycloneDX SBOM upload matched against sample CVE/KEV/EPSS data (`data/cve_catalog.json`), platform self-dependency tracking, inline SVG dependency graph, and JSON/CSV ticket export.

## Verified Results (`2026-12-07`)

Full breakdown in [`docs/EVAL.md`](docs/EVAL.md).

- **Automated Tests (`pytest -q tests`)**: **35 passed, 4 skipped** (`test_gemini_smoke.py` skipped because `GEMINI_API_KEY` was not set).
- **Chat Evaluation (`eval/run_chat_eval.py`, 34 cases, offline mode)**: Retrieval **1.000** (`27/27`), Citation metadata validity **1.000** (`30/30`), Offline answer match **1.000** (`26/26`), Refusal & prompt-injection resistance **1.000** (`8/8`), Language detection **1.000** (`34/34`).
- **Voice Evaluation (`eval/run_voice_eval.py`, 10 turns, local stub NLU)**: Intent accuracy **1.000** (`10/10`), Auth-ladder correctness **1.000** (`10/10`), Turn latency **16.75 ms** median / **503.2 ms** p95.
- **IPO Stress-Test (`tests/test_ipo_module.py`)**: Verified 5-page multi-column split-table synthetic PDF with **12/12** INR-lakhs figures normalized to INR crores and **100%** live Excel formulas.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | *(unset)* | Gemini API key read strictly from env / `.env` |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Generation, JSON extraction, and audio ASR model |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` | Embedding model for hybrid RAG |
| `GEMINI_TIMEOUT_MS` | `30000` | Per-call Gemini HTTP timeout (ms) |
| `GEMINI_MAX_RETRIES` | `3` | Retry attempts with exponential backoff on `429`/transient errors |
| `OFFICIAL_DOMAIN` | `aubank.in` | Official domain for deterministic link checking |
| `APP_ENV` / `AUTH_STRICT` | `development` / `false` | When `production` or `true`, refuses startup on default/`change-me` passwords |
| `AUTH_ANALYST_USER` / `AUTH_ANALYST_PASSWORD` | `analyst` / dev fallback | Analyst credentials for IPO Desk |
| `AUTH_SECURITY_USER` / `AUTH_SECURITY_PASSWORD` | `security` / dev fallback | Security credentials for Security tab |
| `AUTH_SECRET` | random per-process | HMAC signing key for Bearer & `HttpOnly` session cookies |
| `MAX_LOGIN_ATTEMPTS` / `LOCKOUT_SECONDS` | `5` / `300` | Brute-force login lockout threshold & duration |
| `TWILIO_VERIFY_SIGNATURE` / `TWILIO_AUTH_TOKEN` | `false` / *(unset)* | Enables `X-Twilio-Signature` HMAC-SHA1 verification |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Allowed CORS origins |
| `RATE_LIMIT_PER_MIN` | `120` | Per-IP sliding-window request limit |
| `MAX_UPLOAD_BYTES` | `10485760` | Max request/upload size (10 MB) |
| `AEGIS_DB_PATH` | `outputs/aegis.db` | SQLite database file path |

## API Overview

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/health` | Public | Health check & `gemini_configured` boolean |
| `GET /api/banners` | Public | Active phishing alert banners |
| `POST /api/auth/login` / `logout` | Public | Issue or clear role-scoped Bearer token & `HttpOnly` cookie |
| `POST /api/chat` / `POST /api/chat/stream` | Public | Conversational RAG answer (JSON or SSE stream) |
| `POST /api/voice/turn` / `end` / `reset` | Public | Voice turn (text or `webm`/`ogg` audio), call summary, reset |
| `POST /api/voice/telephony` | Public | Twilio (optional HMAC-SHA1) / Exotel webhook adapter |
| `POST /api/ipo/generate` | `analyst` | Upload DRHP/RHP and generate draft + `.docx`/`.xlsx` |
| `GET /api/ipo/drafts` / `GET /api/ipo/{nid}` | `analyst` | List or inspect IPO drafts with `pages_index` |
| `POST /api/ipo/{nid}/submit\|approve\|reject` | `analyst` | Maker-checker transitions with comment & audit trail |
| `GET /files/{name}` | `analyst` | Download generated `.docx` / `.xlsx` |
| `POST /api/security/scan` / `inventory` / `simulate` | `security` | Lookalike scan, CT+DNS inventory, campaign simulation |
| `POST /api/security/report` | `security` | Suspicious SMS/URL intake |
| `GET /api/security/supply-chain` / `graph` | `security` | Risk-scored inventory & SVG graph data |
| `POST /api/security/sbom` / `reset` | `security` | Upload CycloneDX SBOM JSON or reset to sample |
| `GET /api/security/tickets` / `export?fmt=csv\|json` | `security` | Structured remediation tickets & export |

## Limitations and Next Steps

- **Live Gemini key pending**: `GEMINI_API_KEY` was not configured in this environment, so live Gemini generation, embeddings, audio transcription, and `outputs/audit.jsonl` live `llm_call` verification remain unexecuted.
- **Sample data only**: Customer records (`app/voice.py`), `data/kb/*`, `data/vendors.json`, and `data/cve_catalog.json` are illustrative sample data. Run `scripts/crawl.py` (with authorization) and connect core-banking APIs and live NVD/KEV/EPSS feeds for real use.
- **Enterprise Auth & Telephony**: Static env credentials must be replaced by SSO/OIDC + MFA in production; `/api/voice/telephony` is a webhook stub requiring a real Twilio/Exotel account and SIP/webhook provisioning.
- **Compliance**: See [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md) for the RBI-aligned engineering vs production gap checklist.
