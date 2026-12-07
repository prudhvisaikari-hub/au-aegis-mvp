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
