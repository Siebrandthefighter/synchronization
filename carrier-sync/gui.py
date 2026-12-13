"""Launch the local carrier synchronization instrument in a web browser."""

import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from radio import CONTROLS, simulate_view

STATIC = Path(__file__).with_name("web")
FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/scope.js": ("scope.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
compute_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, content_type="application/json", status=200):
        if content_type == "application/json":
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # The browser moved to a newer setting.

    def do_GET(self):
        if self.path == "/controls":
            return self.reply(CONTROLS)
        if self.path not in FILES:
            return self.send_error(404)
        filename, mime = FILES[self.path]
        self.reply((STATIC / filename).read_bytes(), mime)

    def do_POST(self):
        if self.path != "/simulate":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a small JSON settings object.")
            request = json.loads(self.rfile.read(size))
            with compute_lock:
                result = simulate_view(request)
        except (TypeError, KeyError, AttributeError, OverflowError):
            self.reply({"error": "Invalid simulation settings."}, status=400)
        except ValueError as exc:
            self.reply({"error": str(exc)}, status=400)
        else:
            self.reply(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="local port (automatic by default)")
    parser.add_argument("--no-browser", action="store_true", help="print URL without opening it")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Carrier Lab: {url}  (Ctrl+C to quit)", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
