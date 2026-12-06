"""/search contract with a stubbed retriever (no model, no Qdrant)."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from vector_rag import server
from vector_rag.config import Settings
from vector_rag.models import RetrievalResult

INFO = {"model": "m", "collection": "c", "pages_indexed": 2,
        "documents": {"FIPS-203-ML-KEM-final": "aa", "FIPS-205-SLH-DSA-final": "bb"}}


def _start(monkeypatch, seen):
    def fake_query(settings, text, k, docs):
        seen.append((text, k, docs))
        return [RetrievalResult(docs[0], 33, "p.png", 0.5, "Algorithm 9 NTT")]

    monkeypatch.setattr(server, "query", fake_query)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(Settings(), INFO))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def _post(port, body):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/search", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_search_returns_text_and_caps_k(monkeypatch):
    seen = []
    httpd = _start(monkeypatch, seen)
    status, body = _post(httpd.server_port, {"query": "NTT", "k": 50, "docs": ["FIPS-203-ML-KEM-final"]})
    assert status == 200
    assert body["results"] == [{"doc": "FIPS-203-ML-KEM-final", "page": 33, "score": 0.5,
                                "text": "Algorithm 9 NTT"}]
    assert seen == [("NTT", server.MAX_K, ["FIPS-203-ML-KEM-final"])]
    httpd.shutdown()


def test_search_refuses_missing_empty_or_unknown_documents(monkeypatch):
    seen = []
    httpd = _start(monkeypatch, seen)
    port = httpd.server_port
    assert _post(port, {"query": "NTT", "k": 5})[0] == 400
    assert _post(port, {"query": "NTT", "k": 5, "docs": []})[0] == 400
    status, body = _post(port, {"query": "NTT", "docs": ["FIPS-204-ML-DSA-draft"]})
    assert status == 400 and "unknown" in body["error"]["message"]
    assert _post(port, {"query": " ", "docs": ["FIPS-203-ML-KEM-final"]})[0] == 400
    assert seen == []  # nothing reached the retriever
    httpd.shutdown()


def test_search_can_return_the_page_image_scaled(monkeypatch, tmp_path):
    import base64
    import hashlib
    import io

    from PIL import Image

    settings = Settings(data_dir=tmp_path)
    settings.image_dir.mkdir(parents=True)
    Image.new("RGB", (1700, 2200), "white").save(settings.image_dir / "FIPS-203-ML-KEM-final_p33.png")
    monkeypatch.setattr(server, "query", lambda s, t, k, d: [
        RetrievalResult("FIPS-203-ML-KEM-final", 33, "p.png", 0.5, "text")])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(settings, INFO))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    body = {"query": "NTT", "k": 1, "docs": ["FIPS-203-ML-KEM-final"], "image": True}
    status, reply = _post(httpd.server_port, body)
    image = reply["results"][0]["image"]
    data = base64.b64decode(image["b64"])
    assert status == 200 and image["mime"] == "image/png"
    assert max(image["width"], image["height"]) == server.IMAGE_LONG_EDGE
    assert Image.open(io.BytesIO(data)).size == (image["width"], image["height"])
    assert hashlib.sha256(data).hexdigest() == image["sha256"]
    assert "image" not in _post(httpd.server_port, dict(body, image=False))[1]["results"][0]
    httpd.shutdown()
