# moodle-test

> Encrypted student groupchat that piggybacks on Moodle profile descriptions.

## What it is

A privacy-engineering tool: students communicate through their Moodle
profile description fields (the short text visible on each user's profile).
The tool automatically writes encrypted messages to your own profile and
reads/decrypts other participants' profiles, turning them into a groupchat.
Encryption keys are managed by the students themselves — no server-side
decryption, so the school cannot read the content the way it can with the
native Moodle chat (the origin of this project: a legal dispute over
administration reading student chats).

Teacher-approved ASIR coursework, developed on the school's isolated LAN.

## Architecture

Two layers, deliberately separated:

1. **`crypto.py`** — pure encryption/encoding, no network code.
   AES-256-GCM with a shared group key; messages encoded as base32 so they
   survive profile-field HTML handling and look like noise. Unit-tested
   offline (`python crypto.py` runs the self-test).
2. **`moodle_client.py`** — browser-route HTTP client: reuses the student's
   session cookie, reads profile pages (`/user/profile.php?id=N`), writes
   the description field via the edit form POST. No API tokens needed.
3. **`groupchat.py`** — interactive loop: polls participant profiles,
   decrypts tokens, displays messages; sending = encrypt + write own profile.

## Status

- [x] Project scaffolded and scoped (2026-12-13)
- [x] Crypto layer built and self-tested (2026-12-13)
- [x] Moodle access layer: session handling, profile read/write (2026-12-13)
- [x] Groupchat loop: poll profiles, decrypt, display; send = write own profile
- [ ] First live end-to-end test with two participants

## How to run

    cd /mnt/lab/projects/moodle-test
    .venv/bin/python crypto.py          # crypto self-test
    .venv/bin/python groupchat.py --init  # interactive setup (creates config.json)
    .venv/bin/python groupchat.py         # run the chat

## Notes

- Created 2026-12-13; reframed from open experiment space on 2026-12-13.
- Related: `projects/moodle-exam-channel` documents the same mechanism as
  a vulnerability (documentation only, no tooling).
- Target site: https://mestre.iessanclemente.net (IES San Clemente Moodle,
  recent 4.x/5.x build; web services API confirmed enabled but per-student
  tokens rejected — browser route chosen instead).
- Keep experiments small and reversible; record findings back in this README.
