"""本機雲端骨架。只聽指定位址，不把用戶內容寫進磁碟。"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from itsmyline.cloud.filter_service import filter_message
from itsmyline.contract import SCHEMA_VERSION, ContractError, validate_line_message

MAX_BODY = 1_048_576


class _Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class FilterHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        if urlparse(self.path).path == "/health":
            self._send(
                200,
                {
                    "status": "ok",
                    "persists_user_content": False,
                    "schema_version": SCHEMA_VERSION,
                },
            )
            return
        self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/v1/filter":
            self._send(404, {"error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError:
            self._send(400, {"error": "invalid_json"})
            return
        if length > MAX_BODY:
            self._send(413, {"error": "body_too_large"})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"error": "invalid_json"})
            return
        if not isinstance(payload, dict):
            self._send(400, {"error": "invalid_input", "details": ["$: 型別應為 object"]})
            return
        errors = validate_line_message(payload)
        if errors:
            self._send(400, {"error": "invalid_input", "details": errors})
            return
        try:
            result = filter_message(payload)
        except ContractError:
            sys.stderr.write("cloud contract_violation\n")
            self._send(500, {"error": "contract_violation"})
            return
        except Exception as exc:
            sys.stderr.write(f"cloud filter_failed {type(exc).__name__}\n")
            self._send(500, {"error": "filter_failed"})
            return
        self._send(200, result)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("cloud %s\n" % (fmt % args))

    def _send(self, status: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="it-s-my-line 雲端過濾")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    httpd = _Server((args.host, args.port), FilterHandler)
    host, port = httpd.server_address[:2]
    print(f"LISTENING {host} {port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
