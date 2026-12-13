"""Moodle session authentication — cookie-based, no passwords stored.

How it works:
1. Student logs into Moodle in their browser (normal way).
2. Student runs a tiny snippet in the browser console (or uses the
   bookmarklet) that copies the MoodleSession cookie to a local file.
3. This tool reads that file and uses the cookie for API requests.

No passwords are ever stored. The cookie expires (~30 min of inactivity),
so the student just re-runs the snippet when needed.

Usage:
    from auth import MoodleAuth, save_cookie, load_cookie
    auth = MoodleAuth("https://mestre.iessanclemente.net")
    cookie = auth.ensure_session()  # reads from cookie file
"""

from __future__ import annotations

import json
import os
import stat
import time
from pathlib import Path

import requests


COOKIE_FILE = Path(__file__).parent / "session.json"

# The browser console snippet students paste to grab their cookie.
# It writes the cookie value to a file via a local helper, or just copies
# to clipboard for manual pasting.
CONSOLE_SNIPPET = """copy(document.cookie.match(/MoodleSession=([^;]+)/)?.[1] || 'NOT FOUND'); console.log('Cookie copied to clipboard!');"""

# Bookmarklet version (same thing, clickable)
BOOKMARKLET = f"javascript:{CONSOLE_SNIPPET.replace(' ', '%20')}"


def save_cookie(cookie: str, base_url: str = ""):
    """Save a session cookie to the local file with restricted permissions."""
    data = {"cookie": cookie, "base_url": base_url, "saved_at": time.time()}
    COOKIE_FILE.write_text(json.dumps(data, indent=2))
    os.chmod(COOKIE_FILE, stat.S_IRUSR | stat.S_IWUSR)


def load_cookie() -> dict | None:
    """Load the saved cookie file. Returns None if missing or expired (>1hr)."""
    if not COOKIE_FILE.exists():
        return None
    data = json.loads(COOKIE_FILE.read_text())
    # Cookies typically last 30 min; consider stale after 1 hour
    if time.time() - data.get("saved_at", 0) > 3600:
        return None
    return data


def print_setup_instructions(base_url: str):
    """Print instructions for the student to grab their cookie."""
    print(f"""
╔══════════════════════════════════════════════════════════════╗
║  HOW TO GET YOUR SESSION COOKIE (no password needed!)       ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  1. Open {base_url} in your browser and log in         ║
║                                                              ║
║  2. Press F12 → Console tab                                  ║
║                                                              ║
║  3. Paste this one-liner and press Enter:                    ║
║                                                              ║
║     {CONSOLE_SNIPPET[:50]}...
║     {CONSOLE_SNIPPET[50:]}
║                                                              ║
║  4. The cookie is now in your clipboard (Ctrl+V to paste)    ║
║     Paste it when the tool asks for it.                      ║
║                                                              ║
║  NOTE: Cookie expires after ~30 min of inactivity.           ║
║        Just re-run the snippet if the tool says expired.     ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
""")


class MoodleAuth:
    """Cookie-based session auth. No passwords stored anywhere."""

    def __init__(self, base_url: str | None = None):
        self.base_url = (base_url or "").rstrip("/")
        self._session_cookie: str | None = None
        self._cookie_expiry: float = 0
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:153.0) Gecko/20100101 Firefox/153.0",
        })

    def set_cookie(self, cookie: str):
        """Manually set a cookie (e.g., from clipboard paste or file)."""
        self._session_cookie = cookie.strip()
        self._cookie_expiry = time.time() + 1800  # assume 30 min validity
        save_cookie(self._session_cookie, self.base_url)

    def ensure_session(self) -> str:
        """Return a valid session cookie. Tries saved file first."""
        if self._session_cookie and time.time() < self._cookie_expiry:
            return self._session_cookie

        # Try loading from file
        data = load_cookie()
        if data:
            self._session_cookie = data["cookie"]
            self._cookie_expiry = time.time() + 1800  # refresh expiry on use
            return self._session_cookie

        # No cookie available — prompt user
        raise CookieMissingError(
            "No valid session cookie found. "
            "Run the browser console snippet to get one."
        )

    @property
    def session_cookie(self) -> str:
        return self.ensure_session()

    def invalidate(self):
        """Force re-read on next request."""
        self._session_cookie = None
        self._cookie_expiry = 0


class CookieMissingError(Exception):
    """Raised when no valid cookie is available."""
    pass


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage:")
        print("  python auth.py setup          — show cookie grab instructions")
        print("  python auth.py save <cookie>  — save a cookie manually")
        print("  python auth.py test           — verify saved cookie works")
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "setup":
        base_url = sys.argv[2] if len(sys.argv) > 2 else "https://mestre.iessanclemente.net"
        print_setup_instructions(base_url)

    elif cmd == "save":
        cookie = sys.argv[2]
        base_url = sys.argv[3] if len(sys.argv) > 3 else ""
        save_cookie(cookie, base_url)
        print(f"Cookie saved to {COOKIE_FILE}")

    elif cmd == "test":
        data = load_cookie()
        if not data:
            print("No valid cookie file found. Run 'python auth.py setup' first.")
            sys.exit(1)
        
        base_url = data.get("base_url", "https://mestre.iessanclemente.net")
        auth = MoodleAuth(base_url)
        auth.set_cookie(data["cookie"])
        
        # Verify by fetching dashboard
        domain = base_url.split("//")[1].split("/")[0]
        auth.session.cookies.set("MoodleSession", data["cookie"], domain=domain, path="/")
        r = auth.session.get(f"{base_url}/my/")
        if "login" in r.url:
            print("Cookie expired or invalid. Grab a new one.")
        else:
            print(f"✓ Cookie works! (HTTP {r.status_code})")
