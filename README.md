## What is it

p2p communication through Moodle profile description fields with local encryption.

## How to run

    cd /mnt/lab/projects/moodle-test
    .venv/bin/python crypto.py          # crypto self-test
    .venv/bin/python groupchat.py --init  # interactive setup (creates config.json)
    .venv/bin/python groupchat.py         # run the chat

## Architecture

1. **`crypto.py`** Encryption and encoding.
   AES-256-GCM with a shared key; encoded as base32.
   for offline test (`python crypto.py` runs the self-test).
2. **`moodle_client.py`** Browser-route HTTP client. Get Session cookie, reads
   profile pages (`/user/profile.php?id=N`), writes the field via POST.
4. **`groupchat.py`** Polls participant profiles, decrypts tokens, displays messages;
   sending = encrypt + write own profile.
