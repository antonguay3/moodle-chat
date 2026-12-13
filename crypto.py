"""Encryption layer for the Moodle profile groupchat.

Design:
- Each group shares one symmetric key (AES-256-GCM), distributed out-of-band
  by the students themselves (never stored on the school server in plaintext).
- Messages are encrypted with a per-message nonce; the nonce is prepended to
  the ciphertext so the reader can decrypt.
- The result is encoded as base32 (alphanumeric only) so it survives being
  written into a Moodle profile description field without HTML mangling,
  and looks like noise rather than obvious secret communication.

This module has no network dependencies — it is pure crypto + encoding,
so it can be unit-tested offline.
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def generate_key() -> bytes:
    """Generate a fresh 256-bit group key."""
    return AESGCM.generate_key(bit_length=256)


def key_to_human(key: bytes) -> str:
    """Render a key as a short human-shareable string (base32, no padding)."""
    return base64.b32encode(key).decode("ascii").rstrip("=")


def key_from_human(text: str) -> bytes:
    """Parse a human-shared key string back into bytes."""
    text = text.strip().upper()
    # Restore base32 padding.
    pad = (8 - len(text) % 8) % 8
    return base64.b32decode(text + "=" * pad)


# Prefix marker removed — tokens are pure base64url strings.
# The tool identifies messages by attempting decryption with room keys.


def encrypt(plaintext: str, key: bytes) -> str:
    """Encrypt a message; returns a base64url token safe for profile fields."""
    aes = AESGCM(key)
    nonce = os.urandom(12)
    ct = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
    blob = nonce + ct
    # base64url -> strip padding -> URL-safe chars only [A-Za-z0-9_-]
    return base64.urlsafe_b64encode(blob).decode("ascii").rstrip("=")


def is_token(text: str) -> bool:
    """Check if a profile description looks like our encrypted token.
    
    Heuristic: long string of base64url characters (no spaces, mostly alphanumeric).
    """
    stripped = text.strip()
    # Must be reasonably long and contain only base64url chars
    if len(stripped) < 20:
        return False
    # Check for common base64url pattern (allowing some flexibility)
    import re
    return bool(re.match(r'^[A-Za-z0-9_-]{20,}$', stripped))


def decrypt(token: str, key: bytes) -> str:
    """Decrypt a token produced by encrypt(); raises ValueError on bad input."""
    try:
        text = token.strip()
        # Handle legacy tokens with ~ prefix (backward compatibility)
        if text.startswith("~"):
            text = text[1:]
        # Restore base64url padding
        pad = (4 - len(text) % 4) % 4
        blob = base64.urlsafe_b64decode(text + "=" * pad)
        if len(blob) < 13:  # 12-byte nonce + at least 1 byte
            raise ValueError("token too short")
        aes = AESGCM(key)
        return aes.decrypt(blob[:12], blob[12:], None).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 — caller treats any failure as "not our message"
        raise ValueError(f"cannot decrypt token: {exc}") from exc


if __name__ == "__main__":
    # Quick self-test.
    k = generate_key()
    shared = key_to_human(k)
    assert key_from_human(shared) == k
    msg = "hola grupo, esto es un mensaje secreto"
    token = encrypt(msg, k)
    assert decrypt(token, key_from_human(shared)) == msg
    # Prefix detection
    assert is_token(token)
    assert not is_token("kien tiene voca se equiboca")
    assert not is_token("")
    # Wrong key must fail.
    try:
        decrypt(token, generate_key())
        raise AssertionError("wrong key should not decrypt")
    except ValueError:
        pass
    print(f"self-test OK\n  key:   {shared}\n  token: {token}")
