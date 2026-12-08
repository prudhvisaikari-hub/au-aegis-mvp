from docx import Document
from openpyxl import load_workbook
from fastapi.testclient import TestClient

from app import brain, ipo
from app.main import app
from tests.conftest import login_headers
from tests.synthetic_drhp import build_messy_synthetic_drhp_pdf, build_synthetic_drhp_pdf, build_synthetic_drhp_text


def test_read_pages_from_synthetic_pdf_and_text():
    pdf_bytes = build_synthetic_drhp_pdf()
    pages = ipo.read_pages("synthetic_drhp.pdf", pdf_bytes)
    assert len(pages) == 4
    assert pages[0]["page"] == 1
    assert "Apex Digital Payments Ltd" in pages[0]["text"]
    assert "FY25" in pages[2]["text"]

    txt_pages = ipo.read_pages("synthetic_drhp.txt", build_synthetic_drhp_text().encode("utf-8"))
    assert len(txt_pages) == 4
    assert txt_pages[3]["page"] == 4


def test_validate_extracted_catches_anomalies():
    bad = {
        "price_band_low": 250,
        "price_band_high": 200,
        "fresh_issue_cr": 400,
        "ofs_cr": 100,
        "issue_size_cr": 800,
        "source_pages": {},
        "financials": [{"year": "FY25", "revenue_cr": 100, "ebitda_cr": 120, "pat_cr": 130}],
    }
    issues = ipo.validate_extracted(bad)
    fields = {i["field"] for i in issues}
    assert "price_band" in fields
    assert "issue_size_cr" in fields
    assert "financials.FY25" in fields
    assert "financials.FY25.source_page" in fields


