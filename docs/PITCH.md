# AU Aegis — Executive Pitch Deck Outline (11 Slides)

> **Reporting Rule:** All numbers cited below as verified come strictly from [`docs/EVAL.md`](EVAL.md) (`2026-12-07`). Targets and future production goals are explicitly labeled **[TARGET]**. Visual UI screenshots are pending browser capture in a Chrome-enabled environment (noted in [`docs/STATUS.md`](STATUS.md)).

---

### Slide 1: Title — AU Aegis
- **Headline:** One Platform, Four Modules, One Shared Brain
- **Subtitle:** Threat-aware AI assistance for AU Bank customer care, voice banking, IPO research, and external attack-surface defense.
- **Speaker Notes:** Introduce AU Aegis as a unified FastAPI + Gemini pilot showing why customer support, voice authentication, investment due diligence, and cyber defense should share a single policy and event core rather than operating as four disconnected silos.

### Slide 2: The Problem — Siloed AI Pilots Miss Cross-Domain Threats
- **Bullets:**
  - Customer chatbots answer FAQs without knowing a phishing campaign started 10 minutes ago.
  - Voice IVRs keep static authentication thresholds even during active fraud spikes.
  - IPO analysts spend hours copying financial tables manually without page-level verification or cyber-risk context.
  - Security teams track vendor CVEs and lookalike domains in separate spreadsheets.
- **Speaker Notes:** Explain that when a fake KYC domain goes live, customer chat, phone banking, and vendor risk teams all feel the impact — yet traditional point tools do not share that signal in real time.

### Slide 3: The Solution — One Shared Core (`app/brain.py` + SQLite Event Bus)
- **Bullets:**
  - Single Gemini gateway (`gemini-3.5-flash-lite` + `gemini-embedding-001`) with PII masking and prompt-injection screening on every call.
  - Deterministic Python policy controls: the LLM never executes banking actions or sees OTPs/PINs.
  - Persistent SQLite event bus (`app/store.py`) linking Module 4 alerts directly into Chat, Voice, and IPO workflows.
- **Speaker Notes:** Highlight the core architectural principle: Gemini handles natural language, audio transcription, and structured extraction; deterministic Python code enforces authentication, financial maths, and SSRF/domain checks.

### Slide 4: Architecture & Connected Loops
- **Visual:** [`docs/architecture.svg`](architecture.svg)
- **Four Loops:**
  1. Security phishing alert -> Chat fraud banner & deterministic link flagging.
  2. Security phishing alert -> Voice L2 + mother's maiden name step-up authentication.
  3. Customer suspicious SMS reports -> Security event feed.
  4. Security threat events -> IPO note Cyber & Third-Party Risk Lens.
- **Speaker Notes:** Walk left-to-right across the architecture diagram from channels and FastAPI guardrails into the four modules and SQLite persistence.

### Slide 5: Module 1 — Ask AU (Conversational Search)
- **Visual:** *Ask AU UI (capture pending Chrome environment; verified via SSE HTTP E2E)*
- **Key Capabilities:**
  - Heading-aware chunking with overlap + disk-cached hybrid RAG (`0.65` cosine + `0.35` keyword) + clickable source URLs.
  - Real-time SSE streaming (`/api/chat/stream`) and deterministic bare-domain link checker (`au-bank-kyc-update.com`).
  - Multilingual support: English, Hindi, Hinglish, Tamil, and Marathi.
- **Speaker Notes:** Demonstrate how bare lookalike domains are caught deterministically before the LLM replies, while prompt-injection inputs are blocked at HTTP 400.

### Slide 6: Module 2 — IPO Desk (DRHP Automation & Maker-Checker)
- **Visual:** *IPO Desk Side-by-Side Verifier UI (capture pending Chrome environment)*
- **Key Capabilities:**
  - Multi-pass extraction with `pdfplumber` tables, split-page continuation boost, and automatic lakhs-to-crores normalization.
  - Every extracted figure retains its `[p.N]` source page in a side-by-side verifier; sanity checks flag anomalies (`EBITDA >= PAT`, `price_band_low <= high`).
  - Generates clean `.docx` memos (including Cyber Lens) and `.xlsx` workbooks with live formulas + 5×4 WACC vs terminal growth DCF sensitivity.
  - Maker-checker workflow (`Draft -> In Review -> Approved / Rejected`) with audit trail.
- **Speaker Notes:** Emphasize that AI drafts never bypass human review: analysts verify every figure against its source page and can approve or reject with comments.

