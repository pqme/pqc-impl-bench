"""HTTP search service for the benchmark gateway (stdlib only).

POST /search {"query": str, "k": int, "docs": [doc_id, ...], "image": bool} -> {"results":
[{doc, page, score, text, image?}]}. ``docs`` is required and non-empty, so a search never spans
documents outside the task. With ``image`` each hit carries the page as a PNG (base64), scaled
to at most IMAGE_LONG_EDGE pixels. GET /info reports the model, collection and each indexed PDF's
sha256; GET /health.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

from .config import Settings
from .retrieve import _get_embedder, query
from .store import PageStore

MAX_K = 10
IMAGE_LONG_EDGE = 1568  # Anthropic's largest size before it downscales; keeps subscripts legible


def page_image(settings: Settings, doc: str, page: int) -> dict:
    path = settings.image_dir / f"{doc}_p{page}.png"
    with Image.open(path) as img:
        img = img.convert("L")  # grayscale halves the bytes; the pages are black and white
        img.thumbnail((IMAGE_LONG_EDGE, IMAGE_LONG_EDGE))
        buffer = io.BytesIO()
        img.save(buffer, format="PNG", optimize=True)
        width, height = img.size
    data = buffer.getvalue()
    return {"mime": "image/png", "width": width, "height": height,
            "sha256": hashlib.sha256(data).hexdigest(), "b64": base64.b64encode(data).decode()}
_LOCK = threading.Lock()  # one query at a time: the embedder is not thread-safe


def corpus_info(settings: Settings) -> dict:
    docs = {
        pdf.stem: hashlib.sha256(pdf.read_bytes()).hexdigest()
        for pdf in sorted(settings.corpus_dir.glob("*.pdf"))
    }
    store = PageStore(settings.qdrant_url, settings.qdrant_api_key, settings.qdrant_collection)
    return {
        "model": settings.colpali_model,
        "model_revision": settings.colpali_revision,
        "base_model": settings.colpali_base_model,
        "base_model_revision": settings.colpali_base_revision,
        "dtype": "bfloat16",
        "collection": settings.qdrant_collection,
        "pages_indexed": store.count(),
        "documents": docs,
    }


def make_handler(settings: Settings, info: dict) -> type[BaseHTTPRequestHandler]:
    known = set(info["documents"])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            print(f"{self.address_string()} {fmt % args}", flush=True)

        def _reply(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: int, message: str) -> None:
            self._reply(status, {"error": {"message": message, "code": status}})

        def do_GET(self) -> None:
            if self.path == "/health":
                self._reply(200, {"status": "ok"})
            elif self.path == "/info":
                self._reply(200, info)
            else:
                self._error(404, "not found")

        def do_POST(self) -> None:
            if self.path != "/search":
                self._error(404, "not found")
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                text = str(body["query"]).strip()
                k = int(body.get("k", 5))
                docs = [str(d) for d in body["docs"]]
                with_image = bool(body.get("image", False))
            except (ValueError, KeyError, TypeError):
                self._error(400, "expected {query, k, docs}")
                return
            if not text or not docs:
                self._error(400, "query and docs must be non-empty")
                return
            unknown = sorted(set(docs) - known)
            if unknown:
                self._error(400, f"unknown documents: {unknown}")
                return
            k = max(1, min(k, MAX_K))
            with _LOCK:
                hits = query(settings, text, k, docs)
            results = []
            for h in hits:
                hit = {"doc": h.doc_id, "page": h.page_num, "score": h.score, "text": h.text}
                if with_image:
                    hit["image"] = page_image(settings, h.doc_id, h.page_num)
                results.append(hit)
            self._reply(200, {"results": results})

    return Handler


def serve(settings: Settings, host: str, port: int) -> None:
    info = corpus_info(settings)
    if info["pages_indexed"] == 0:
        raise SystemExit("the collection is empty; run `vector-rag ingest` first")
    _get_embedder(settings)  # load the model before accepting requests
    server = ThreadingHTTPServer((host, port), make_handler(settings, info))
    print(f"serving {info['pages_indexed']} pages on http://{host}:{port}", flush=True)
    server.serve_forever()
