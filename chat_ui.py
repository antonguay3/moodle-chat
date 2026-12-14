"""Rich TUI for the Moodle profile groupchat.

Features:
- Colored chat display with timestamps
- Multiple rooms (each with its own key and participant list)
- Token prefix filtering (~ marker distinguishes encrypted msgs from normal text)
- Poll jitter to avoid bot-like request patterns
- Key rotation command
- Room switching

Usage:
    python chat_ui.py              # uses config.json
    python chat_ui.py --init       # first-time setup
"""

from __future__ import annotations

import json
import random
import sys
import time
import threading
import argparse
from datetime import datetime
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.text import Text
from rich.layout import Layout
from rich.live import Live
from rich.columns import Columns

from crypto import generate_key, key_to_human, key_from_human, encrypt, decrypt, is_token
from moodle_client import MoodleClient
from auth import MoodleAuth, CookieMissingError, print_setup_instructions, load_cookie, save_cookie


console = Console()

# Room data structure
class Room:
    def __init__(self, name: str, participants: list[int], key_hex: str):
        self.name = name
        self.participants = participants
        self.key = bytes.fromhex(key_hex)
        self.seen_tokens: dict[int, str] = {}
        self.messages: list[tuple[str, int, str]] = []  # (timestamp, user_id, message)

    def add_message(self, user_id: int, message: str):
        ts = datetime.now().strftime("%H:%M")
        self.messages.append((ts, user_id, message))
        # Keep last 100 messages
        if len(self.messages) > 100:
            self.messages = self.messages[-100:]


