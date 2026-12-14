"""Rich TUI for the Moodle profile groupchat.

Single-group model: no room names, no room management.
Just a participant list and a shared key.

Setup asks for one of two things:
  - a shared invite string (if someone already created the group), or
  - participant IDs (creates a fresh key you then share).

Usage:
    python chat_ui.py              # uses config.json
    python chat_ui.py --init       # first-time setup
"""

from __future__ import annotations

import json
import random
import time
import argparse
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from crypto import generate_key, key_to_human, key_from_human, encrypt, decrypt, is_token
from moodle_client import MoodleClient
from auth import MoodleAuth, CookieMissingError, print_setup_instructions, load_cookie, save_cookie


console = Console()


def load_config(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def save_config(config: dict, path: str):
    with open(path, "w") as f:
        json.dump(config, f, indent=2)


def migrate_old_config(config: dict) -> dict:
    """Convert old rooms-based config to single-group format."""
    if "rooms" in config and "participants" not in config:
        rooms = config.get("rooms", {})
        if rooms:
            first = next(iter(rooms.values()))
            config["participants"] = first["participants"]
            config["key"] = first["key"]
        del config["rooms"]
    return config


class ChatApp:
    def __init__(self, config_path: str = "config.json"):
        self.config_path = Path(config_path)
        self.config = load_config(str(self.config_path)) if self.config_path.exists() else {}
        self.config = migrate_old_config(self.config)
        self.running = False
        self.my_id: int = 0
        self.client: MoodleClient | None = None
        self.participants: list[int] = []
        self.key: bytes = b""
        self.seen_tokens: dict[int, str] = {}
        self.messages: list[tuple[str, int, str]] = []  # (timestamp, user_id, message)

    # ---------- setup ----------

    def setup(self):
        """Interactive first-time setup — cookie-based, no password needed."""
        console.print(Panel("[bold]Moodle Groupchat Setup[/]", expand=False))

        # Default URL pre-filled — just press Enter if it's your school Moodle
        default_url = "https://mestre.iessanclemente.net"
        console.print(f"[dim]  (press Enter for {default_url})[/]")
        url_input = console.input("[bold]Moodle URL: [/]").strip()
        base_url = (url_input.rstrip("/") if url_input else default_url)

        # Wait for extension to deliver cookie (up to 35 seconds)
        console.print("[dim]Waiting for Firefox extension to send your session cookie...[/]")
        console.print("[dim](Make sure you're logged into Moodle and the extension is loaded)[/]\n")

        cookie = None
        for attempt in range(7):  # 7 attempts x 5 seconds = 35 seconds max
            data = load_cookie()
            if data and data.get("cookie"):
                cookie = data["cookie"]
                console.print("[green]✓ Cookie received from extension![/]")
                break
            time.sleep(5)
            console.print(f"[dim]  Still waiting... ({(attempt+1)*5}s)[/]")

        if not cookie:
            # Fallback: manual paste
            console.print("\n[yellow]Extension didn't deliver a cookie. Manual fallback:[/]\n")
            print_setup_instructions(base_url)
            cookie = console.input("[bold]Paste your MoodleSession cookie: [/]").strip()

            if not cookie:
                console.print("[red]No cookie provided. Run setup again.[/]")
                return

        # Save and verify
        auth = MoodleAuth(base_url)
        auth.set_cookie(cookie)
        save_cookie(cookie, base_url)

        self.client = MoodleClient(base_url, cookie)
        try:
            self.my_id = self.client.get_my_user_id()
            console.print(f"[green]✓ Connected! User ID: {self.my_id}[/]")
        except Exception as e:
            console.print(f"[red]Cookie invalid or expired: {e}[/]")
            return

        # Group setup: invite or create
        console.print()
        console.print("Do you have a shared invite from your group?")
        console.print("[dim](paste it, or press Enter to create a new group)[/]")
        invite = console.input("[bold]Invite: [/]").strip()

        if invite:
            try:
                args = invite.split()
                if len(args) != 2:
                    raise ValueError
                participants = [int(x.strip()) for x in args[0].split(",") if x.strip()]
                key = key_from_human(args[1])
                if self.my_id not in participants:
                    participants.append(self.my_id)
            except Exception:
                console.print("[red]Couldn't parse the invite. Creating a new group instead.[/]")
                participants, key = self._create_group()
        else:
            participants, key = self._create_group()

        config = {
            "base_url": base_url,
            "my_id": self.my_id,
            "participants": participants,
            "key": key.hex(),
            "poll_interval": 8,
        }

        save_config(config, str(self.config_path))
        console.print(f"\n[dim]Config saved to {self.config_path}[/]")
        console.print("[bold]Run ./launch.sh again to start chatting.[/]")

    def _create_group(self) -> tuple[list[int], bytes]:
        """Ask for participant IDs and generate a fresh key."""
        while True:
            participants_input = console.input("[dim]Participant IDs (comma-sep): [/]").strip()
            try:
                participants = [int(x.strip()) for x in participants_input.split(",") if x.strip()]
                if not participants:
                    raise ValueError
                break
            except ValueError:
                console.print("[red]Give me at least one valid ID, e.g. 1708,1711[/]")
        if self.my_id not in participants:
            participants.append(self.my_id)
        key = generate_key()
        console.print("\n[bold]New group created. Share this invite with your group:[/]")
        console.print(f"  [cyan]{','.join(map(str, participants))} {key_to_human(key)}[/]")
        return participants, key

    # ---------- runtime ----------

    def load_group(self):
        """Load group state from config."""
        self.my_id = self.config.get("my_id", 0)
        self.participants = self.config.get("participants", [])
        self.key = bytes.fromhex(self.config.get("key", ""))

    def connect(self):
        """Load cookie from file and create client."""
        auth = MoodleAuth(self.config["base_url"])
        try:
            cookie = auth.ensure_session()
        except CookieMissingError:
            # Wait for extension to deliver cookie
            console.print("[dim]Waiting for Firefox extension to send cookie...[/]")
            cookie = None
            for attempt in range(6):  # 30 seconds max
                data = load_cookie()
                if data and data.get("cookie"):
                    cookie = data["cookie"]
                    console.print("[green]✓ Cookie received![/]")
                    break
                time.sleep(5)

            if not cookie:
                # Fallback: manual paste
                console.print("\n[yellow]No cookie from extension. Paste manually:[/]\n")
                print_setup_instructions(self.config["base_url"])
                cookie = console.input("[bold]Paste your MoodleSession cookie: [/]").strip()
                if not cookie:
                    console.print("[red]No cookie. Exiting.[/]")
                    self.running = False
                    return

            auth.set_cookie(cookie)
            save_cookie(cookie, self.config["base_url"])

        self.client = MoodleClient(self.config["base_url"], cookie)
        self.client.my_id = self.my_id

    def poll(self) -> list[tuple[int, str]]:
        """Poll participants for new messages."""
        new_messages = []
        for pid in self.participants:
            try:
                desc = self.client.read_description(pid)
                if not desc or not is_token(desc):
                    continue  # Skip normal descriptions
                if desc == self.seen_tokens.get(pid):
                    continue  # Already seen

                self.seen_tokens[pid] = desc
                try:
                    msg = decrypt(desc, self.key)
                    new_messages.append((pid, msg))
                except ValueError:
                    pass  # Wrong key or tampered message
            except Exception:
                pass  # Network error, skip

        return new_messages

    def send_message(self, text: str):
        """Encrypt and write a message to own profile."""
        token = encrypt(text, self.key)
        self.client.write_description(token)

    def add_message(self, user_id: int, message: str):
        ts = datetime.now().strftime("%H:%M")
        self.messages.append((ts, user_id, message))
        if len(self.messages) > 100:
            self.messages = self.messages[-100:]

    def run(self):
        """Main chat loop."""
        self.load_group()
        self.connect()
        if not self.running:
            return
        self.running = True

        invite = f"{','.join(map(str, self.participants))} {key_to_human(self.key)}"

        console.print(Panel(
            f"[bold]Connected as user {self.my_id}[/]\n"
            f"Group: {len(self.participants)} participants\n"
            f"Type a message to send. /share shows the invite. /help for commands.",
            title="Moodle Groupchat",
            border_style="green"
        ))

        poll_interval = self.config.get("poll_interval", 8)
        last_poll = 0.0

        while self.running:
            # Poll on interval (non-blocking-ish: we block on input anyway,
            # so poll right before reading input)
            now = time.time()
            if now - last_poll >= poll_interval:
                for user_id, msg in self.poll():
                    self.add_message(user_id, msg)
                    console.print(f"[dim]{datetime.now().strftime('%H:%M')}[/] [bold green]#{user_id}[/]: {msg}")
                last_poll = now

            # Get input
            try:
                user_input = console.input("[bold blue]> [/]").strip()
            except (EOFError, KeyboardInterrupt):
                break

            if not user_input:
                continue

            # Commands
            if user_input.startswith("/"):
                self.handle_command(user_input, invite)
                continue

            # Send message
            try:
                self.send_message(user_input)
                self.add_message(self.my_id, user_input)
                console.print(f"[dim]{datetime.now().strftime('%H:%M')}[/] [bold blue]You[/]: {user_input}")
            except Exception as e:
                console.print(f"[red]Send failed: {e}[/]")

            # Jitter: random sleep to avoid bot-like request patterns
            time.sleep(random.uniform(0.5, 2.0))

    def handle_command(self, cmd: str, invite: str):
        """Process slash commands."""
        parts = cmd.split(maxsplit=2)
        command = parts[0].lower()

        if command in ("/quit", "/q"):
            self.running = False

        elif command == "/share":
            console.print(f"[bold]Share this invite with your group:[/]")
            console.print(f"  [cyan]{invite}[/]")

        elif command == "/key":
            console.print(f"Key: [cyan]{key_to_human(self.key)}[/]")

        elif command == "/rotate":
            new_key = generate_key()
            # Re-encrypt last message with new key (proves we have the group)
            if self.messages:
                _, _, last_msg = self.messages[-1]
                token = encrypt(last_msg, new_key)
                self.client.write_description(token)
            self.key = new_key
            self.config["key"] = new_key.hex()
            save_config(self.config, str(self.config_path))
            new_invite = f"{','.join(map(str, self.participants))} {key_to_human(new_key)}"
            console.print("[green]Key rotated![/] Share the new invite:")
            console.print(f"  [cyan]{new_invite}[/]")
            console.print("[yellow]Old messages can't be decrypted with the new key.[/]")

        elif command == "/whois":
            if len(parts) < 2:
                console.print("[yellow]Usage: /whois <username>[/]")
                return
            username = parts[1]
            console.print(f"[dim]Looking up '{username}'...[/]")
            try:
                uid = self.client.find_user_by_username(username)
                if uid:
                    console.print(f"[green]✓ {username} = user ID {uid}[/]")
                else:
                    console.print(f"[red]User '{username}' not found.[/]")
            except Exception as e:
                console.print(f"[red]Lookup failed: {e}[/]")

        elif command == "/clear":
            try:
                self.client.write_description("")
                console.print("[green]✓ Profile description cleared.[/]")
            except Exception as e:
                console.print(f"[red]Failed to clear: {e}[/]")

        elif command == "/help":
            console.print(Panel(
                "[bold]Commands:[/]\n"
                "  /share           — show the invite string to share\n"
                "  /key             — show the group key\n"
                "  /rotate          — new key (re-share the invite after)\n"
                "  /whois <user>    — look up a user ID by username\n"
                "  /clear           — clear your profile description\n"
                "  /quit            — exit\n"
                "  /help            — this help",
                title="Help",
                border_style="dim"
            ))

        else:
            console.print(f"[red]Unknown command: {command}[/]. Try /help")


def main():
    parser = argparse.ArgumentParser(description="Moodle Groupchat TUI")
    parser.add_argument("--config", default="config.json", help="Config file path")
    parser.add_argument("--init", action="store_true", help="First-time setup")
    args = parser.parse_args()

    app = ChatApp(args.config)

    if args.init or not Path(args.config).exists():
        app.setup()
    else:
        app.run()


if __name__ == "__main__":
    main()