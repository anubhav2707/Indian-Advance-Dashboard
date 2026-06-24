#!/usr/bin/env python3
"""Serve the built React app with small local proxies.

This is a fallback when Vite dev/preview is unavailable. It serves
frontend/dist, falls back to index.html for SPA routes, and forwards /api/*
requests to the FastAPI backend plus /impact-engine/* requests to the
standalone research impact service.
"""

from __future__ import annotations

import argparse
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"


class Handler(BaseHTTPRequestHandler):
    backend = "http://127.0.0.1:8001"
    impact_backend = "http://127.0.0.1:8080"

    def do_GET(self):
        if self.path.startswith("/api/") or self.path.startswith("/impact-engine/"):
            self._proxy()
            return
        self._serve_static()

    def do_POST(self):
        self._proxy()

    def do_PUT(self):
        self._proxy()

    def do_PATCH(self):
        self._proxy()

    def do_DELETE(self):
        self._proxy()

    def _serve_static(self):
        rel = self.path.split("?", 1)[0].lstrip("/")
        target = (DIST / rel).resolve() if rel else DIST / "index.html"
        if not str(target).startswith(str(DIST.resolve())):
            self.send_error(403)
            return
        if not target.exists() or target.is_dir():
            target = DIST / "index.html"
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        if self.path.startswith("/impact-engine/"):
            upstream = self.impact_backend
            upstream_path = self.path.replace("/impact-engine", "", 1)
        else:
            upstream = self.backend
            upstream_path = self.path
        url = f"{upstream}{upstream_path}"
        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() not in {"host", "content-length", "connection", "accept-encoding"}
        }
        req = Request(url, data=body, headers=headers, method=self.command)
        try:
            with urlopen(req, timeout=120) as resp:
                data = resp.read()
                self.send_response(resp.status)
                for key, value in resp.headers.items():
                    if key.lower() not in {"transfer-encoding", "connection", "content-encoding"}:
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except HTTPError as exc:
            data = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", exc.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except URLError as exc:
            data = f'{{"error":"backend unavailable","detail":"{exc}"}}'.encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--backend", default=os.environ.get("API_URL", "http://127.0.0.1:8001"))
    parser.add_argument("--impact-backend", default=os.environ.get("IMPACT_ENGINE_URL", "http://127.0.0.1:8080"))
    args = parser.parse_args()

    if not (DIST / "index.html").exists():
        raise SystemExit("frontend/dist/index.html not found. Run: cd frontend && npm run build")

    Handler.backend = args.backend.rstrip("/")
    Handler.impact_backend = args.impact_backend.rstrip("/")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Serving {DIST} on http://{args.host}:{args.port}")
    print(f"Proxying /api to {Handler.backend}")
    print(f"Proxying /impact-engine to {Handler.impact_backend}")
    server.serve_forever()


if __name__ == "__main__":
    main()
