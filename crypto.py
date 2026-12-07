"""Fernet encryption for credentials stored by the bot."""

from __future__ import annotations

import base64
import os

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

_PREFIX = "fernet:v1:"


class EncryptionConfigurationError(ValueError):
    """The configured encryption keys cannot be used."""


class DecryptionError(ValueError):
    """A stored credential cannot be read with the configured keys."""


def _is_legacy_ciphertext(value: str) -> bool:
    # Old records have no storage marker. Typical Fernet timestamps produce gAAAAA.
    if value.startswith("gAAAAA"):
        return True
    try:
        raw = base64.b64decode(value, altchars=b"-_", validate=True)
    except ValueError:
        return False
    return raw.startswith(b"\x80") and len(raw) >= 73 and (len(raw) - 57) % 16 == 0


class SecureKV:
    """Read legacy credentials and use the primary key for new encryption."""

    def __init__(self, key: str | None = None, previous_keys: tuple[str, ...] | None = None):
        primary = os.getenv("ENCRYPTION_KEY", "") if key is None else key
        if previous_keys is None:
            previous_keys = tuple(
                key.strip()
                for key in os.getenv("ENCRYPTION_PREVIOUS_KEYS", "").split(",")
                if key.strip()
            )
        if not primary and previous_keys:
            raise EncryptionConfigurationError("ENCRYPTION_PREVIOUS_KEYS requires ENCRYPTION_KEY")
        keys = []
        try:
            for value in (primary, *previous_keys) if primary else ():
                encoded = value.encode("ascii")
                base64.b64decode(encoded, altchars=b"-_", validate=True)
                keys.append(Fernet(encoded))
        except ValueError as exc:
            raise EncryptionConfigurationError("Invalid Fernet encryption key") from exc
        self._primary = keys[0] if keys else None
        self._fernet = MultiFernet(keys) if keys else None

    @property
    def active(self) -> bool:
        return self._fernet is not None

    def encrypt(self, value: str) -> str:
        if not value or self._fernet is None:
            return value
        return _PREFIX + self._fernet.encrypt(value.encode()).decode("ascii")

    def decrypt(self, value: str) -> str:
        if value.startswith(_PREFIX):
            token = value.removeprefix(_PREFIX)
        elif value.startswith("fernet:"):
            raise DecryptionError("Unknown format for stored credentials")
        elif _is_legacy_ciphertext(value):
            token = value
        else:
            return value
        if self._fernet is None:
            raise DecryptionError("An encryption key is required to read the stored credential")
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except (InvalidToken, UnicodeError) as exc:
            raise DecryptionError("Unable to decrypt the stored credential") from exc

    def needs_rotation(self, value: str) -> bool:
        """Check whether a previously validated value needs the primary key or format."""
        if self._primary is None:
            return False
        if not value.startswith(_PREFIX):
            return True
        try:
            self._primary.decrypt(value.removeprefix(_PREFIX).encode())
        except InvalidToken:
            return True
        return False
