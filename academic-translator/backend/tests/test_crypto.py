"""加密模块测试。

验证要点：
- 加解密往返正确；
- 密文中不含明文；
- 篡改密文会被发现（AES-GCM 的完整性保证）；
- master secret 变化后无法解密（这既是安全特性，也是「换机后需重填」的原因）。
"""

from __future__ import annotations

import pytest

from app.utils.crypto import (
    CryptoUnavailableError,
    KeyCipher,
    default_master_key_path,
    is_crypto_available,
)

SECRET_A = b"a" * 32
SECRET_B = b"b" * 32

SAMPLE_KEY = "sk-1234567890abcdefghijklmnopqrstuv"


pytestmark = pytest.mark.skipif(
    not is_crypto_available(), reason="未安装 cryptography"
)


def test_roundtrip():
    cipher = KeyCipher(SECRET_A)
    envelope = cipher.encrypt(SAMPLE_KEY)
    assert cipher.decrypt(envelope) == SAMPLE_KEY


def test_envelope_has_no_plaintext():
    cipher = KeyCipher(SECRET_A)
    envelope = cipher.encrypt(SAMPLE_KEY)
    assert SAMPLE_KEY not in envelope
    assert "sk-" not in envelope
    # 信封应带版本与算法标识
    assert envelope.startswith("v1$aes-256-gcm$")


def test_encryption_is_randomized():
    """同样的明文两次加密必须得到不同密文（随机 nonce）。"""
    cipher = KeyCipher(SECRET_A)
    assert cipher.encrypt(SAMPLE_KEY) != cipher.encrypt(SAMPLE_KEY)


def test_empty_plaintext():
    cipher = KeyCipher(SECRET_A)
    assert cipher.encrypt("") == ""
    assert cipher.decrypt("") == ""


def test_tampered_ciphertext_is_rejected():
    cipher = KeyCipher(SECRET_A)
    envelope = cipher.encrypt(SAMPLE_KEY)
    version, algo, nonce, payload = envelope.split("$")

    # 翻转密文的最后一个 base64 字符
    tampered_char = "A" if payload[-1] != "A" else "B"
    tampered = "$".join([version, algo, nonce, payload[:-1] + tampered_char])

    with pytest.raises(ValueError):
        cipher.decrypt(tampered)


def test_tampered_nonce_is_rejected():
    cipher = KeyCipher(SECRET_A)
    envelope = cipher.encrypt(SAMPLE_KEY)
    version, algo, nonce, payload = envelope.split("$")
    flipped = ("A" if nonce[0] != "A" else "B") + nonce[1:]

    with pytest.raises(ValueError):
        cipher.decrypt("$".join([version, algo, flipped, payload]))


def test_different_master_secret_cannot_decrypt():
    """换 master secret 后解不开 —— 这正是换机后需要重新填写的原因。"""
    envelope = KeyCipher(SECRET_A).encrypt(SAMPLE_KEY)
    with pytest.raises(ValueError):
        KeyCipher(SECRET_B).decrypt(envelope)


def test_malformed_envelopes_are_rejected():
    cipher = KeyCipher(SECRET_A)
    for bad in ["not-an-envelope", "v2$aes-256-gcm$aa$bb", "v1$rot13$aa$bb", "v1$aes-256-gcm$!!!$!!!"]:
        with pytest.raises(ValueError):
            cipher.decrypt(bad)


def test_unicode_roundtrip():
    """密钥理论上可能含非 ASCII（虽然实际不会），仍需正确往返。"""
    cipher = KeyCipher(SECRET_A)
    text = "sk-测试-🔑-key"
    assert cipher.decrypt(cipher.encrypt(text)) == text


def test_fingerprint_is_stable_and_hides_key():
    cipher = KeyCipher(SECRET_A)
    fp1 = cipher.fingerprint(SAMPLE_KEY)
    fp2 = cipher.fingerprint(SAMPLE_KEY)
    assert fp1 == fp2
    assert SAMPLE_KEY not in fp1
    assert cipher.fingerprint("other-key") != fp1


def test_default_master_key_path_is_outside_project():
    """master key 必须位于用户目录，这样项目目录才能安全备份/同步。"""
    path = default_master_key_path()
    assert path.name == "master.key"
    assert ".academic-translator" in str(path)


def test_default_path_honours_env_override(monkeypatch):
    # 不用 pytest 的 tmp_path：它在部分受限环境下不可写
    from pathlib import Path
    import uuid

    base = Path(__file__).resolve().parent.parent.parent / ".pytest-tmp" / "crypto"
    base.mkdir(parents=True, exist_ok=True)
    custom = base / f"custom-{uuid.uuid4().hex[:8]}.key"

    monkeypatch.setenv("MASTER_KEY_FILE", str(custom))
    assert default_master_key_path() == custom


def test_crypto_unavailable_error_exists():
    """依赖缺失时应给出可读的中文错误类型。"""
    assert issubclass(CryptoUnavailableError, RuntimeError)
