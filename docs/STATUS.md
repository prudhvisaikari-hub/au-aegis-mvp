# AU Aegis — Project Status & Evidence (`2026-12-07`)

Final test suite (`pytest -q tests`): **35 passed, 4 skipped** (`test_gemini_smoke.py` skipped because `GEMINI_API_KEY` is not configured).

## Task-by-Task Status

| # | Task | Status | Evidence / Notes |
|---|---|---|---|
| 1 | Confirm key & run `pytest -q` including 4 Gemini smoke tests | **Partially done** | Key status: `not configured` (no `.env` / env var). `pytest -q tests` passes **35**, skips **4** live Gemini smoke tests (`tests/test_gemini_smoke.py`). |
| 2 | Verify Gemini SDK docs, models, env-only configuration | **Done** | Verified `google-genai` 3.7.0 (`gemini-2.5-flash`, `gemini-embedding-001`, `HttpOptions.timeout`, `Part.from_bytes`); dynamic env helpers `_model()` / `_embed_model()` in `app/brain.py` and `.env.example`. |
| 3 | End-to-end live Gemini verification of all paths | **Blocked** | Blocked on missing `GEMINI_API_KEY`. Offline/mocked & `AEGIS_DEMO_FALLBACK=1` HTTP E2E paths verified cleanly (`tests/test_chat_module.py`, `tests/test_voice_module.py`, `tests/test_ipo_module.py`, `tests/test_security_module.py`). |
| 4 | Retry with backoff, quota/key error messages, call timeouts | **Done** | Implemented `_with_gemini_retry`, `_classify_gemini_error`, and `GEMINI_TIMEOUT_MS` in `app/brain.py`; verified in `tests/test_gemini_resilience.py` (`3/3` pass). |
| 5 | Confirm real `llm_call` events with latency in `outputs/audit.jsonl` | **Blocked** | Audit schema (`llm_call` + `latency`) verified via unit test in `tests/test_gemini_resilience.py`; live Gemini API `llm_call` entries require `GEMINI_API_KEY`. |
| 6 | Run `eval/run_chat_eval.py`, save JSON, summarize in `docs/EVAL.md` | **Partially done** | Saved `eval/results/chat_eval_2026-12-07.json` & `docs/EVAL.md` (`34/34` offline retrieval/citation-metadata/guardrail/lang checks = `1.000`). Live Gemini answer scoring requires `GEMINI_API_KEY`. |
| 7 | Inspect failures, refine KB/retrieval, report before/after | **Done** | Fixed bare-domain `link_check()`, word-boundary overlap chunking, Hindi/Tamil/Marathi retrieval hints; offline suite scores `1.000` across all 5 categories & 5 languages. |
| 8 | Add 10-utterance voice eval (intent, auth ladder, median/p95 latency) | **Partially done** | Added `eval/run_voice_eval.py` (including WAV audio upload on `v01`) & saved `eval/results/voice_eval_2026-12-07.json`: `1.000` intent (`10/10`), `1.000` auth ladder (`10/10`), **16.75 ms** median / **503.2 ms** p95 (local stub NLU; live audio ASR pending key). |
| 9 | Run IPO on `data/samples/` or messy synthetic DRHP | **Done** | No real PDF in `data/samples/`; created messy 5-page multi-column split-table INR-lakhs synthetic PDF in `tests/synthetic_drhp.py` (`build_messy_synthetic_drhp_pdf`). |
| 10 | Verify extracted figures vs source page, normalize units, record in `docs/EVAL.md` | **Done** | Added `normalize_units()` (lakhs/millions -> crores) and split-table continuation boost in `app/ipo.py`; `12/12` lakhs figures normalized and `4/4` anomaly checks verified in `tests/test_ipo_module.py` + `docs/EVAL.md`. |
| 11 | Analyst UI source pages, warnings, live `.docx` & `.xlsx` formulas | **Done** | Updated `static/index.html` `renderIpo()` to show `[p.N]` on issue snapshot, financials, promoters, and risks; live `.xlsx` formulas + 5×4 DCF sensitivity verified by `openpyxl` in `tests/test_ipo_module.py`. |
| 12 | Cyber/third-party risk lens uses real signals & states when none exist | **Done** | `app/ipo.py` injects matching `recent_events()` and writes explicit no-signal statement when empty; verified in `.docx` and UI. |
| 13 | Twilio `X-Twilio-Signature` HMAC-SHA1 verification + Exotel stub | **Done** | Added `compute_twilio_signature` / `verify_twilio_signature` gated by `TWILIO_VERIFY_SIGNATURE` in `app/voice.py` & `app/main.py`; verified with sample vectors in `tests/test_hardening.py`. |
| 14 | Startup password check, brute-force lockout, secure cookie, SSO docs | **Done** | Added `validate_auth_config()`, login lockout (`429` + `Retry-After`), `HttpOnly`/`SameSite=Lax` cookie + `/api/auth/logout` in `app/auth.py` & `app/main.py`; verified in `tests/test_hardening.py`. |
| 15 | Final security self-review & regression tests | **Done** | Audited secrets, SSRF (`crawl.py` + `security.py`), uploads (`%PDF` + size + extension), path traversal (`/files/`), and PII redaction; tested in `tests/test_integration_security.py` & `tests/test_hardening.py`. |
| 16 | Remove tracked runtime artifacts, verify `.gitignore`, clean demo script | **Done** | Verified `git ls-files outputs .pytest_cache .env` is empty; `.gitignore` covers `.env`, `.venv/`, `outputs/`, `.pytest_cache/`, `*.db*`; added `--clean` to `scripts/seed_demo.py`. |
| 17–19 | Full browser demo walkthrough, `docs/screenshots/`, video recording | **Partially done** | Live HTTP E2E walkthrough against `uvicorn` (`AEGIS_DEMO_FALLBACK=1`) verified the full connected loop; visual browser screenshots & recording in `docs/screenshots/` are **Blocked** (`chrome_devtools` MCP, Chrome/Edge headless, and Playwright are unavailable in this environment). |
| 20 | `docs/ARCHITECTURE.md` (Mermaid) + SVG/PNG export | **Done** | Created `docs/ARCHITECTURE.md` and `docs/architecture.svg`. |
| 21 | `docs/PITCH.md` 10–12 slide outline with speaker notes | **Done** | Created 11-slide `docs/PITCH.md` using strictly measured numbers from `docs/EVAL.md` and labeling targets as `[TARGET]`. |
| 22 | Build `.pptx` deck if PowerPoint tool available | **Blocked** | `python-pptx` is not installed (`pptx: False`) and browser screenshots are unavailable; slide outline is ready in `docs/PITCH.md`. |
| 23 | Update `README.md` with 5-command setup, results, limitations | **Done** | Updated `README.md` with 5-command quickstart, architecture, full config table, API overview, `2026-12-07` verified metrics, and honest limitations. |
| 24–27 | Final test suite, `docs/STATUS.md`, external blockers, exact commands | **Done** | `pytest -q tests` -> `35 passed, 4 skipped`; `docs/STATUS.md` created; external dependencies and run commands listed below. |

