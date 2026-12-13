"""Encrypted groupchat over Moodle profile descriptions.

Each participant writes an encrypted token to their own profile description.
The tool polls all known participants, decrypts their tokens, and displays
the conversation. Sending = encrypt your message and write it to your profile.

Usage:
    python groupchat.py --config config.json
    python groupchat.py --init   (first-time setup)

Auth: uses auto-login via stored credentials (auth.py). No manual cookie
copy-pasting — the tool logs in fresh each session automatically.

Config format:
    {
        "base_url": "https://mestre.iessanclemente.net",
        "my_id": 1711,
        "participants": [1708, 1709, ...],
        "poll_interval": 5,
        "key": "<hex-encoded AES-256-GCM key>"
    }

Key management:
    Each user generates a shared AES-256-GCM key (via crypto.py) and shares
    it out-of-band with the group. The key_to_human() format makes it
    shareable as text/QR without special encoding issues.
"""

from __future__ import annotations

import json
import sys
import time
import argparse
from pathlib import Path

from crypto import generate_key, key_to_human, key_from_human, encrypt, decrypt
from moodle_client import MoodleClient
from auth import MoodleAuth


def load_config(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def run_chat(config: dict):
    # Auto-login using stored credentials
    auth = MoodleAuth(config["base_url"])
    cookie = auth.ensure_session()
    print(f"Logged in automatically (session cookie obtained).")

    client = MoodleClient(config["base_url"], cookie)
    my_id = config.get("my_id") or client.get_my_user_id()
    client.my_id = my_id

    participants = config.get("participants", [])
    poll_interval = config.get("poll_interval", 5)
    key_hex = config.get("key")  # hex-encoded AES-256-GCM key

    if not key_hex:
        print("No key in config. Generating a new one...")
        key = generate_key()
        config["key"] = key.hex()
        print(f"Share this key with your group (human-readable):")
        print(f"  {key_to_human(key)}")
        print(f"\nSaving to config file...")

    key = bytes.fromhex(key_hex)

    print(f"\n=== Moodle Groupchat ===")
    print(f"You: user {my_id}")
    print(f"Watching: {participants}")
    print(f"Polling every {poll_interval}s")
    print(f"Commands: type message to send, /quit to exit, /refresh to poll now")
    print()

    seen_tokens: dict[int, str] = {}  # user_id -> last seen token

    while True:
        # Poll all participants
        new_messages = []
        for pid in participants:
            try:
                token = client.read_description(pid)
                if token and token != seen_tokens.get(pid):
                    seen_tokens[pid] = token
                    try:
                        msg = decrypt(token, key)
                        new_messages.append((pid, msg))
                    except ValueError:
                        pass  # Not our encrypted token (or wrong key), skip silently
            except Exception as e:
                print(f"  [error reading user {pid}: {e}]")

        # Display new messages
        for pid, msg in new_messages:
            print(f"[user {pid}]: {msg}")

        # Get user input (non-blocking-ish: we just use input())
        try:
            user_input = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break

        if not user_input:
            continue
        if user_input == "/quit":
            break
        if user_input == "/refresh":
            # Force re-read all
            seen_tokens.clear()
            continue

        # Encrypt and send
        token = encrypt(user_input, key)
        try:
            client.write_description(token)
            print(f"[sent]")
        except Exception as e:
            print(f"[send failed: {e}]")


def main():
    parser = argparse.ArgumentParser(description="Moodle profile groupchat")
    parser.add_argument("--config", default="config.json", help="Path to config JSON")
    parser.add_argument("--init", action="store_true", help="Initialize a new config (generates key)")
    args = parser.parse_args()

    config_path = Path(args.config)

    if args.init or not config_path.exists():
        # Interactive setup — uses auto-login, no cookie pasting needed
        print("=== Moodle Groupchat Setup ===\n")
        base_url = input("Moodle base URL: ").strip().rstrip("/")
        username = input("Your Moodle username: ").strip()
        
        import getpass
        password = getpass.getpass("Your Moodle password: ")
        
        # Store credentials and login
        auth = MoodleAuth(base_url)
        auth.setup(username, password)
        cookie = auth.login()
        print(f"Login successful!")
        
        client = MoodleClient(base_url, cookie)
        my_id = client.get_my_user_id()
        print(f"Detected your user ID: {my_id}")
        
        participants_input = input("Participant user IDs (comma-separated): ").strip()
        participants = [int(x.strip()) for x in participants_input.split(",") if x.strip()]
        
        key = generate_key()
        
        config = {
            "base_url": base_url,
            "my_id": my_id,
            "participants": participants,
            "key": key.hex(),
            "poll_interval": 5,
        }
        
        with open(config_path, "w") as f:
            json.dump(config, f, indent=2)
        
        print(f"\nConfig saved to {config_path}")
        print(f"Your shareable key: {key_to_human(key)}")
        print("Share this key with your group out-of-band (in person, etc.)")
        print("\nRun with: python groupchat.py --config", config_path)
    else:
        config = load_config(str(config_path))
        run_chat(config)


if __name__ == "__main__":
    main()
