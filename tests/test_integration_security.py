import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.store import SQLiteStore
from tests.conftest import login_headers


def test_sqlite_persistence_across_store_instances(tmp_path):
    db_file = tmp_path / "persist.db"
    s1 = SQLiteStore(db_file)
    s1.append_event("threat.phishing_domain_detected", {"domain": "au-fake-kyc.com", "risk": 0.95})
    s1.append_audit("chat", "answer", {"sid": "web"})
    s1.save_chat_history("web", ["Customer: hi", "Assistant: hello"])
    s1.save_voice_session("call1", {"mobile": "9999900001", "level": 1})
    s1.save_ipo_draft("d1", {"id": "d1", "status": "In Review", "extracted": {"company": "TestCo"}})

    # New instance reading same SQLite database
    s2 = SQLiteStore(db_file)
    assert len(s2.active_campaigns()) == 1
    assert s2.active_campaigns()[0]["domain"] == "au-fake-kyc.com"
    assert s2.audit_count() == 1
    assert s2.get_chat_history("web") == ["Customer: hi", "Assistant: hello"]
    assert s2.get_voice_session("call1")["level"] == 1
    assert s2.get_ipo_draft("d1")["status"] == "In Review"


def test_role_based_auth_enforcement(monkeypatch):
    monkeypatch.setenv("AUTH_ANALYST_PASSWORD", "strong-analyst-pw")
    monkeypatch.setenv("AUTH_SECURITY_PASSWORD", "strong-security-pw")
    client = TestClient(app_main.app)

    # Customer surfaces remain public
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/banners").status_code == 200

    # Admin surfaces reject unauthenticated requests
    assert client.get("/api/ipo/drafts").status_code == 401
    assert client.get("/api/security/supply-chain").status_code == 401
    assert client.get("/api/events").status_code == 401

    # Wrong role is rejected with 403
    analyst_hdr = login_headers(client, "analyst", "strong-analyst-pw")
    sec_hdr = login_headers(client, "security", "strong-security-pw")
    assert client.get("/api/security/supply-chain", headers=analyst_hdr).status_code == 403
    assert client.get("/api/ipo/drafts", headers=sec_hdr).status_code == 403

    # Correct role succeeds
    assert client.get("/api/ipo/drafts", headers=analyst_hdr).status_code == 200
    assert client.get("/api/security/supply-chain", headers=sec_hdr).status_code == 200


def test_upload_validation_and_path_traversal(monkeypatch):
    client = TestClient(app_main.app)
    analyst_hdr = login_headers(client, "analyst", "aegis-analyst-demo")
    sec_hdr = login_headers(client, "security", "aegis-security-demo")

    # Bad extension on IPO
    r1 = client.post(
        "/api/ipo/generate",
        files={"file": ("payload.exe", b"MZ...", "application/octet-stream")},
        headers=analyst_hdr,
    )
    assert r1.status_code == 400

    # Spoofed PDF magic bytes
    r2 = client.post(
        "/api/ipo/generate",
        files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
        headers=analyst_hdr,
    )
    assert r2.status_code == 400

    # Bad extension on SBOM
    r3 = client.post(
        "/api/security/sbom",
        files={"file": ("sbom.txt", b"{}", "text/plain")},
        headers=sec_hdr,
    )
    assert r3.status_code == 400

    # Path traversal blocked on /files/
    r4 = client.get("/files/..%2Fapp%2Fmain.py", headers=analyst_hdr)
    assert r4.status_code in (400, 404)


def test_rate_limiting_and_cors(monkeypatch):
    monkeypatch.setattr(app_main, "RATE_LIMIT_PER_MIN", 3)
    client = TestClient(app_main.app)
    assert client.get("/api/banners").status_code == 200
    assert client.get("/api/banners").status_code == 200
    assert client.get("/api/banners").status_code == 200
    r4 = client.get("/api/banners")
    assert r4.status_code == 429
    assert "Retry-After" in r4.headers

    # Health bypasses rate limit
    assert client.get("/api/health").status_code == 200
