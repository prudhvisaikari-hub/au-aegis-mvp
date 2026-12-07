# AU Aegis (Pilot / Hackathon MVP)

AU Aegis is a unified AI + security platform for banking pilot workflows built on **FastAPI** and the official **`google-genai` SDK** (`gemini-2.5-flash` + `gemini-embedding-001`). Four modules share one core (`app/brain.py` + `app/store.py`) so threat intelligence, customer interactions, and investment due diligence reinforce one another.

## Architecture

```mermaid
flowchart LR
  UI["Web UI (static/index.html)"] --> API["FastAPI Gateway (app/main.py)\nRequest ID · Rate Limit · Role Auth · CORS"]
  API --> M1["Module 1: Ask AU\nRAG + SSE + Link Check + Multilingual"]
  API --> M2["Module 2: IPO Desk\nPDF/Table Extract + Validation + Maker-Checker"]
  API --> M3["Module 3: Phone Agent\nAudio ASR + Spoken Digits + Auth Ladder + Telephony Stub"]
  API --> M4["Module 4: Security\nLookalikes + CT/DNS + CycloneDX SBOM + Graph + Tickets"]

  M1 & M2 & M3 & M4 --> Brain["Shared Core (app/brain.py)\nGemini SDK · PII Masking · Injection Screen · Hybrid RAG"]
  Brain --> Store["SQLite Store (app/store.py)\nEvents · Audit Log · Sessions · IPO Drafts"]
  M4 -- "threat.phishing_domain_detected" --> M1
  M4 -- "Raises Auth Bar (Step-Up)" --> M3
  M4 -- "Cyber Signals" --> M2
```

## Modules

1. **Ask AU (Conversational Search — `app/chat.py`)**: Heading-aware chunking with overlap, disk-cached Gemini embeddings + keyword hybrid retrieval, clickable source URLs, SSE streaming (`/api/chat/stream`), deterministic domain link checks, active fraud banners, and multilingual replies (English, Hindi, Hinglish, Tamil, Marathi).
2. **IPO Desk (`app/ipo.py`)**: Page-aware PDF/text ingestion with `pdfplumber` table extraction, targeted multi-pass extraction (issue details, financials, promoters, risks), numeric sanity checks, per-figure `source_page` traceability with side-by-side UI verification, `.docx` memo + `.xlsx` workbook with live Excel formulas & WACC/terminal-growth DCF sensitivity table, and maker-checker workflow (`Draft`, `In Review`, `Approved`, `Rejected`).
3. **Phone Agent (`app/voice.py`)**: Browser `webm`/`ogg` audio transcription via Gemini, English & Hindi spoken-number parsing (including `double`/`triple`), deterministic L0/L1/L2 + campaign step-up auth ladder, high-risk action blocking (transfers declined on voice), Twilio/Exotel webhook stub (`/api/voice/telephony`), call summary + mock CRM ticket (`outputs/crm_tickets.jsonl`), and per-turn latency display.
4. **Security (`app/security.py`)**: Passive lookalike permutations, Certificate Transparency (`crt.sh`) + DNS (`A`, `MX`, `NS`, `TXT`) inventory, SSRF-safe live page-similarity scoring, CycloneDX SBOM upload matched against sample CVE/KEV/EPSS catalog (`data/cve_catalog.json`), platform self-dependency tracking, inline SVG dependency graph, and JSON/CSV remediation ticket export.

## Quickstart

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set GEMINI_API_KEY=... and change AUTH_* passwords
python scripts/seed_demo.py
uvicorn app.main:app --reload
```

Open `http://localhost:8000`.

### Docker

```bash
cp .env.example .env
docker compose up --build
```

### Tests and Chat Evaluation

```bash
pytest -v tests
python eval/run_chat_eval.py          # uses live Gemini when GEMINI_API_KEY is set, else offline mode
python eval/run_chat_eval.py --offline
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | *(required for live LLM)* | Gemini API key read strictly from env / `.env` |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Generation, JSON extraction, and audio transcription model |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` | Embedding model for hybrid RAG |
| `OFFICIAL_DOMAIN` | `aubank.in` | Official domain for deterministic link checking |
| `AUTH_ANALYST_USER` / `AUTH_ANALYST_PASSWORD` | `analyst` / dev fallback | Analyst credentials for IPO Desk |
| `AUTH_SECURITY_USER` / `AUTH_SECURITY_PASSWORD` | `security` / dev fallback | Security operator credentials for Security tab |
| `AUTH_SECRET` | random per-process | HMAC secret for Bearer session tokens |
| `CORS_ORIGINS` | `http://localhost:8000,http://127.0.0.1:8000` | Allowed CORS origins |
| `RATE_LIMIT_PER_MIN` | `120` | Per-IP sliding-window request limit |
| `MAX_UPLOAD_BYTES` | `10485760` | Max upload / request body size (10 MB) |
| `AEGIS_DB_PATH` | `outputs/aegis.db` | SQLite database file path |

## API Reference (Summary)

| Method & Path | Role | Purpose |
|---|---|---|
| `GET /api/health` | Public | Health check & `gemini_configured` boolean |
| `GET /api/banners` | Public | Active phishing alert banners |
| `POST /api/auth/login` | Public | Obtain role-scoped Bearer token (`analyst` or `security`) |
| `POST /api/chat` / `POST /api/chat/stream` | Public | Conversational RAG answer (JSON or SSE stream) |
| `POST /api/voice/turn` / `end` / `reset` | Public | Voice agent turn (text or audio), summary, reset |
| `POST /api/voice/telephony` | Public | Twilio/Exotel webhook adapter stub |
| `POST /api/ipo/generate` | `analyst` | Upload DRHP/RHP and generate draft + `.docx`/`.xlsx` |
| `GET /api/ipo/drafts` / `GET /api/ipo/{nid}` | `analyst` | List or inspect IPO drafts |
| `POST /api/ipo/{nid}/submit\|approve\|reject` | `analyst` | Maker-checker transitions with comment & audit trail |
| `GET /files/{name}` | `analyst` | Download generated `.docx` / `.xlsx` |
| `POST /api/security/scan` / `inventory` / `simulate` | `security` | Lookalike scan, CT+DNS inventory, campaign simulation |
| `POST /api/security/report` | `security` | Suspicious SMS/URL intake |
| `GET /api/security/supply-chain` / `graph` | `security` | Risk-scored inventory & dependency graph |
| `POST /api/security/sbom` / `reset` | `security` | Upload CycloneDX SBOM JSON or reset to sample |
| `GET /api/security/tickets` / `export?fmt=csv\|json` | `security` | Structured remediation tickets & export |

## Security Notes & Limitations

- **Sample data only**: Customer records (`app/voice.py`), `data/kb/*`, `data/vendors.json`, and `data/cve_catalog.json` are illustrative sample data. Replace with core banking APIs, crawled website content (`scripts/crawl.py`), and live NVD/KEV/EPSS feeds before production.
- **No direct LLM actions**: Credentials (OTP, PIN, secret answer) are never sent to the LLM; all banking actions and auth checks run in deterministic Python code.
- **Passive scanning only**: Domain checks use DNS, public `crt.sh` CT logs, and SSRF-guarded HTTP GETs on public IPs. Only scan domains you own or are authorised to assess.
- **Telephony & Auth**: `/api/voice/telephony` is a webhook stub without carrier signature verification; `app/auth.py` uses single-instance env credentials rather than enterprise SSO/OIDC.