def test_ipo_generate_docx_xlsx_and_maker_checker(tmp_path, monkeypatch):
    monkeypatch.setattr(ipo, "OUT", tmp_path / "outputs")
    monkeypatch.setattr(ipo, "DRAFTS_FILE", tmp_path / "outputs" / "ipo_drafts.json")

    def fake_llm(module, system, prompt, as_json=False, audio=None):
        if as_json and "price_band_low" in prompt:
            return {
                "company": "Apex Digital Payments Ltd (Synthetic Sample)",
                "business_summary": "Merchant UPI acquiring and SME settlement infrastructure.",
                "price_band_low": 190,
                "price_band_high": 200,
                "issue_size_cr": 800,
                "fresh_issue_cr": 500,
                "ofs_cr": 300,
                "shares_post_issue_cr": 10.0,
                "net_debt_cr": 60,
                "source_pages": {
                    "company": 1,
                    "business_summary": 1,
                    "price_band": 1,
                    "issue_size_cr": 1,
                    "shares_post_issue_cr": 1,
                    "net_debt_cr": 1,
                },
            }
        if as_json and "financials" in prompt:
            return {
                "unit_note": "INR crore",
                "financials": [
                    {"year": "FY23", "revenue_cr": 420.0, "ebitda_cr": 84.0, "pat_cr": 48.0, "source_page": 3},
                    {"year": "FY24", "revenue_cr": 580.0, "ebitda_cr": 128.0, "pat_cr": 78.0, "source_page": 3},
                    {"year": "FY25", "revenue_cr": 760.0, "ebitda_cr": 182.0, "pat_cr": 115.0, "source_page": 3},
                ],
            }
        if as_json and "promoters" in prompt:
            return {
                "promoters": [
                    {"name": "Ananya Rao (Synthetic)", "role": "MD & CEO", "pre_issue_pct": 42.5, "source_page": 2},
                ]
            }
        if as_json and "risks" in prompt:
            return {
                "risks": [
                    {"risk": "RBI regulatory changes", "category": "Regulatory", "source_page": 4},
                    {"risk": "Third-party switch and phishing impersonation", "category": "Cyber", "source_page": 4},
                ]
            }
        return "Summary: Apex Digital Payments shows strong revenue growth [p.3]. Key Risks: Cyber & regulatory [p.4]."

    monkeypatch.setattr(ipo, "llm", fake_llm)
    brain.publish("threat.phishing_domain_detected", {"domain": "apex-pay-kyc.com", "risk": 0.9})

    client = TestClient(app)
    hdrs = login_headers(client, "analyst", "aegis-analyst-demo")
    pdf_bytes = build_synthetic_drhp_pdf()
    r = client.post(
        "/api/ipo/generate",
        data={"peer_pe": "20", "brand": "apex", "initial_status": "Draft"},
        files={"file": ("synthetic_drhp.pdf", pdf_bytes, "application/pdf")},
        headers=hdrs,
    )
    assert r.status_code == 200
    d = r.json()
    nid = d["id"]
    assert d["status"] == "Draft"
    assert "1" in d["pages_index"] and "3" in d["pages_index"]
    assert len(d["cyber_signals"]) == 1
    assert d["valuation"]["dcf_sensitivity"]["12%"]["5%"] == d["valuation"]["dcf"]["base"]

    # Check docx & xlsx files
    docx_path = tmp_path / "outputs" / f"{nid}.docx"
    xlsx_path = tmp_path / "outputs" / f"{nid}.xlsx"
    assert docx_path.exists() and xlsx_path.exists()
    doc = Document(docx_path)
    full_docx = "\n".join(p.text for p in doc.paragraphs)
    assert "Executive Summary" in full_docx
    assert "Cyber / Third-Party Lens" in full_docx

    wb = load_workbook(xlsx_path, data_only=False)
    assert "DCF Sensitivity (WACC vs Terminal Growth)" in str(wb["Valuation"]["A11"].value)
    assert str(wb["Valuation"]["B13"].value).startswith("=")

    # Maker-checker workflow: Draft -> In Review -> Approved, and also test Reject
    r_sub = client.post(f"/api/ipo/{nid}/submit", data={"analyst": "maker1", "comment": "Ready for review"}, headers=hdrs)
    assert r_sub.status_code == 200
    assert r_sub.json()["status"] == "In Review"

    r_app = client.post(f"/api/ipo/{nid}/approve", data={"reviewer": "checker1", "comment": "Verified against p.3"}, headers=hdrs)
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "Approved"
    assert len(r_app.json()["note"]["audit_trail"]) == 3

    r_rej = client.post(f"/api/ipo/{nid}/reject", data={"reviewer": "checker2", "comment": "Re-check net debt"}, headers=hdrs)
    assert r_rej.status_code == 200
    assert r_rej.json()["status"] == "Rejected"

    # Persistence check: reload from SQLite/disk into fresh NOTES dict
    ipo.NOTES.clear()
    ipo._load_drafts()
    assert nid in ipo.NOTES
    assert ipo.NOTES[nid]["status"] == "Rejected"


