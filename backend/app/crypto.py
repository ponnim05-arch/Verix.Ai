"""AES-256-GCM encryption for stored values.

A blob is: 1 version byte (0x01) + 12 random nonce bytes + ciphertext and tag. The caller binds each
value to its place (table, column, id) through the associated data, so a ciphertext copied to another
row or column fails to decrypt. Keys are never logged, echoed or put in an error message.
"""

import base64
import binascii
import logging
import os
from collections.abc import Mapping
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = b"\x01"
NONCE_LEN = 12
TAG_LEN = 16
KEY_LEN = 32
KEY_VAR = "VERIX_ENCRYPTION_KEY"
REQUIRE_VAR = "VERIX_REQUIRE_KEY"
KEY_FILE = "verix.key"
log = logging.getLogger("verix.crypto")


class DecryptionError(Exception):
    """A stored value could not be decrypted (wrong key, wrong place, damaged or unknown format)."""


class KeyConfigError(Exception):
    """The encryption key is missing or invalid. The message names the setting, never its value."""


class Vault:
    def __init__(self, key: bytes):
        if not isinstance(key, (bytes, bytearray)) or len(key) != KEY_LEN:
            raise KeyConfigError("The encryption key must be exactly 32 bytes.")
        self._aead = AESGCM(bytes(key))

    def encrypt(self, plaintext: bytes, aad: bytes) -> bytes:
        nonce = os.urandom(NONCE_LEN)
        return VERSION + nonce + self._aead.encrypt(nonce, plaintext, aad)

    def decrypt(self, blob: bytes, aad: bytes) -> bytes:
        try:
            if len(blob) < 1 + NONCE_LEN + TAG_LEN or blob[:1] != VERSION:
                raise ValueError("bad blob")
            nonce = blob[1 : 1 + NONCE_LEN]
            return self._aead.decrypt(nonce, blob[1 + NONCE_LEN :], aad)
        except Exception:
            raise DecryptionError("Stored value could not be decrypted.") from None

    def __repr__(self) -> str:
        return "Vault()"


def _decode_key(text: str, source: str) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(text.strip() + "=" * (-len(text.strip()) % 4))
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != KEY_LEN:
        raise KeyConfigError(f"{source} must be a urlsafe base64 encoding of exactly 32 bytes.")
    return raw


def _read_or_create_key_file(path: Path) -> tuple[bytes, bool]:
    """The key from the file, and whether this call generated it."""
    if path.exists():
        return _decode_key(path.read_text(encoding="ascii", errors="replace"), f"The key file {KEY_FILE}"), False
    path.parent.mkdir(parents=True, exist_ok=True)
    key = os.urandom(KEY_LEN)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # another process created it first
        return _decode_key(path.read_text(encoding="ascii", errors="replace"), f"The key file {KEY_FILE}"), False
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(base64.urlsafe_b64encode(key).decode())
    return key, True


def load_vault(env: Mapping[str, str], data_dir: Path) -> Vault:
    raw = env.get(KEY_VAR, "")
    if raw.strip():
        vault = Vault(_decode_key(raw, KEY_VAR))
        log.info("Encryption key taken from the environment (%s).", KEY_VAR)
        return vault
    if env.get(REQUIRE_VAR) == "1":
        raise KeyConfigError(f"{KEY_VAR} is required but not set.")
    key, created = _read_or_create_key_file(Path(data_dir) / KEY_FILE)
    log.warning(
        "%s is not set: the encryption key was %s in the data directory (%s). On an ephemeral disk the "
        "key file and the database are lost on restart, and so is every stored document. Set %s and %s=1 "
        "for any real deployment.",
        KEY_VAR,
        "generated and saved as a key file" if created else "read from the key file",
        KEY_FILE,
        KEY_VAR,
        REQUIRE_VAR,
    )
    return Vault(key)