### Slide 7: Module 3 — Phone Agent (Multilingual Voice Banking)
- **Visual:** *Phone Agent UI & CRM Handoff Card (capture pending Chrome environment)*
- **Key Capabilities:**
  - Browser `webm`/`ogg` audio ASR + Twilio (`X-Twilio-Signature` HMAC-SHA1) / Exotel webhook adapter.
  - English & Hindi spoken-digit parser (`"ek do teen char paanch chhe"` -> `123456`).
  - Deterministic L0 -> L1 (OTP) -> L2 (PIN) -> campaign step-up ladder; high-risk transfers always declined on voice.
  - Per-turn latency tracking and masked CRM handoff summary (`outputs/crm_tickets.jsonl`).
- **Speaker Notes:** Stress that credentials are verified locally and never sent to the LLM for intent analysis, and two failed attempts trigger an automatic human handoff with a summary ticket.

### Slide 8: Module 4 — Security & Supply-Chain Intelligence
- **Visual:** *Security Tab & Inline SVG Dependency Graph (capture pending Chrome environment)*
- **Key Capabilities:**
  - Passive lookalike permutations + SSRF-guarded live page similarity scoring + `crt.sh` CT & DNS (`A/MX/NS/TXT`) inventory.
  - CycloneDX SBOM upload matched against CVE/KEV/EPSS catalog + AU Aegis's own AI/Python dependencies.
  - Interactive inline SVG graph (`Asset -> Vendor/Software -> 4th Party / CVE`) + JSON/CSV ticket export.
- **Speaker Notes:** Explain how transparency extends to the platform's own stack — Gemini API, audio ASR, vector store, and Python packages appear directly in the supply-chain risk view.

### Slide 9: Live Connected-Loop Demo Flow
- **Sequence:**
  1. Security simulates `au-bank-kyc-update.com` -> banner activates globally.
  2. Customer asks Ask AU if `au-bank-kyc-update.com` is real -> flagged as NOT official and on active fraud list.
  3. Caller says `"mera card block kar do"` -> passes OTP + PIN + forced campaign step-up (`Sharma`) -> card `4321` blocked + CRM ticket generated.
  4. Analyst uploads synthetic DRHP -> verifies `[p.1]`–`[p.4]` -> approves `.docx`/`.xlsx`.
- **Speaker Notes:** Follow `docs/DEMO.md` using `python scripts/seed_demo.py --clean` for a reproducible 6–8 minute walkthrough.

### Slide 10: Measured Pilot Verification Results (`2026-12-08`)
- **Verified Live Gemini Numbers (from `docs/EVAL.md`):**
  - **Pytest suite:** **39 passed, 0 skipped** (all 4 live Gemini smoke tests passing on `gemini-3.5-flash-lite` + `gemini-embedding-001`).
  - **Chat live Gemini eval (34 cases):** **1.000** retrieval (`27/27`), **0.933** inline citation validity (`28/30`), **1.000** answer accuracy (`26/26` across EN/HI/Hinglish/TA/MR), **1.000** injection/off-topic refusal (`8/8`).
  - **Voice live Gemini eval (10 turns):** **1.000** intent & auth-ladder accuracy (`10/10`), **8,740.45 ms** median / **11,175.5 ms** p95 live turn latency (vs **16.75 ms** local deterministic policy overhead).
  - **IPO live messy 5-page PDF extraction:** **25/25** issue, split-table INR-lakhs->crores financials, promoter, and page-citation fields extracted accurately; **100%** live Excel formulas.
- **[TARGET] Production Benchmarks (Not Yet Measured):**
  - **[TARGET]** Live Gemini end-to-end voice turn latency `< 2.0 s` under dedicated provisioned throughput / regional Vertex AI deployment (current free-tier median is `8.74 s`).
  - **[TARGET]** Inline citation compliance `>= 98%` and RAG answer faithfulness `>= 95%` on full crawled `aubank.in` KB.
- **Speaker Notes:** Be completely transparent with stakeholders: deterministic logic, RAG plumbing, policy gates, and hardening are verified today; live Gemini quality and latency benchmarks run immediately once `GEMINI_API_KEY` is provided.

### Slide 11: Security, Governance & Roadmap
- **Implemented Controls:** Role-based auth + brute-force lockout + `HttpOnly` cookies, production weak-password startup block, PII redaction in LLM & audit logs, SSRF IP filtering, upload magic-byte validation, RBI-aligned gap checklist (`docs/COMPLIANCE.md`).
- **Next Steps (Requires External Dependencies):**
  1. Supply `GEMINI_API_KEY` (or India-region Vertex AI) to run live Gemini evaluations.
  2. Integrate enterprise SSO/OIDC, core-banking APIs, and live Twilio/Exotel SIP trunks.
  3. Replace sample KB (`scripts/crawl.py`) and sample CVE catalog with approved AU Bank & NVD/KEV feeds.
  4. Complete legal/RBI compliance review and CERT-In empaneled VAPT.
- **Speaker Notes:** Close by positioning AU Aegis as a disciplined, auditable pilot foundation ready for key injection and controlled UAT with AU Bank's engineering and compliance teams.