def test_messy_split_table_and_lakhs_unit_normalization(tmp_path, monkeypatch):
    monkeypatch.setattr(ipo, "OUT", tmp_path / "outputs")
    monkeypatch.setattr(ipo, "DRAFTS_FILE", tmp_path / "outputs" / "ipo_drafts.json")

    pdf_bytes = build_messy_synthetic_drhp_pdf()
    pages = ipo.read_pages("messy_drhp.pdf", pdf_bytes)
    assert len(pages) == 5
    # Verify split-table continuation boost includes both page 3 and page 4 in fin_ctx
    fin_ctx = ipo._select_pages(pages, ("revenue", "ebitda", "pat", "lakhs", "restated"), max_chars=2500)
    assert "[p.3]" in fin_ctx and "[p.4]" in fin_ctx

    def fake_messy_llm(module, system, prompt, as_json=False, audio=None):
        if as_json and "price_band_low" in prompt:
            return {
                "company": "Bharat FinGrid Technologies Ltd (Synthetic)",
                "business_summary": "Core banking middleware and UPI switch.",
                "price_band_low": 140,
                "price_band_high": 150,
                "issue_size_cr": 600,
                "fresh_issue_cr": 400,
                "ofs_cr": 200,
                "shares_post_issue_cr": 12.0,
                "net_debt_cr": 45,
                "source_pages": {
                    "company": 1, "business_summary": 1, "price_band": 1,
                    "issue_size_cr": 1, "shares_post_issue_cr": 1, "net_debt_cr": 1,
                },
            }
        if as_json and "financials" in prompt:
            return {
                "unit_note": "INR lakhs",
                "financials": [
                    {"year": "FY22", "revenue_cr": 31500, "ebitda_cr": 5400, "pat_cr": 2800, "unit": "INR lakhs", "restated": True, "source_page": 3},
                    {"year": "FY23", "revenue_cr": 42000, "ebitda_cr": 8400, "pat_cr": 4800, "unit": "INR lakhs", "restated": True, "source_page": 3},
                    {"year": "FY24", "revenue_cr": 58000, "ebitda_cr": 12800, "pat_cr": 7800, "unit": "INR lakhs", "restated": True, "source_page": 4},
                    {"year": "FY25", "revenue_cr": 76500, "ebitda_cr": 18000, "pat_cr": 11400, "unit": "INR lakhs", "restated": True, "source_page": 4},
                ],
            }
        if as_json and "promoters" in prompt:
            return {"promoters": [{"name": "Meera Nair (Synthetic)", "role": "Chairperson", "pre_issue_pct": 38.0, "source_page": 2}]}
        if as_json and "risks" in prompt:
            return {"risks": [{"risk": "Third-party switch downtime", "category": "Cyber", "source_page": 5}]}
        return "Summary: Normalized lakhs to crores [p.3, p.4]."

    monkeypatch.setattr(ipo, "llm", fake_messy_llm)
    res = ipo.generate("messy_drhp.pdf", pdf_bytes, peer_pe=20.0, brand="bharatfingrid")
    # Verify lakhs -> crores normalization (76500 lakhs = 765.0 cr, 11400 lakhs = 114.0 cr)
    fy25 = res["extracted"]["financials"][-1]
    assert fy25["revenue_cr"] == 765.0
    assert fy25["ebitda_cr"] == 180.0
    assert fy25["pat_cr"] == 114.0
    assert res["valuation"]["eps"] == round(114.0 / 12.0, 2)
    assert any(v["level"] == "info" and "Normalized FY25" in v["message"] for v in res["extracted"]["validations"])

    # Verify docx explicitly states when no cyber signals are active
    doc = Document(tmp_path / "outputs" / f"{res['id']}.docx")
    full_docx = "\n".join(p.text for p in doc.paragraphs)
    assert "No active platform cyber or third-party phishing signals" in full_docx


def test_mixed_units_restated_dedup_and_brand_matching(tmp_path, monkeypatch):
    monkeypatch.setattr(ipo, "OUT", tmp_path / "outputs")
    monkeypatch.setattr(ipo, "DRAFTS_FILE", tmp_path / "outputs" / "ipo_drafts.json")

    raw = {
        "unit_note": "INR lakhs",
        "financials": [
            {"year": "FY23", "revenue_cr": 40000, "ebitda_cr": 8000, "pat_cr": 4500, "unit": "INR lakhs", "restated": False, "source_page": 3},
            {"year": "FY23 (Restated)", "revenue_cr": 42000, "ebitda_cr": 8400, "pat_cr": 4800, "unit": "INR lakhs", "restated": True, "source_page": 4},
            {"year": "FY24", "revenue_cr": 580.0, "ebitda_cr": 128.0, "pat_cr": 78.0, "unit": "INR crore", "restated": True, "source_page": 4},
        ],
    }
    norm, notes = ipo.normalize_units(raw)
    assert len(norm["financials"]) == 2
    assert norm["financials"][0]["revenue_cr"] == 420.0  # restated FY23 kept & divided by 100
    assert norm["financials"][1]["revenue_cr"] == 580.0  # explicit INR crore NOT divided by 100
    assert any("restated" in n["message"].lower() for n in notes)

    # Brand matching across spaces/hyphens for cyber lens
    assert ipo._brand_matches_event("AU Bank", {"topic": "threat.phishing_domain_detected", "domain": "au-bank-kyc-update.com"}) is True
    assert ipo._brand_matches_event("AU Bank", {"topic": "threat.phishing_domain_detected", "domain": "unrelated-shop.com"}) is False
