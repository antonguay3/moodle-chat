#!/bin/bash
# Moodle Groupchat — Single-file launcher
# Students: just download this file and run it. No setup needed.
# First run auto-installs dependencies. Subsequent runs start instantly.

set -e

# --- Config ---
APP_NAME="moodle-groupchat"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"
REQUIRED_PACKAGES="requests beautifulsoup4 cryptography lz4 rich"

# --- Colors ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

info()  { echo -e "${CYAN}[i]${NC} $1"; }
ok()    { echo -e "${GREEN}[✓]${NC} $1"; }
warn()  { echo -e "${YELLOW}[!]${NC} $1"; }
err()   { echo -e "${RED}[✗]${NC} $1"; exit 1; }

# --- Check Python ---
if ! command -v python3 &>/dev/null; then
    err "Python 3 is not installed. Install it from https://python.org or your package manager."
fi

PYTHON_VERSION=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
info "Python $PYTHON_VERSION found."

# --- First-run: create venv and install deps ---
if [ ! -d "$VENV_DIR" ]; then
    info "First run — setting up environment..."
    python3 -m venv "$VENV_DIR" 2>/dev/null || {
        err "Could not create virtual environment. Make sure python3-venv is installed."
    }
    ok "Virtual environment created."

    info "Installing dependencies (this takes ~10 seconds)..."
    "$VENV_DIR/bin/pip" install --quiet $REQUIRED_PACKAGES 2>/dev/null || {
        err "Failed to install packages. Check your internet connection."
    }
    ok "Dependencies installed."
fi

# --- Check if extension is installed ---
info ""
info "=== Moodle Groupchat ==="
info ""

# Check for Firefox extension hint
if command -v firefox &>/dev/null || command -v firefox-esr &>/dev/null; then
    warn "Make sure the Firefox extension is installed:"
    echo "    1. Open Firefox → about:debugging#/runtime/this-firefox"
    echo "    2. Click 'Load Temporary Add-on...'"
    echo "    3. Select: $SCRIPT_DIR/extension/manifest.json"
    echo ""
fi

# --- Start cookie server in background ---
info "Starting cookie server..."

# Kill any existing server on port 9847
fuser -k 9847/tcp 2>/dev/null || true
sleep 0.5

"$VENV_DIR/bin/python" "$SCRIPT_DIR/cookie_server.py" &
SERVER_PID=$!

cleanup() {
    kill $SERVER_PID 2>/dev/null
    wait $SERVER_PID 2>/dev/null
}
trap cleanup EXIT

sleep 0.5
ok "Cookie server running on localhost:9847"
info ""

# --- Run the chat UI ---
if [ ! -f "$SCRIPT_DIR/config.json" ]; then
    info "First-time setup..."
    "$VENV_DIR/bin/python" "$SCRIPT_DIR/chat_ui.py" --init
else
    "$VENV_DIR/bin/python" "$SCRIPT_DIR/chat_ui.py"
fi
