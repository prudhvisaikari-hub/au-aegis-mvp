# AU Aegis — System Architecture

AU Aegis is built as a modular monolith in FastAPI where four banking and security capabilities share one guarded LLM/RAG core (`app/brain.py`) and one persistent SQLite state store (`app/store.py`).

![AU Aegis Architecture Diagram](architecture.svg)

## High-Level Component Diagram

```mermaid
flowchart LR
  subgraph Client["Client Surfaces"]
    UI["Web Console (static/index.html)"]
    TEL["Twilio / Exotel Webhook"]
  end

  subgraph Edge["FastAPI Gateway (app/main.py)"]
    GW["Request ID · Rate Limit · CORS\nBody/MIME Checks · Role Auth"]
  end

  subgraph Modules["Four Domain Modules"]
    M1["Module 1: Ask AU (app/chat.py)\nHybrid RAG · SSE · Link Check · Multilingual"]
    M2["Module 2: IPO Desk (app/ipo.py)\npdfplumber · Unit Norm · .docx/.xlsx · Maker-Checker"]
    M3["Module 3: Phone Agent (app/voice.py)\nAudio ASR · Spoken Digits · Policy Auth Ladder"]
    M4["Module 4: Security (app/security.py)\nLookalikes · crt.sh/DNS · CycloneDX SBOM · SVG Graph"]
  end

  subgraph Core["Shared Core & Persistence"]
    BR["app/brain.py\nPII Masking · Injection Screen\nGemini Retry/Timeout · Disk Vector Cache"]
    ST["app/store.py (SQLite)\nEvents · Audit Log · Sessions · IPO Drafts"]
    GEM["Google Gemini API\ngemini-3.5-flash-lite · gemini-embedding-001"]
  end

  UI --> GW
  TEL --> GW
  GW --> M1 & M2 & M3 & M4
  M1 & M2 & M3 & M4 --> BR
  BR --> ST
  BR -.-> GEM
```

## Connected Loops

```mermaid
flowchart TB
  SEC["Module 4: Security Intel"] -- "threat.phishing_domain_detected" --> CHAT["Module 1: Ask AU\nShows red fraud banner & flags bare domains"]
  SEC -- "active_campaign() == True" --> VOICE["Module 3: Phone Agent\nRequires L2 + secret step-up before card block"]
  SEC -- "recent_events() cyber signals" --> IPO["Module 2: IPO Desk\nPopulates Cyber & Third-Party Risk Lens"]
  CUST["Customer Suspicious SMS Report"] -- "report.suspicious_sms" --> SEC
```

1. **Security → Chat (`threat.phishing_domain_detected`)**: When a live lookalike is detected or simulated, an active campaign banner appears immediately across the UI and `chat.link_check()` marks that domain as being on the active fraud list.
2. **Security → Voice (`active_campaign()`)**: During an active phishing campaign, sensitive voice actions such as `block_card` automatically escalate from L2 (`OTP + PIN`) to an additional `stepup` knowledge check before executing.
3. **Customer Reports → Security (`report.suspicious_sms`)**: Suspicious URLs or SMS messages submitted through the report endpoint flow into the persistent event bus and audit log for investigation.
4. **Security → IPO Due Diligence (`cyber_signals`)**: Brand-matching threat events from the event bus are injected into generated IPO notes under **Key Risks & Cyber / Third-Party Lens** (and explicitly note when none are active).
