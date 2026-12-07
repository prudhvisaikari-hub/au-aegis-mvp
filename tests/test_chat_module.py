import json
import numpy as np
from fastapi.testclient import TestClient

from app import brain, chat
from app.main import app


def test_rag_chunking_metadata_and_overlap(tmp_path, monkeypatch):
    kb_dir = tmp_path / "data" / "kb"
    kb_dir.mkdir(parents=True)
    long_body = " ".join(f"word{i}" for i in range(250))
    (kb_dir / "sample.md").write_text(
        f"# Sample Guide\n# Source: https://www.aubank.in/sample\n\n## Long Topic\n{long_body}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(brain, "ROOT", tmp_path)
    brain.reload_kb()
    docs = brain.retrieve("Long Topic word10", k=3)
    assert len(docs) >= 2
    assert docs[0]["url"] == "https://www.aubank.in/sample"
    assert docs[0]["title"] == "Long Topic"
    assert docs[0]["src"] == "sample"
    # Verify overlap between consecutive chunks
    assert len(brain._chunks) >= 2
    words0 = set(brain._chunks[0]["text"].split())
    words1 = set(brain._chunks[1]["text"].split())
    assert len(words0 & words1) > 5


def test_rag_disk_embedding_cache(tmp_path, monkeypatch):
    kb_dir = tmp_path / "data" / "kb"
    kb_dir.mkdir(parents=True)
    (kb_dir / "kb.md").write_text(
        "# KB\n# Source: https://www.aubank.in/kb\n\n## Debit Card\nBlock your lost debit card via mobile app.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(brain, "ROOT", tmp_path)
    calls = {"n": 0}

    def fake_embed(texts):
        calls["n"] += 1
        return np.ones((len(texts), 8), dtype="float32")

    monkeypatch.setattr(brain, "_embed", fake_embed)
    brain.reload_kb()
    brain.retrieve("debit card")
    assert calls["n"] == 2  # once for chunks, once for query
    assert (tmp_path / "outputs" / "kb_cache.npz").exists()

    # Reset in-memory vectors and verify disk cache avoids re-embedding chunks
    brain.reload_kb()
    brain.retrieve("debit card")
    assert calls["n"] == 3  # only query was embedded; chunks loaded from disk


def test_language_detection():
    assert chat.detect_language("How do I block my card?") == "en-IN"
    assert chat.detect_language("मेरा डेबिट कार्ड ब्लॉक कर दो") == "hi-IN"
    assert chat.detect_language("என் டெபிட் அட்டை பிளாக் செய்யவும்") == "ta-IN"
    assert chat.detect_language("गृह कर्ज माहिती सांगा आहे का?") == "mr-IN"
    assert chat.detect_language("Mera card block kaise karu?") == "hi-Latn"


def test_chat_sse_streaming(monkeypatch):
    def fake_stream(module, system, prompt):
        assert "Hindi" in prompt
        yield "आप अपना कार्ड "
        yield "मोबाइल ऐप से ब्लॉक कर सकते हैं [1]।"

    monkeypatch.setattr(chat, "llm_stream", fake_stream)
    client = TestClient(app)
    with client.stream("POST", "/api/chat/stream", json={"sid": "s_sse", "message": "मेरा कार्ड ब्लॉक कैसे करूं?"}) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "event: meta" in body
    assert "event: chunk" in body
    assert "event: done" in body
    assert "aubank.in" in body
    assert "hi-IN" in body
