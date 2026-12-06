"""Тесты для crypto.SecureKV (Задача 1.3)."""

from __future__ import annotations

from crypto import SecureKV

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
