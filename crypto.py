"""
Шифрование чувствительных данных в KV-хранилище.
Обёртка над cryptography.fernet для симметричного шифрования строк.
"""

from __future__ import annotations

import logging
import os

from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)


class SecureKV:
    """Шифрует/дешифрует строки через Fernet (AES-128-CBC + HMAC).

    Если ENCRYPTION_KEY не задан — работает в режиме passthrough
    (значения не шифруются), но пишет WARNING в лог.
    """

    def __init__(self, key: str | None = None) -> None:
        key = key or os.getenv("ENCRYPTION_KEY", "")
        if not key:
            logger.warning("ENCRYPTION_KEY не задан — FB-токен хранится в открытом виде!")
            self._fernet: Fernet | None = None
        else:
            try:
                self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
            except Exception as exc:
                logger.error("ENCRYPTION_KEY невалиден: %s. Шифрование отключено.", exc)
                self._fernet = None

    @property
    def active(self) -> bool:
        """Активно ли шифрование."""
        return self._fernet is not None

    def encrypt(self, value: str) -> str:
        """Зашифровать строку. Возвращает зашифрованный текст или оригинал если шифрование отключено."""
        if not value:
            return value
        if self._fernet is None:
            return value
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        """Расшифровать строку. Возвращает оригинал или зашифрованный текст как есть при ошибке."""
        if not ciphertext:
            return ciphertext
        if self._fernet is None:
            return ciphertext
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except Exception:
            # Токен мог быть сохранён до включения шифрования — возвращаем как есть
            return ciphertext
