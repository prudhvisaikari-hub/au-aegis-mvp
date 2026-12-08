import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def reset_in_memory_state(tmp_path_factory, monkeypatch):
    from app import auth, brain, chat, voice, ipo, main
    from app.store import SQLiteStore
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AUTH_ANALYST_PASSWORD", "aegis-analyst-demo")
    monkeypatch.setenv("AUTH_SECURITY_PASSWORD", "aegis-security-demo")
    test_db = tmp_path_factory.mktemp("db") / "test_aegis.db"
    test_store = SQLiteStore(test_db)
    brain.STORE = test_store
    chat.STORE = test_store
    voice.STORE = test_store
    ipo.STORE = test_store
    brain.EVENTS.clear()
    brain.AUDIT.clear()
    chat.HIST.clear()
    voice.SESS.clear()
    voice.CUSTOMERS["9999900001"]["blocked"] = False
    ipo.NOTES.clear()
    main._RATE_BUCKETS.clear()
    auth._FAILED_LOGINS.clear()
    brain.reload_kb()
    yield
    brain.reload_kb()


def login_headers(client, username: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
