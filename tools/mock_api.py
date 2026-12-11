#!/usr/bin/env python3
"""Tiny stand-in for the reviews API:  GET /reviews?updated_since=..&updated_before=..&page=..&page_size=..
Serves data/api/reviews.jsonl. Set FAIL_EVERY=N to answer every Nth request with HTTP 503 (tests retries)."""
import json
import os
from bisect import bisect_left
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]


def make_server(data_path, port=8000, fail_every=0, host="127.0.0.1"):
    data = sorted((json.loads(line) for line in open(data_path, encoding="utf-8")), key=lambda r: r["updated_at"])
    keys = [r["updated_at"] for r in data]
    state = {"n": 0}

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path != "/reviews":
                return self._send(404, {"error": "not found"})
            state["n"] += 1
            if fail_every and state["n"] % fail_every == 0:
                return self._send(503, {"error": "temporarily unavailable"})
            lo = bisect_left(keys, q.get("updated_since", "0000"))
            hi = bisect_left(keys, q.get("updated_before", "9999"))
            rows = data[lo:hi]
            size, page = int(q.get("page_size", 1000)), int(q.get("page", 1))
            self._send(200, {"page": page, "total_pages": max(1, -(-len(rows) // size)), "count": len(rows),
                             "results": rows[(page - 1) * size: page * size]})

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer((host, port), H)


if __name__ == "__main__":
    path = os.getenv("REVIEWS_FILE", str(ROOT / "data" / "api" / "reviews.jsonl"))
    srv = make_server(path, int(os.getenv("PORT", "8000")), int(os.getenv("FAIL_EVERY", "0")), os.getenv("HOST", "0.0.0.0"))
    print("mock reviews API on port", srv.server_address[1], flush=True)
    srv.serve_forever()
