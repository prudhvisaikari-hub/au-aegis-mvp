import json
from types import SimpleNamespace
from fastapi.testclient import TestClient

from app import security
from app.main import app
from tests.conftest import login_headers


def test_domain_validation_blocks_ssrf_and_invalid_inputs():
    assert security.validate_domain("AUBANK.IN") == "aubank.in"
    client = TestClient(app)
    hdrs = login_headers(client, "security", "aegis-security-demo")
    for bad in ("localhost", "127.0.0.1", "http://aubank.in", "internal.local", "169.254.169.254"):
        r = client.post("/api/security/scan", json={"domain": bad, "dns": False}, headers=hdrs)
        assert r.status_code == 400


def test_ct_lookup_and_dns_inventory(monkeypatch):
    class FakeResp:
        status_code = 200

        def json(self):
            return [
                {"name_value": "www.aubank.in\n*.aubank.in"},
                {"name_value": "netbanking.aubank.in"},
                {"name_value": "evil.com"},
            ]

    monkeypatch.setattr(security.requests, "get", lambda *a, **kw: FakeResp())
    monkeypatch.setattr(
        security,
        "dns_records",
        lambda host: {"A": ["1.2.3.4"], "MX": ["mx.aubank.in"], "NS": ["ns1.aubank.in"], "TXT": ["v=spf1"]},
    )
    inv = security.domain_inventory("aubank.in", check_dns=True, check_ct=True)
    assert inv["ct"]["ct_ok"] is True
    assert "netbanking.aubank.in" in inv["ct"]["subdomains"]
    assert "evil.com" not in inv["ct"]["subdomains"]
    assert any(r["host"] == "netbanking.aubank.in" and r["A"] == ["1.2.3.4"] for r in inv["records"])

    # Graceful timeout fallback
    def fail_get(*a, **kw):
        raise TimeoutError("timed out")

    monkeypatch.setattr(security.requests, "get", fail_get)
    ct_fail = security.ct_subdomains("aubank.in")
    assert ct_fail["ct_ok"] is False
    assert ct_fail["subdomains"] == []


def test_page_similarity_and_private_ip_block(monkeypatch):
    # Private IP must be blocked from fetching
    assert security._is_public_ip("127.0.0.1") is False
    assert security._is_public_ip("10.0.0.5") is False
    assert security._is_public_ip("169.254.169.254") is False
    assert security._is_public_ip("8.8.8.8") is True

    monkeypatch.setattr(
        security,
        "_safe_fetch_page",
        lambda d: ("AU Bank KYC Update", "AU Bank official KYC update enter OTP and card")
        if "kyc" in d
        else ("AU Bank", "AU Bank official website"),
    )
    ps = security.page_similarity(
        "au-bank-kyc.in",
        "aubank.in",
        official_page=("AU Bank KYC Portal", "AU Bank official KYC update website"),
    )
    assert ps["page_similarity"] > 0.5
    s_with_page = security.score("au-bank-kyc.in", "aubank.in", live=True, page_sim=ps["page_similarity"])
    s_no_page = security.score("au-bank-kyc.in", "aubank.in", live=True, page_sim=0.0)
    assert s_with_page >= 0.6 and s_no_page >= 0.6


def test_cyclonedx_sbom_platform_deps_graph_and_tickets_export(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "ROOT", tmp_path)
    (tmp_path / "data").mkdir(parents=True)
    # Copy cve_catalog & vendors to tmp_path so tests are isolated
    real_root = security.Path(__file__).resolve().parent.parent
    (tmp_path / "data" / "cve_catalog.json").write_text(
        (real_root / "data" / "cve_catalog.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (tmp_path / "data" / "vendors.json").write_text(
        (real_root / "data" / "vendors.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    security.reset_sbom()

    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "metadata": {"component": {"name": "AU Mobile Gateway"}},
        "components": [
            {
                "name": "log4j-core",
                "version": "2.14",
                "supplier": {"name": "Apache Foundation"},
                "properties": [{"name": "internet_facing", "value": "1"}, {"name": "criticality", "value": "1.0"}],
            },
            {
                "name": "requests",
                "version": "2.30.0",
                "supplier": {"name": "PSF"},
            },
        ],
    }

    client = TestClient(app)
    hdrs = login_headers(client, "security", "aegis-security-demo")
    r_up = client.post(
        "/api/security/sbom",
        files={"file": ("sbom.json", json.dumps(sbom).encode("utf-8"), "application/json")},
        headers=hdrs,
    )
    assert r_up.status_code == 200
    items = r_up.json()["items"]
    assert any(i["cve"] == "CVE-2021-44228" and i["category"] == "sbom" for i in items)
    assert any(i["category"] == "platform" and "Gemini" in i["vendor"] for i in items)

    # Graph contains asset -> software -> cve and asset -> vendor -> fourth_party
    r_gr = client.get("/api/security/graph", headers=hdrs)
    assert r_gr.status_code == 200
    gr = r_gr.json()
    kinds = {n["kind"] for n in gr["nodes"]}
    assert {"asset", "vendor", "fourth_party", "software", "cve"} <= kinds
    assert len(gr["edges"]) >= 4

    # Structured JSON & CSV ticket exports
    r_tk = client.get("/api/security/tickets", headers=hdrs)
    assert r_tk.status_code == 200
    tks = r_tk.json()["tickets"]
    assert len(tks) >= 1
    assert {"id", "title", "impact", "steps", "owner", "priority"} <= set(tks[0].keys())

    r_csv = client.get("/api/security/tickets/export?fmt=csv", headers=hdrs)
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    assert "CVE-2021-44228" in r_csv.text

    r_json = client.get("/api/security/tickets/export?fmt=json", headers=hdrs)
    assert r_json.status_code == 200
    assert "tickets" in r_json.json()
    security.reset_sbom()
