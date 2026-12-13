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

## Architecture

1. **`crypto.py`** Encryption and encoding.
   AES-256-GCM with a shared key; encoded as base32.
   for offline test (`python crypto.py` runs the self-test).
2. **`moodle_client.py`** Browser-route HTTP client. Get Session cookie, reads
   profile pages (`/user/profile.php?id=N`), writes the field via POST.
4. **`groupchat.py`** Polls participant profiles, decrypts tokens, displays messages;
   sending = encrypt + write own profile.
