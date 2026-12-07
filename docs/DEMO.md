# AU Aegis — 6–8 Minute Demo Script

This script walks through the connected loop across all four AU Aegis modules using reproducible sample assets.

## 0. One-Command Seed & Launch (30s)

```bash
python scripts/seed_demo.py
uvicorn app.main:app --reload
```

Seeded files created in `outputs/demo/`:
- `outputs/demo/synthetic_drhp.pdf` (clearly labeled synthetic DRHP)
- `outputs/demo/sample_sbom_cyclonedx.json` (sample CycloneDX SBOM)

Open `http://localhost:8000`.

---

## 1. Module 4 — Security Intelligence & Phishing Alert (1.5 min)

1. Open the **Security** tab and sign in with your configured `security` credentials.
2. Click **Simulate fake KYC site** (`au-bank-kyc-update.com`).
   - Show the red **Fraud alert active** banner immediately appearing at the top of the app.
3. Click **Scan lookalikes** (or **CT + DNS inventory**) on `aubank.in` to show passive lookalike generation, DNS `A/MX/NS/TXT` records, and Certificate Transparency results.
4. Scroll to **Supply chain, SBOM, and platform dependencies**:
   - Upload `outputs/demo/sample_sbom_cyclonedx.json` (optional) or inspect the risk-scored table showing both vendor CVEs and **AU Aegis's own platform dependencies** (Gemini API, ASR, vector store, Python packages).
   - Point out the interactive **Dependency graph** (`Asset → Vendor → 4th Party` and `Asset → Software → CVE`) and click **Draft tickets** / **Export CSV**.

---

## 2. Module 1 — Conversational Search & Deterministic Link Check (1.5 min)

1. Switch to **Ask AU** (no admin login needed; public customer surface).
2. Notice the active **Fraud alert** banner carried over from Module 4.
3. Ask: `"Is au-bank-kyc-update.com a real KYC link?"`
   - The deterministic link checker flags it as **NOT an official AU domain** and notes it is on the **active fraud list**.
4. Ask a multilingual question in Hindi or Hinglish:
   - `"मेरा डेबिट कार्ड खो गया है, इसे कैसे ब्लॉक करूं?"` (or `"Mera debit card kho gaya hai, block kaise karu?"`)
   - Show the SSE streaming answer with clickable `[1]` source citations back to the knowledge base.

---

## 3. Module 3 — Multilingual Phone Agent with Step-Up Auth (2 min)

1. Switch to **Phone agent**.
2. Send `"mera card block kar do"` (or hold **Hold to talk** with microphone).
3. Walk the deterministic auth ladder:
   - Agent asks for **OTP** (L1) -> send `"123456"` (or spoken `"ek do teen char paanch chhe"`).
   - Agent asks for **PIN** (L2) -> send `"1234"`.
   - Because the phishing campaign from Module 4 is active, the agent **automatically enforces step-up verification** (`[step-up active]`): asks for mother's maiden name -> send `"Sharma"`.
   - Card ending `4321` is blocked; point out per-turn **latency (ms)** in the header hint.
4. Try a high-risk action: `"Please transfer 50000 rupees"` -> declined deterministically on voice.
5. Click **End call** to display the masked **Call Summary & Mock CRM Ticket** (also written to `outputs/crm_tickets.jsonl`).

---

## 4. Module 2 — IPO Desk & Maker-Checker Approval (1.5 min)

1. Switch to **IPO desk** and sign in with your configured `analyst` credentials.
2. Upload `outputs/demo/synthetic_drhp.pdf`, set `Company name for cyber signals` to `au`, and click **Generate draft**.
3. Show the **side-by-side verifier**:
   - Left: extracted Issue Snapshot, Financials, Valuation (EPS, Peer P/E, DCF Bear/Base/Bull), and automated sanity checks.
   - Right: source page excerpts (`p.1`, `p.2`, `p.3`, `p.4`) — click a `[p.3]` button to jump directly to the restated financial table.
4. Enter a reviewer comment, click **Submit for review** (`In Review`), then **Approve** (`Approved`).
5. Download the generated **`.docx` IPO Note** and **`.xlsx` Valuation Workbook** (including live formulas and the WACC vs Terminal Growth DCF sensitivity matrix).
