#!/bin/bash
# Moodle Groupchat — starts cookie server + chat UI
# The browser extension sends cookies automatically to the local server.
cd "$(dirname "$0")"

# Start cookie server in background
.venv/bin/python cookie_server.py &
SERVER_PID=$!

# Trap ctrl-c to also kill the server
trap "kill $SERVER_PID 2>/dev/null" EXIT

# Give server a moment to start
sleep 0.5

# Run the chat UI (first time: --init, otherwise just run)
if [ ! -f config.json ]; then
    .venv/bin/python chat_ui.py --init
else
    .venv/bin/python chat_ui.py
fi