def load_config(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def save_config(config: dict, path: str):
    with open(path, "w") as f:
        json.dump(config, f, indent=2)


class ChatApp:
    def __init__(self, config_path: str = "config.json"):
        self.config_path = Path(config_path)
        self.config = load_config(str(self.config_path)) if self.config_path.exists() else {}
        self.rooms: dict[str, Room] = {}
        self.current_room: str | None = None
        self.running = False
        self.my_id: int = 0
        self.client: MoodleClient | None = None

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
        
        import time
        cookie = None
        for attempt in range(7):  # 7 attempts × 5 seconds = 35 seconds max
            data = load_cookie()
            if data and data.get("cookie"):
                cookie = data["cookie"]
                console.print(f"[green]✓ Cookie received from extension![/]")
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
        
        # Create first room
        room_name = console.input("[dim]Room name (e.g. 'class'): [/]").strip() or "class"
        participants_input = console.input("[dim]Participant IDs (comma-sep): [/]").strip()
        participants = [int(x.strip()) for x in participants_input.split(",") if x.strip()]
        
        key = generate_key()
        
        self.rooms[room_name] = Room(room_name, participants, key.hex())
        self.current_room = room_name
        
        config = {
            "base_url": base_url,
            "my_id": self.my_id,
            "rooms": {
                room_name: {
                    "participants": participants,
                    "key": key.hex(),
                }
            },
            "poll_interval": 8,
        }
        
        save_config(config, str(self.config_path))
        console.print(f"\n[bold]Share this key with your group:[/]")
        console.print(f"  [cyan]{key_to_human(key)}[/]")
        console.print(f"\nConfig saved to {self.config_path}")

    def load_rooms(self):
        """Load rooms from config."""
        self.my_id = self.config.get("my_id", 0)
        
        for name, room_data in self.config.get("rooms", {}).items():
            room = Room(name, room_data["participants"], room_data["key"])
            self.rooms[name] = room
        
        if self.rooms:
            self.current_room = list(self.rooms.keys())[0]

    def connect(self):
        """Load cookie from file and create client."""
        auth = MoodleAuth(self.config["base_url"])
        try:
            cookie = auth.ensure_session()
        except CookieMissingError:
            # Wait for extension to deliver cookie
            console.print("[dim]Waiting for Firefox extension to send cookie...[/]")
            import time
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

    def poll_room(self, room: Room) -> list[tuple[int, str]]:
        """Poll a room's participants for new messages."""
        new_messages = []
        for pid in room.participants:
            try:
                desc = self.client.read_description(pid)
                if not desc or not is_token(desc):
                    continue  # Skip normal descriptions
                if desc == room.seen_tokens.get(pid):
                    continue  # Already seen
                
                room.seen_tokens[pid] = desc
                try:
                    msg = decrypt(desc, room.key)
                    new_messages.append((pid, msg))
                except ValueError:
                    pass  # Wrong key for this room
            except Exception:
                pass  # Network error, skip
        
        return new_messages

    def send_message(self, room: Room, text: str):
        """Encrypt and write a message to own profile."""
        token = encrypt(text, room.key)
        self.client.write_description(token)

    def render_chat(self) -> Panel:
        """Render the current room's messages as a Rich panel."""
        if not self.current_room or self.current_room not in self.rooms:
            return Panel("[dim]No room selected[/]", title="Chat")
        
        room = self.rooms[self.current_room]
        lines = []
        for ts, user_id, msg in room.messages[-20:]:  # Last 20 messages
            if user_id == self.my_id:
                lines.append(f"[dim]{ts}[/] [bold blue]You[/]: {msg}")
            else:
                lines.append(f"[dim]{ts}[/] [bold green]#{user_id}[/]: {msg}")
        
        content = "\n".join(lines) if lines else "[dim]No messages yet. Say something![/]"
        
        title = f"💬 {room.name} ({len(room.participants)} participants)"
        return Panel(content, title=title, border_style="cyan")

    def render_status(self) -> Panel:
        """Render status bar with rooms and commands."""
        room_list = " | ".join(
            f"[bold cyan]{name}[/]" if name == self.current_room else f"[dim]{name}[/]"
            for name in self.rooms
        )
        
        status = (
            f"Rooms: {room_list}\n"
            f"[dim]/join <name>  /new <name> <ids>  /quit  /help[/]"
        )
        return Panel(status, title="Status", border_style="dim")

    def run(self):
        """Main chat loop."""
        self.load_rooms()
        self.connect()
        self.running = True
        
        console.print(Panel(
            f"[bold]Connected as user {self.my_id}[/]\n"
            f"Rooms: {', '.join(self.rooms.keys())}\n"
            f"Type a message to send. Commands: /join, /new, /quit, /help",
            title="Moodle Groupchat",
            border_style="green"
        ))
        
        poll_interval = self.config.get("poll_interval", 8)
        
        while self.running:
            # Poll all rooms
            for room_name, room in self.rooms.items():
                new_msgs = self.poll_room(room)
                for user_id, msg in new_msgs:
                    room.add_message(user_id, msg)
                    if room_name == self.current_room:
                        console.print(f"[dim]{datetime.now().strftime('%H:%M')}[/] [bold green]#{user_id}[/]: {msg}")
            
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
            
            # Send message to current room
            if self.current_room and self.current_room in self.rooms:
                room = self.rooms[self.current_room]
                try:
                    self.send_message(room, user_input)
                    room.add_message(self.my_id, user_input)
                    console.print(f"[dim]{datetime.now().strftime('%H:%M')}[/] [bold blue]You[/]: {user_input}")
                except Exception as e:
                    console.print(f"[red]Send failed: {e}[/]")
            
            # Jitter: random sleep between polls to avoid bot patterns
            time.sleep(random.uniform(0.5, 2.0))

    def handle_command(self, cmd: str):
        """Process slash commands."""
        parts = cmd.split(maxsplit=2)
        command = parts[0].lower()
        
        if command == "/quit" or command == "/q":
            self.running = False
        
        elif command == "/join":
            if len(parts) < 2:
                console.print("[yellow]Usage:[/]")
                console.print("  /join <room_name>              — switch to a room you already have")
                console.print("  /join <room_name> <ids> <key>  — import a room someone shared with you")
                return
            room_name = parts[1]
            if room_name in self.rooms:
                self.current_room = room_name
                console.print(f"[green]Joined room: {room_name}[/]")
            elif len(parts) >= 3:
                # Import: /join <name> <ids comma-sep> <key>
                try:
                    args = parts[2].split()
                    if len(args) != 2:
                        raise ValueError("need exactly 2 args")
                    participants = [int(x.strip()) for x in args[0].split(",") if x.strip()]
                    key = key_from_human(args[1])
                except Exception:
                    console.print("[red]Usage: /join <room_name> <ids comma-sep> <key>[/]")
                    return
                self.rooms[room_name] = Room(room_name, participants, key.hex())
                self.current_room = room_name
                self.config.setdefault("rooms", {})[room_name] = {
                    "participants": participants,
                    "key": key.hex(),
                }
                save_config(self.config, str(self.config_path))
                console.print(f"[green]Imported room '{room_name}' with {len(participants)} participants.[/]")
            else:
                console.print(f"[red]Room '{room_name}' not found. If someone shared it with you, use /join <name> <ids> <key>.[/]")
        
        elif command == "/new":
            if len(parts) < 3:
                console.print("[yellow]Usage: /new <room_name> <participant_ids comma-sep>[/]")
                return
            room_name = parts[1]
            participants = [int(x.strip()) for x in parts[2].split(",") if x.strip()]
            key = generate_key()
            
            self.rooms[room_name] = Room(room_name, participants, key.hex())
            self.current_room = room_name
            
            # Save to config
            self.config.setdefault("rooms", {})[room_name] = {
                "participants": participants,
                "key": key.hex(),
            }
            save_config(self.config, str(self.config_path))
            
            console.print(f"[green]Created room '{room_name}'[/]")
            console.print(f"Share with your group: [cyan]/join {room_name} {','.join(map(str, participants))} {key_to_human(key)}[/]")
        
        elif command == "/key":
            if self.current_room and self.current_room in self.rooms:
                room = self.rooms[self.current_room]
                console.print(f"Room '{room.name}' key: [cyan]{key_to_human(room.key)}[/]")
        
        elif command == "/rotate":
            if self.current_room and self.current_room in self.rooms:
                room = self.rooms[self.current_room]
                old_key = room.key
                new_key = generate_key()
                
                # Re-encrypt last message with new key (proves we have the room)
                if room.messages:
                    _, _, last_msg = room.messages[-1]
                    token = encrypt(last_msg, new_key)
                    self.client.write_description(token)
                
                room.key = new_key
                self.config["rooms"][room.name]["key"] = new_key.hex()
                save_config(self.config, str(self.config_path))
                
                console.print(f"[green]Key rotated![/] New key: [cyan]{key_to_human(new_key)}[/]")
                console.print("[yellow]Share the new key with room members.[/]")
        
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
                "  /join <name>       — switch to a room\n"
                "  /join <n> <ids> <key> — import a room someone shared\n"
                "  /new <name> <ids>  — create a new room (comma-sep participant IDs)\n"
                "  /whois <username>  — look up a user's ID by username\n"
                "  /key               — show current room's key\n"
                "  /rotate            — generate new key for current room\n"
                "  /clear             — clear your profile description\n"
                "  /quit              — exit\n"
                "  /help              — this help",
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
