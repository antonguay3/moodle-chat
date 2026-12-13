#!/bin/bash
# Build distributable releases of Moodle Groupchat.
# Produces two options:
#   1. moodle-groupchat.tar.gz      — source + launch.sh (needs Python)
#   2. moodle-groupchat-bin.tar.gz  — standalone binary (no Python needed)

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUTPUT="$SCRIPT_DIR/../releases"
BIN_NAME="moodle-groupchat"

mkdir -p "$OUTPUT"

info() { echo "[+] $1"; }

# --- Option 1: Source tarball (small, needs Python) ---
info "Building source release..."
BUILD_DIR="/tmp/${BIN_NAME}-src-build"
rm -rf "$BUILD_DIR" "$OUTPUT/$BIN_NAME.tar.gz"
mkdir -p "$BUILD_DIR/$BIN_NAME"

cd "$SCRIPT_DIR"
for item in *.py *.sh extension/; do
    [ -e "$item" ] && cp -r "$item" "$BUILD_DIR/$BIN_NAME/"
done
rm -f "$BUILD_DIR/$BIN_NAME/build_release.sh"
chmod +x "$BUILD_DIR/$BIN_NAME/launch.sh"

cd "$BUILD_DIR"
tar -czf "$OUTPUT/$BIN_NAME.tar.gz" "$BIN_NAME"
info "Source release: $OUTPUT/$BIN_NAME.tar.gz ($(du -h "$OUTPUT/$BIN_NAME.tar.gz" | cut -f1))"
rm -rf "$BUILD_DIR"

# --- Option 2: Standalone binary (no Python needed) ---
info "Building standalone binary..."
cd "$SCRIPT_DIR"
rm -rf build dist

.venv/bin/pyinstaller --onefile --name "$BIN_NAME" \
  --add-data "extension:extension" \
  --hidden-import=requests \
  --hidden-import=cryptography \
  --hidden-import=rich \
  --hidden-import=lz4 \
  --hidden-import=bs4 \
  main.py 2>&1 | grep -E "(Build complete|ERROR)" || true

# Package binary + extension + readme
BIN_DIR="/tmp/${BIN_NAME}-bin"
rm -rf "$BIN_DIR" "$OUTPUT/$BIN_NAME-bin.tar.gz"
mkdir -p "$BIN_DIR"

cp dist/"$BIN_NAME" "$BIN_DIR/"
cp -r extension "$BIN_DIR/"

cat > "$BIN_DIR/README.txt" << 'README'
MOODLE GROUPCHAT — STANDALONE BINARY
=====================================

What you need:
  - Linux x86_64 (any distro)
  - Firefox with the extension loaded (one-time setup below)

Setup (one time):
  1. Open Firefox → about:debugging#/runtime/this-firefox
  2. Click "Load Temporary Add-on..."
  3. Select the file: extension/manifest.json (in this folder)
  4. Log into Moodle in Firefox

Usage (every session):
  ./moodle-groupchat

  First run asks you to set up a room.
  After that, just type messages and they send/receive automatically.

Commands:
  /join <name>      — switch room
  /new <name> <ids> — create private room (comma-sep user IDs)
  /key              — show encryption key (share with group)
  /rotate           — new key (old messages unreadable without it)
  /quit             — exit

The cookie is grabbed automatically by the Firefox extension.
No passwords are stored anywhere.
README

chmod +x "$BIN_DIR/$BIN_NAME"

cd /tmp
tar -czf "$OUTPUT/$BIN_NAME-bin.tar.gz" "$(basename "$BIN_DIR")"
info "Binary release: $OUTPUT/$BIN_NAME-bin.tar.gz ($(du -h "$OUTPUT/$BIN_NAME-bin.tar.gz" | cut -f1))"
rm -rf "$BIN_DIR"

echo ""
echo "Done! Two options in $OUTPUT/:"
echo "  moodle-groupchat.tar.gz      — source (15 KB, needs Python)"
echo "  moodle-groupchat-bin.tar.gz  — binary (20 MB, click and run)"
