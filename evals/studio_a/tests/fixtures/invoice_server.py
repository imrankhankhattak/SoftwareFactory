"""The fixture invoice app: static pages plus a tiny invoice store.

POST /api/invoices {"supplier", "number", "amount", "pin_len"} stores an invoice (in memory).
GET  /api/invoices returns them, oldest first. Every GET path is appended to REQUESTS.
Run by hand: python invoice_server.py [port]   (default 8001)
"""
import functools
import http.server
import json
import sys
import threading
from pathlib import Path

APP_DIR = Path(__file__).parent / "invoice_app"
REQUESTS: list[str] = []
INVOICES: list[dict] = []
_lock = threading.Lock()


class InvoiceHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        REQUESTS.append(self.path)
        if self.path.split("?")[0] == "/api/invoices":
            with _lock:
                return self._json(200, list(INVOICES))
        super().do_GET()

    def do_POST(self):
        if self.path != "/api/invoices":
            return self._json(404, {"detail": "not found"})
        try:
            inv = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self._json(400, {"detail": "bad json"})
        supplier = str(inv.get("supplier", "")).strip()
        number = str(inv.get("number", "")).strip()
        amount = str(inv.get("amount", "")).strip()
        if not supplier or not number or not amount:
            return self._json(400, {"detail": "supplier, number and amount are required"})
        rec = {"supplier": supplier, "number": number, "amount": amount, "pin_len": int(inv.get("pin_len") or 0)}
        with _lock:
            INVOICES.append(rec)
        self._json(201, rec)


def make_server(port: int, host: str = "127.0.0.1"):
    handler = functools.partial(InvoiceHandler, directory=str(APP_DIR))
    return http.server.ThreadingHTTPServer((host, port), handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    print(f"invoice app: http://127.0.0.1:{port}/index.html", flush=True)
    make_server(port).serve_forever()
