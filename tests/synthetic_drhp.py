"""Synthetic DRHP PDF/text generator for offline testing and demos.

All figures and company details are 100% synthetic and clearly labeled as such.
"""
import io
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


SYNTHETIC_PAGES = [
    (
        "SYNTHETIC SAMPLE DOCUMENT - NOT A REAL DRHP\n"
        "DRAFT RED HERRING PROSPECTUS (SYNTHETIC TEST FIXTURE)\n"
        "Company: Apex Digital Payments Ltd (Synthetic Sample)\n"
        "Price Band: INR 190 to INR 200 per equity share\n"
        "Total Issue Size: INR 800 crore (Fresh Issue: INR 500 crore; Offer for Sale: INR 300 crore)\n"
        "Post-Issue Equity Shares: 10.0 crore shares\n"
        "Net Debt (pre-issue): INR 60 crore\n"
        "Business Summary: Provides merchant UPI acquiring and SME settlement infrastructure across Tier-2 cities."
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - NOT A REAL DRHP\n"
        "SECTION II: BUSINESS OVERVIEW AND PROMOTERS\n"
        "Promoter 1: Ananya Rao (Synthetic), Managing Director & CEO, Pre-issue holding 42.5%\n"
        "Promoter 2: Vikram Mehta (Synthetic), Co-Founder & CTO, Pre-issue holding 18.0%\n"
        "The company processes digital merchant settlements and maintains PCI-DSS controls."
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - NOT A REAL DRHP\n"
        "SECTION III: RESTATED CONSOLIDATED FINANCIALS (All amounts in INR crore)\n"
        "Year | Revenue (INR cr) | EBITDA (INR cr) | PAT (INR cr)\n"
        "FY23 | 420.0 | 84.0 | 48.0\n"
        "FY24 | 580.0 | 128.0 | 78.0\n"
        "FY25 | 760.0 | 182.0 | 115.0\n"
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - NOT A REAL DRHP\n"
        "SECTION IV: KEY RISK FACTORS\n"
        "1. Regulatory Risk: Changes in RBI payment aggregator guidelines may raise compliance costs.\n"
        "2. Cyber & Third-Party Risk: Reliance on cloud hosting and third-party switch vendors exposes operations to outages or phishing impersonation.\n"
        "3. Concentration Risk: Top 10 merchants contribute 34% of gross payment volume."
    ),
]


def build_synthetic_drhp_text() -> str:
    return "\n\n".join(f"[p.{i+1}] {txt}" for i, txt in enumerate(SYNTHETIC_PAGES))


def build_synthetic_drhp_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4
    for i, page_text in enumerate(SYNTHETIC_PAGES):
        y = height - 60
        for line in page_text.splitlines():
            c.drawString(48, y, line)
            y -= 18
        c.drawString(48, 30, f"Synthetic DRHP Page {i+1}")
        c.showPage()
    c.save()
    return buf.getvalue()


MESSY_SYNTHETIC_PAGES = [
    (
        "SYNTHETIC SAMPLE DOCUMENT - MESSY MULTI-COLUMN FIXTURE",
        [
            ("Company: Bharat FinGrid Technologies Ltd (Synthetic)", "Book Running Lead Manager: Sample Capital Advisors"),
            ("Price Band: INR 140 to INR 150 per share", "Issue Size: INR 600 crore (Fresh 400 cr / OFS 200 cr)"),
            ("Post-Issue Shares: 12.0 crore", "Pre-issue Net Debt: INR 45 crore"),
            ("Business: Core banking middleware and UPI switch.", "Registered Office: Jaipur, Rajasthan (Synthetic)"),
        ],
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - PROMOTERS & SHAREHOLDING",
        [
            ("Promoter 1: Meera Nair (Synthetic) — Chairperson", "Pre-issue Shareholding: 38.0%"),
            ("Promoter 2: Rohan Kulkarni (Synthetic) — MD & CEO", "Pre-issue Shareholding: 24.5%"),
            ("Employee Stock Option Pool: 4.0%", "Public Shareholders: 33.5%"),
        ],
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - RESTATED FINANCIALS PART 1 (IN INR LAKHS)",
        [
            ("Note: Figures on this page are reported in INR lakhs", "Audit Status: Restated Consolidated"),
            ("FY22 | Revenue: 31,500 lakhs | EBITDA: 5,400 lakhs | PAT: 2,800 lakhs", ""),
            ("FY23 | Revenue: 42,000 lakhs | EBITDA: 8,400 lakhs | PAT: 4,800 lakhs", "(Table continues on next page...)"),
        ],
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - RESTATED FINANCIALS PART 2 (CONTINUED IN INR LAKHS)",
        [
            ("Continued from Page 3 — Restated Consolidated (INR lakhs)", "100 lakhs = 1 crore"),
            ("FY24 | Revenue: 58,000 lakhs | EBITDA: 12,800 lakhs | PAT: 7,800 lakhs", "Restated for accounting policy change"),
            ("FY25 | Revenue: 76,500 lakhs | EBITDA: 18,000 lakhs | PAT: 11,400 lakhs", "Latest audited restated year"),
        ],
    ),
    (
        "SYNTHETIC SAMPLE DOCUMENT - RISK FACTORS & LITIGATION",
        [
            ("1. Regulatory Risk: RBI digital payment rules may change.", "2. Cyber Risk: Third-party switch downtime or phishing."),
            ("3. Margin Risk: Cloud compute cost inflation.", "4. Client Concentration: Top 5 banks = 52% revenue."),
        ],
    ),
]


def build_messy_synthetic_drhp_pdf() -> bytes:
    """Generate a longer, multi-column, split-table, INR-lakhs messy synthetic PDF for stress-testing."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4
    for i, (header, rows) in enumerate(MESSY_SYNTHETIC_PAGES):
        c.drawString(40, height - 48, header)
        y = height - 80
        for left, right in rows:
            c.drawString(40, y, left[:56])
            if right:
                c.drawString(320, y, right[:46])
            y -= 22
        c.drawString(40, 30, f"Messy Synthetic Page {i+1}")
        c.showPage()
    c.save()
    return buf.getvalue()
