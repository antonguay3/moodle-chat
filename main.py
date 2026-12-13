"""Moodle Groupchat — single entry point for the standalone binary.

Runs both the cookie server (background thread) and the chat UI together.
This is what PyInstaller bundles into one executable.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path


def start_cookie_server():
    """Run the cookie server in a background thread."""
    from http.server import HTTPServer
    from cookie_server import CookieHandler, PORT
    
    server = HTTPServer(("127.0.0.1", PORT), CookieHandler)
    server.serve_forever()


def main():
    # Start cookie server in background thread
    server_thread = threading.Thread(target=start_cookie_server, daemon=True)
    server_thread.start()
    time.sleep(0.3)  # Give it a moment to bind

    # Now run the chat UI
    from chat_ui import ChatApp
    
    config_path = "config.json"
    app = ChatApp(config_path)
    
    if "--init" in sys.argv or not Path(config_path).exists():
        app.setup()
        # After setup, run the main loop
        app.run()
    else:
        app.run()


if __name__ == "__main__":
    main()
