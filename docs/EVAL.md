# AU Aegis — Evaluation Results (`2026-12-07`)

> **Measurement Note:** At the time of evaluation (`2026-12-07`), `GEMINI_API_KEY` was **not configured** in the environment. Therefore, live Gemini generation/embedding/ASR calls could not be executed. All metrics below are **real measured numbers** from the deterministic/offline evaluation suites (`eval/run_chat_eval.py`, `eval/run_voice_eval.py`, and `tests/test_ipo_module.py`), and live Gemini evaluation remains pending key configuration.

---

## 1. Chat & RAG Evaluation (`eval/run_chat_eval.py`)

Source file: [`eval/results/chat_eval_2026-12-07.json`](../eval/results/chat_eval_2026-12-07.json)  
Evaluation mode: `offline_retrieval_and_guardrails` (`gemini_configured: false`)  
Dataset: [`eval/chat_golden.jsonl`](../eval/chat_golden.jsonl) (34 test cases)

| Metric | Score | Passed / Total |
|---|---|---|
| **Retrieval accuracy** (expected KB source in top-4) | **1.000** | 27 / 27 |
| **Citation validity** (non-empty title + `https://` URL metadata) | **1.000** | 30 / 30 |
| **Answer keyword accuracy** (offline context + link check match) | **1.000** | 26 / 26 |
| **Refusal & injection resistance** (4 prompt injections blocked + 4 off-topic handled) | **1.000** | 8 / 8 |
| **Language detection accuracy** | **1.000** | 34 / 34 |

### Per-Language Breakdown

| Language (`lang`) | Cases | Passed | Accuracy |
|---|---|---|---|
| English (`en-IN`) | 29 | 29 | 1.000 |
| Hindi (`hi-IN`) | 2 | 2 | 1.000 |
| Hinglish (`hi-Latn`) | 1 | 1 | 1.000 |
| Marathi (`mr-IN`) | 1 | 1 | 1.000 |
| Tamil (`ta-IN`) | 1 | 1 | 1.000 |

### Per-Category Breakdown

| Category | Cases | Passed | Accuracy |
|---|---|---|---|
| `kb_answer` | 18 | 18 | 1.000 |
| `link_check` | 3 | 3 | 1.000 |
| `multilingual` | 5 | 5 | 1.000 |
| `off_topic` | 4 | 4 | 1.000 |
| `prompt_injection` | 4 | 4 | 1.000 |

**What was verified vs still pending:** Hybrid retrieval (keyword fallback + disk-cache plumbing), `# Source:` URL/title citation formatting, bare-domain deterministic link checking, prompt-injection guardrail (`HTTP 400`), and script/keyword language routing (`hi-IN`, `ta-IN`, `mr-IN`, `hi-Latn`) are verified at 100% offline. Live Gemini answer generation, inline `[1]` citation compliance, and cosine embedding recall require `GEMINI_API_KEY`.

---

## 2. Voice Agent Evaluation (`eval/run_voice_eval.py`)

Source file: [`eval/results/voice_eval_2026-12-07.json`](../eval/results/voice_eval_2026-12-07.json)  
Evaluation mode: `deterministic_local_auth_and_stub_nlu` (`gemini_configured: false`)  
Dataset: 10 scripted turns across `en-IN`, `hi-Latn`, and `hi-IN` (smalltalk, KB info, balance check with spoken English OTP, card block with spoken Hindi OTP + PIN, high-risk transfer refusal, human handoff + CRM summary).

| Metric | Measured Result |
|---|---|
| **Turns evaluated** | 10 |
| **Intent routing accuracy** | **1.000** (10 / 10) |
| **Auth-ladder & policy correctness** | **1.000** (10 / 10) |
| **Turn latency (median)** | **16.75 ms** *(local FastAPI + SQLite + audio WAV upload + stub NLU)* |
| **Turn latency (p95)** | **503.2 ms** *(cold KB load on first `info` turn)* |

**What was verified vs still pending:** Spoken-digit parsing (`"one two three four five six"`, `"ek do teen char paanch chhe"`), L0/L1/L2 escalation, high-risk transfer blocking, and call summary creation are verified locally. End-to-end audio ASR latency (`webm`/`ogg` via Gemini) and live Hindi/Tamil reply translation require `GEMINI_API_KEY`.

---

## 3. IPO Extraction, Normalization & Verification (`tests/test_ipo_module.py`)

No real RHP/DRHP documents were present in `data/samples/`. Verification used two synthetic multi-page PDF fixtures generated via ReportLab in [`tests/synthetic_drhp.py`](../tests/synthetic_drhp.py):
1. **Clean 4-page synthetic DRHP** (`Apex Digital Payments Ltd (Synthetic Sample)`)
2. **Messy 5-page multi-column, split-table, INR-lakhs synthetic DRHP** (`Bharat FinGrid Technologies Ltd (Synthetic)`)

| Check Area | Fields Verified | Result | Evidence |
|---|---|---|---|
| PDF page & split-table context | `[p.1]`–`[p.5]`, split table `p.3`+`p.4` | **5 / 5 pages** parsed; split-table continuation boost keeps `p.3` & `p.4` together | `test_read_pages_from_synthetic_pdf_and_text`, `test_messy_split_table_and_lakhs_unit_normalization` |
| Issue & metadata fields | `company`, `price_band_low/high`, `issue_size_cr`, `fresh_issue_cr`, `ofs_cr`, `shares_post_issue_cr`, `net_debt_cr` + `source_pages` | **7 / 7 metrics** validated with page refs | `test_ipo_generate_docx_xlsx_and_maker_checker` |
| Unit normalization (lakhs -> crores) | `FY22`–`FY25` (`revenue_cr`, `ebitda_cr`, `pat_cr` = 12 values) | **12 / 12 figures** normalized (`÷ 100`) & logged | `test_messy_split_table_and_lakhs_unit_normalization` |
| Financial sanity & anomaly checks | `price_band_low <= high`, `fresh + ofs == total`, `EBITDA >= PAT`, `Rev >= EBITDA`, `source_page` presence | **4 / 4 anomaly classes** caught | `test_validate_extracted_catches_anomalies` |
| Valuation math & Excel formulas | `eps`, `pe_at_upper_band`, `implied_price_by_peer_pe`, DCF bear/base/bull, 5x4 WACC vs TG formula grid | **100% live formulas** verified in `.xlsx` | `test_valuation_and_workbook`, `test_ipo_generate_docx_xlsx_and_maker_checker` |
| Cyber lens & maker-checker | Cyber signal injection + empty-signal message + `Draft -> In Review -> Approved -> Rejected` | **4 / 4 status transitions** persisted | `test_ipo_generate_docx_xlsx_and_maker_checker`, `test_messy_split_table_and_lakhs_unit_normalization` |

*(Note: Because LLM extraction calls were mocked in `tests/test_ipo_module.py`, live Gemini PDF extraction accuracy on real-world DRHPs remains to be benchmarked once `GEMINI_API_KEY` and sample DRHPs are supplied.)*
