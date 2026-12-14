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
        console.print("[dim]format: <owner_id> <key>  (press Enter to create a new group)[/]")
        invite = console.input("[bold]Invite: [/]").strip()

        if invite:
            # Invite format: "<owner_id> <key>" — roster comes from their profile
            try:
                args = invite.split()
                if len(args) != 2:
                    raise ValueError
                owner_id = int(args[0])
                key = key_from_human(args[1])
                console.print(f"[dim]Fetching roster from user {owner_id}...[/]")
                fetched = self.fetch_roster(owner_id, key)
                if fetched is None:
                    console.print("[red]Couldn't decrypt a roster from that profile.[/]")
                    console.print("[dim]Creating a new group instead.[/]")
                    participants, key = self._create_group()
                else:
                    participants = fetched
            except Exception:
                console.print("[red]Couldn't parse the invite. Creating a new group instead.[/]")
                participants, key = self._create_group()
        else:
            participants, key = self._create_group()

        if self.my_id not in participants:
            participants.append(self.my_id)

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
        console.print("\n[bold]New group created.[/]")
        console.print(f"Group key: [cyan]{key_to_human(key)}[/]")
        console.print("[dim]After setup, run /share to publish the roster — friends join with your ID + this key.[/]")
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

    def publish_roster(self):
        """Write encrypted roster of participant IDs to own description.

        Format: R:<id>,<id>,<id> — encrypted with the group key so the admin
        only sees ciphertext. Anyone with the key can refresh it.
        """
        roster = "R:" + ",".join(str(pid) for pid in sorted(self.participants))
        token = encrypt(roster, self.key)
        self.client.write_description(token)

    def fetch_roster(self, owner_id: int, key: bytes) -> list[int] | None:
        """Read owner's description, decrypt, parse roster. None on failure."""
        desc = self.client.read_description(owner_id)
        if not desc or not is_token(desc):
            return None
        try:
            payload = decrypt(desc, key)
        except ValueError:
            return None
        if not payload.startswith("R:"):
            return None
        try:
            return [int(x.strip()) for x in payload[2:].split(",") if x.strip()]
        except ValueError:
            return None

    def run(self):
        """Main chat loop."""
        self.load_group()
        self.connect()
        if not self.running:
            return
        self.running = True

        console.print(Panel(
            f"[bold]Connected as user {self.my_id}[/]\n"
            f"Group: {len(self.participants)} participants\n"
            f"Type a message to send. /help for commands.",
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
                self.handle_command(user_input)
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

    def handle_command(self, cmd: str):
        """Process slash commands."""
        parts = cmd.split(maxsplit=2)
        command = parts[0].lower()

        if command in ("/quit", "/q"):
            self.running = False

        elif command == "/share":
            try:
                self.publish_roster()
            except Exception as e:
                console.print(f"[red]Couldn't publish roster: {e}[/]")
                return
            console.print("[green]✓ Roster published to your profile (encrypted).[/]")
            console.print("Give your friend:")
            console.print(f"  your user ID: [cyan]{self.my_id}[/]")
            console.print(f"  the key:      [cyan]{key_to_human(self.key)}[/]")
            console.print("They run: [dim]/join <your_id> <key>[/]")

        elif command == "/key":
            console.print(f"Key: [cyan]{key_to_human(self.key)}[/]")

        elif command == "/join":
            if len(parts) < 3:
                console.print("[yellow]Usage: /join <owner_id> <key>[/]")
                console.print("[dim](the owner runs /share first, then gives you their ID + key)[/]")
                return
            try:
                owner_id = int(parts[1])
                key = key_from_human(parts[2])
            except ValueError:
                console.print("[red]Bad ID or key format.[/]")
                return
            console.print(f"[dim]Fetching roster from user {owner_id}...[/]")
            roster = self.fetch_roster(owner_id, key)
            if roster is None:
                console.print("[red]Couldn't decrypt a roster from that profile.[/]")
                console.print("[dim](check the ID and key — and that they ran /share)[/]")
                return
            if self.my_id not in roster:
                roster.append(self.my_id)
            self.participants = roster
            self.key = key
            self.config["participants"] = roster
            self.config["key"] = key.hex()
            save_config(self.config, str(self.config_path))
            self.seen_tokens.clear()
            console.print(f"[green]✓ Joined group with {len(roster)} participants: {roster}[/]")
            # Republish roster including ourselves so the next joiner gets the full list
            try:
                self.publish_roster()
                console.print("[dim]Roster refreshed with you included.[/]")
            except Exception:
                console.print("[yellow](couldn't refresh the roster on your profile)[/]")

        elif command == "/rotate":
            new_key = generate_key()
            self.key = new_key
            self.config["key"] = new_key.hex()
            save_config(self.config, str(self.config_path))
            try:
                self.publish_roster()
            except Exception:
                pass
            console.print("[green]Key rotated! Roster republished with the new key.[/]")
            console.print("[yellow]Give existing members the new key so they can /join again.[/]")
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
                "  /share           — publish encrypted roster to your profile\n"
                "                     (give a friend your ID + key, they /join)\n"
                "  /join <id> <key> — join the group of user <id>\n"
                "  /key             — show the group key\n"
                "  /rotate          — new key (members must /join again)\n"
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