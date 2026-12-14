## What is it

p2p communication through Moodle profile description fields with local encryption.

## How to run

    cd /mnt/lab/projects/moodle-test
    ./launch.sh

first time it'll ask you to install the firefox extension:
1. open firefox, go to `about:debugging#/runtime/this-firefox`
2. click "Load Temporary Add-on..."
3. select the `extension/manifest.json` file from this folder

you gotta do that every time you restart firefox, it's temporary. once it's loaded just log into moodle and run launch.sh again — it grabs your session cookie automatically.

after that it's just type messages and hit enter. `/help` for commands.

## Setting up a group

first run asks you for either:
- a **shared invite** from your group (paste it), or
- participant IDs — it makes a fresh key and shows you an invite string to share

the invite is just `ids key`, like `1722,1714 ABCD-EFGH-...`. share it out of band
(whatsapp, in person...) — never on moodle. the other person pastes it into setup and
you're chatting. `/share` shows it again anytime.

## Architecture

1. **`crypto.py`** Encryption and encoding.
   AES-256-GCM with a shared key; encoded as base64url.
   for offline test (`python crypto.py` runs the self-test).
2. **`moodle_client.py`** Browser-route HTTP client. Get Session cookie, reads
   profile pages (`/user/profile.php?id=N`), writes the field via POST.
3. **`chat_ui.py`** The TUI: polls participant profiles, decrypts, displays.
