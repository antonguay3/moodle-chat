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
- a **shared invite** (`<owner_id> <key>`) from someone already in the group
- nothing — it makes a fresh key and you pick the participant IDs yourself

joining works like this: the owner runs `/share`, which writes the encrypted
roster of everyone's IDs to their profile description. the friend gets the
owner's user ID + the key out of band (whatsapp, in person...) and runs
`/join <owner_id> <key>` — the tool decrypts the roster and pulls in all the
members automatically. no typing 30 IDs. the admin just sees ciphertext.

## Architecture

1. **`crypto.py`** Encryption and encoding.
   AES-256-GCM with a shared key; encoded as base64url.
   for offline test (`python crypto.py` runs the self-test).
2. **`moodle_client.py`** Browser-route HTTP client. Get Session cookie, reads
   profile pages (`/user/profile.php?id=N`), writes the field via POST.
3. **`chat_ui.py`** The TUI: polls participant profiles, decrypts, displays.
