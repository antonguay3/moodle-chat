"""Local HTTP server that receives MoodleSession cookies from the browser extension.

The Firefox extension POSTs cookies here whenever it detects a change.
This script saves them to session.json so the chat tool can use them.

Run this in the background while chatting:
    .venv/bin/python cookie_server.py

It listens on localhost:9847 and writes received cookies to session.json.
"""

from __future__ import annotations

import json
import os
import sys
import stat
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

SESSION_FILE = Path(__file__).parent / "session.json"
PORT = 9847


class CookieHandler(BaseHTTPRequestHandler):
    """Handles POST /cookie from the browser extension."""

    def do_POST(self):
        if self.path != "/cookie":
            self.send_response(404)
            self.end_headers()
            return

        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)

        try:
            data = json.loads(body)
            cookie = data.get("cookie", "")
            domain = data.get("domain", "")

            if not cookie:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b'{"error": "no cookie"}')
                return

            # Save to session.json with restricted permissions
            session_data = {
                "cookie": cookie,
                "base_url": f"https://{domain}" if domain else "",
                "saved_at": time.time(),
                "source": "extension",
            }
            SESSION_FILE.write_text(json.dumps(session_data, indent=2))
            os.chmod(SESSION_FILE, stat.S_IRUSR | stat.S_IWUSR)

            print(f"[{time.strftime('%H:%M:%S')}] Cookie received and saved ({cookie[:16]}...)")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b'{"status": "ok"}')

        except (json.JSONDecodeError, KeyError) as e:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode())

    def do_OPTIONS(self):
        """Handle CORS preflight from the extension."""
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        """Health check endpoint."""
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        # Show current cookie status
        if SESSION_FILE.exists():
            data = json.loads(SESSION_FILE.read_text())
            age = time.time() - data.get("saved_at", 0)
            self.wfile.write(json.dumps({
                "status": "running",
                "cookie_age_seconds": int(age),
            }).encode())
        else:
            self.wfile.write(b'{"status": "running", "cookie": null}')

    def log_message(self, format, *args):
        """Suppress default request logging (too noisy)."""
        pass


def main():
    try:
        server = HTTPServer(("127.0.0.1", PORT), CookieHandler)
    except OSError as e:
        if "Address already in use" in str(e):
            print(f"Port {PORT} is already in use. Kill the old process first:")
            print(f"  fuser -k {PORT}/tcp")
            sys.exit(1)
        raise
    
    print(f"Cookie server listening on http://127.0.0.1:{PORT}")
    print(f"Waiting for cookies from the browser extension...")
    print(f"(Press Ctrl+C to stop)")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
