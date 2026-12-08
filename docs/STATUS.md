# AU Aegis — Project Status & Evidence (`2026-12-08`)

Final test suite (`pytest -v tests`): **40 passed, 0 failed, 0 skipped** (including all 4 live Gemini smoke tests in `tests/test_gemini_smoke.py`).

## Task-by-Task Status

| # | Task | Status | Evidence / Notes |
|---|---|---|---|
| 1 | Confirm key & run `pytest -q` including 4 Gemini smoke tests | **Done** | `GEMINI_API_KEY: configured` in gitignored `.env`; `pytest -v tests` passed **40 / 40** (including chat, embeddings, JSON extraction, and audio input smoke tests). |
| 2 | Verify Gemini SDK docs, models, env-only configuration | **Done** | Verified `google-genai` 3.7.0; live API returned 404 on deprecated `gemini-2.5-flash` and directed `gemini-3.5-flash-lite`, so updated defaults in `app/brain.py`, `.env.example`, `.env`, and docs (`gemini-embedding-001` verified live). |
| 3 | End-to-end live Gemini verification of all paths | **Done** | Verified live calls for chat, SSE streaming chat (`stream_ok: True`), embeddings + hybrid RAG, Tamil/Hindi voice localization, live IPO extraction/drafting (`Apex Digital Payments Ltd` & `Bharat FinGrid Technologies Ltd`), and live security ticket drafting (`5` tickets). |
| 4 | Retry with backoff, quota/key error messages, call timeouts | **Done** | Implemented `_with_gemini_retry` (including `RetryInfo` delay parsing on `429`), `_classify_gemini_error`, and `GEMINI_TIMEOUT_MS` in `app/brain.py`; verified in `tests/test_gemini_resilience.py` and observed live retry recovery during `task-551`. |
| 5 | Confirm real `llm_call` events with latency in `outputs/audit.jsonl` | **Done** | Observed real `llm_call` records in `outputs/audit.jsonl` with `model: "gemini-3.5-flash-lite"` and measured latencies (`0.59s`–`10.23s`). |
| 6 | Run `eval/run_chat_eval.py`, save JSON, summarize in `docs/EVAL.md` | **Done** | Saved `eval/results/chat_eval_2026-12-08.json` (`live_gemini`): retrieval `1.000` (`27/27`), citation validity `0.933` (`28/30`), answer `1.000` (`26/26`), refusal/injection `1.000` (`8/8`), language detection `1.000` (`34/34`). |
| 7 | Inspect failures, refine KB/prompts, report before/after | **Done** | Updated `app/chat.py` `SYSTEM` prompt for inline `[1]` citations, updated `eval/chat_golden.jsonl` localized keywords, documented before/after metrics in `docs/EVAL.md`. |
| 8 | Add 10-utterance voice eval (intent, auth ladder, median/p95 latency) | **Done** | Saved `eval/results/voice_eval_2026-12-08.json` (`live_gemini`): intent `1.000` (`10/10`), auth ladder before `0.900` -> after `1.000` (`10/10`), **8,740.45 ms** median / **11,175.5 ms** p95 latency. |
| 9 | Run IPO on `data/samples/` or messy synthetic DRHP | **Done** | No real PDF in `data/samples/`; created messy 5-page multi-column split-table INR-lakhs synthetic PDF in `tests/synthetic_drhp.py` and ran live Gemini extraction on it. |
| 10 | Verify extracted figures vs source page, normalize units, record in `docs/EVAL.md` | **Done** | Fixed multi-column overlap in messy fixture, mixed-unit fallback & restated dedup in `normalize_units()`, and split-table continuation boost in `app/ipo.py`; verified **25/25** live fields & page citations in `docs/EVAL.md`. |
| 11 | Analyst UI source pages, warnings, live `.docx` & `.xlsx` formulas | **Done** | Updated `static/index.html` `renderIpo()` to show `[p.N]` on company, summary, snapshot, financials, promoters, and risks + DCF sensitivity grid + color-coded warnings; `.docx` (3 tables) & `.xlsx` (live formulas) verified. |
| 12 | Cyber/third-party risk lens uses real signals & states when none exist | **Done** | Added `_brand_matches_event()` in `app/ipo.py` (matches `"AU Bank"` -> `au-bank-kyc-update.com`); verified both live phishing signal injection into `.docx` and explicit no-signal statement when none exist. |
| 13 | Twilio `X-Twilio-Signature` HMAC-SHA1 verification + Exotel stub | **Done** | Added `compute_twilio_signature` / `verify_twilio_signature` gated by `TWILIO_VERIFY_SIGNATURE` in `app/voice.py` & `app/main.py`; verified in `tests/test_hardening.py`. |
| 14 | Startup password check, brute-force lockout, secure cookie, SSO docs | **Done** | Added `validate_auth_config()`, login lockout (`429` + `Retry-After`), `HttpOnly`/`SameSite=Lax` cookie + `/api/auth/logout` in `app/auth.py` & `app/main.py`; verified in `tests/test_hardening.py`. |
| 15 | Final security self-review & regression tests | **Done** | Audited secrets (moved user key from `.env.example` into gitignored `.env`, restored `.env.example`), SSRF, uploads, path traversal, PII redaction; verified in `tests/test_integration_security.py` & `tests/test_hardening.py`. |
| 16 | Remove tracked runtime artifacts, verify `.gitignore`, clean demo script | **Done** | Verified `git ls-files outputs .pytest_cache .env` is empty; added `--clean` to `scripts/seed_demo.py`. |
| 17–19 | Full browser demo walkthrough, `docs/screenshots/`, video recording | **Partially done** | Live HTTP E2E walkthrough against `uvicorn` verified the full connected loop; visual browser screenshots & recording in `docs/screenshots/` are **Blocked** (`chrome_devtools` MCP, Chrome/Edge headless, and Playwright are unavailable in this environment). |
| 20 | `docs/ARCHITECTURE.md` (Mermaid) + SVG/PNG export | **Done** | Created `docs/ARCHITECTURE.md` and `docs/architecture.svg`. |
| 21 | `docs/PITCH.md` 10–12 slide outline with speaker notes | **Done** | Created 11-slide `docs/PITCH.md` using strictly measured numbers from `docs/EVAL.md` and labeling targets as `[TARGET]`. |
| 22 | Build `.pptx` deck if PowerPoint tool available | **Blocked** | `python-pptx` is not installed (`pptx: False`) and browser screenshots are unavailable; slide outline is ready in `docs/PITCH.md`. |
| 23 | Update `README.md` with 5-command setup, results, limitations | **Done** | Updated `README.md` with 5-command quickstart, architecture, full config table, API overview, `2026-12-08` live verified metrics, and honest limitations. |
| 24–27 | Final test suite, `docs/STATUS.md`, external blockers, exact commands | **Done** | `pytest -v tests` -> **40 passed, 0 skipped**; `docs/STATUS.md` updated; external dependencies and run commands listed below. |

## What Cannot Be Done Without Outside Help

1. **Browser Screenshot & Video Evidence**: Capturing UI screenshots into `docs/screenshots/` requires an environment with Chrome/Edge + `chrome_devtools` MCP or Playwright.
2. **Real Telephony Provider Account**: Live PSTN/SIP testing of `/api/voice/telephony` requires provisioned Twilio/Exotel accounts, carrier webhook URLs, and production `TWILIO_AUTH_TOKEN` / Exotel verification.
3. **Core-Banking APIs & Approved AU Bank Content**: Demo customer records (`app/voice.py`), `data/kb/*`, `data/vendors.json`, and `data/cve_catalog.json` must be replaced with authenticated core-banking microservices, approved `aubank.in` crawls, and live NVD/KEV/EPSS feeds.
4. **RBI / Legal Compliance, SSO/OIDC & Production Infra**: Production deployment requires enterprise SSO/OIDC + MFA, India-region hosting/key-residency review (e.g. Vertex AI `asia-south1`), formal legal/RBI sign-off, and CERT-In empaneled VAPT.
