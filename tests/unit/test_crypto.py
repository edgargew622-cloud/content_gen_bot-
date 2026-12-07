"""Тесты для crypto.SecureKV (Задача 1.3)."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from crypto import DecryptionError, EncryptionConfigurationError, SecureKV

_VALID_KEY = "w8B_eNvFqJ4mHxTzQ2kL9pYsVr5dCgUjXn3Wb6aA7hM="


def test_secure_kv_encrypt_decrypt_roundtrip():
    """Зашифрованное значение расшифровывается обратно."""
    sk = SecureKV(_VALID_KEY)
    original = "EAAUZCFSXAhXkBRBBeZAlGsImkhUdOJn23ssyZB0E9"
    encrypted = sk.encrypt(original)
    assert encrypted != original, "Encrypted text must differ from original"
    assert sk.decrypt(encrypted) == original


def test_secure_kv_passthrough_without_key():
    """Без ключа шифрование отключено, значения не меняются."""
    sk = SecureKV("")
    assert not sk.active
    token = "plain_token_value"
    assert sk.encrypt(token) == token
    assert sk.decrypt(token) == token


def test_secure_kv_empty_string():
    """Пустая строка не шифруется."""
    sk = SecureKV(_VALID_KEY)
    assert sk.encrypt("") == ""
    assert sk.decrypt("") == ""


def test_secure_kv_legacy_unencrypted_fallback():
    """Расшифровка незашифрованного текста возвращает оригинал."""
    sk = SecureKV(_VALID_KEY)
    legacy = "old_plaintext_token"
    # Fernet не сможет расшифровать обычный текст — должен вернуть как есть
    assert sk.decrypt(legacy) == legacy


def test_secure_kv_different_encryptions():
    """Одно и то же значение шифруется по-разному (nonce)."""
    sk = SecureKV(_VALID_KEY)
    token = "same_token"
    e1 = sk.encrypt(token)
    e2 = sk.encrypt(token)
    assert e1 != e2, "Fernet should produce different ciphertexts (random nonce)"
    assert sk.decrypt(e1) == token
    assert sk.decrypt(e2) == token


def test_invalid_key_does_not_enable_plaintext():
    with pytest.raises(EncryptionConfigurationError):
        SecureKV("invalid", ())
    with pytest.raises(EncryptionConfigurationError):
        SecureKV(_VALID_KEY + "!", ())
    with pytest.raises(EncryptionConfigurationError):
        SecureKV("", (_VALID_KEY,))


def test_legacy_ciphertext_and_rotation():
    old = Fernet.generate_key()
    current = Fernet.generate_key().decode()
    before = Fernet(old).encrypt(b"sample").decode()
    fallback = SecureKV(current, (old.decode(),))
    assert fallback.needs_rotation(before)
    assert fallback.decrypt(before) == "sample"
    written = fallback.encrypt(fallback.decrypt(before))
    assert SecureKV(current, ()).decrypt(written) == "sample"
    assert not fallback.needs_rotation(written)


@pytest.mark.parametrize("configured", [True, False])
def test_unreadable_ciphertext_is_not_returned_as_a_token(configured):
    key = Fernet.generate_key().decode() if configured else ""
    actual = SecureKV(Fernet.generate_key().decode(), ())
    for ciphertext in (actual.encrypt("sample"), "gAAAAA-damaged"):
        with pytest.raises(DecryptionError):
            SecureKV(key, ()).decrypt(ciphertext)