## What Cannot Be Done Without Outside Help

1. **Live Gemini Verification (`GEMINI_API_KEY`)**: Executing `test_gemini_smoke.py`, live RAG answer faithfulness (`eval/run_chat_eval.py` live mode), real `webm`/`ogg` audio ASR & Hindi/Tamil translation, and live PDF extraction requires a valid `GEMINI_API_KEY` (or Vertex AI credentials).
2. **Browser Screenshot & Video Evidence**: Capturing UI screenshots into `docs/screenshots/` requires an environment with Chrome/Edge + `chrome_devtools` MCP or Playwright.
3. **Real Telephony Provider Account**: Live PSTN/SIP testing of `/api/voice/telephony` requires provisioned Twilio/Exotel accounts, carrier webhook URLs, and production `TWILIO_AUTH_TOKEN` / Exotel verification.
4. **Core-Banking APIs & Approved AU Bank Content**: Demo customer records (`app/voice.py`), `data/kb/*`, `data/vendors.json`, and `data/cve_catalog.json` must be replaced with authenticated core-banking microservices, approved `aubank.in` crawls, and live NVD/KEV/EPSS feeds.
5. **RBI / Legal Compliance, SSO/OIDC & Production Infra**: Production deployment requires enterprise SSO/OIDC + MFA, India-region hosting/key-residency review, formal legal/RBI sign-off, and CERT-In empaneled VAPT.
