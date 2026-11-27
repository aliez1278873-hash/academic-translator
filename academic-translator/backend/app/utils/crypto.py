"""本地密钥加密。

设计定位（务必如实理解）：
    这是**本地单机**的静态加密。它防的是「明文落盘」带来的意外泄漏：
      - `grep -r "sk-"` 扫不到密钥；
      - 误把项目目录传到 Git / 网盘 / 聊天工具时，拿到文件也解不出密钥。
    它**防不住**已经能读你磁盘、能以你的身份运行程序的攻击者
    —— 因为解密密钥必须能在同一台机器上被派生出来，这是本地加密的固有上限。
    若需要抵御本地攻击者，正确做法是改用系统密钥环（Windows DPAPI /
    macOS Keychain）或干脆只用环境变量。

实现：
    AES-256-GCM（经认证的加密，同时保证机密性与完整性）。
    数据密钥 = PBKDF2-HMAC-SHA256(master_secret, app_salt, 200_000)。

master_secret 的来源（按优先级）：
    1. 环境变量 DEEPSEEK_KEY_FILE_SECRET（适合 Docker / 需要完全控制密钥的场景）
    2. 用户配置目录下的随机密钥文件（默认 ~/.academic-translator/master.key，权限 600）
       放在用户目录而不是项目目录，因此**项目目录可以安全地备份/同步**。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import stat
from pathlib import Path

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    HAVE_AESGCM = True
except ImportError:  # pragma: no cover - 仅在未安装 cryptography 时触发
    HAVE_AESGCM = False

#: 固定的应用级盐（不保密，仅用于区分不同用途的派生）
APP_SALT = b"academic-translator/key-store/v1"

PBKDF2_ITERATIONS = 200_000
KEY_BYTES = 32  # AES-256
NONCE_BYTES = 12
MASTER_SECRET_BYTES = 32

#: 加密文件格式版本
ENVELOPE_VERSION = 1

_SECRET_ENV = "DEEPSEEK_KEY_FILE_SECRET"
_MASTER_FILE_ENV = "MASTER_KEY_FILE"


class CryptoUnavailableError(RuntimeError):
    """缺少加密依赖。"""


def default_master_key_path() -> Path:
    """master key 文件路径：优先用户配置目录，保证项目目录可安全同步。"""
    override = os.getenv(_MASTER_FILE_ENV, "").strip()
    if override:
        return Path(override).expanduser()

    home = Path.home()
    return home / ".academic-translator" / "master.key"


def is_crypto_available() -> bool:
    return HAVE_AESGCM


def _read_or_create_master_secret() -> bytes:
    """取得 master secret：优先环境变量，其次随机密钥文件。"""
    env_secret = os.getenv(_SECRET_ENV, "").strip()
    if env_secret:
        # 环境变量里可能是任意字符串，用 SHA-256 归一化为固定长度
        return hashlib.sha256(env_secret.encode("utf-8")).digest()

    path = default_master_key_path()
    if path.is_file():
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise RuntimeError(f"无法读取 master key 文件: {path}") from exc
        if len(raw) >= MASTER_SECRET_BYTES:
            return raw[:MASTER_SECRET_BYTES]
        # 文件异常时按派生处理，避免直接崩掉
        return hashlib.sha256(raw).digest()

    # 首次运行：生成并落盘
    secret = secrets.token_bytes(MASTER_SECRET_BYTES)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secret)
        _restrict_permissions(path)
    except OSError as exc:
        raise RuntimeError(f"无法创建 master key 文件: {path}") from exc
    return secret


def _restrict_permissions(path: Path) -> None:
    """尽量收紧文件权限（POSIX 有效；Windows 上 chmod 语义有限）。"""
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


class KeyCipher:
    """AES-256-GCM 加解密器。"""

    def __init__(self, master_secret: bytes | None = None) -> None:
        if not HAVE_AESGCM:
            raise CryptoUnavailableError(
                "缺少 cryptography 依赖，无法加密保存 API Key。"
                "请执行 pip install cryptography，或改用 .env 中的 DEEPSEEK_API_KEY。"
            )
        secret = master_secret if master_secret is not None else _read_or_create_master_secret()
        self._key = hashlib.pbkdf2_hmac(
            "sha256", secret, APP_SALT, PBKDF2_ITERATIONS, dklen=KEY_BYTES
        )
        self._aead = AESGCM(self._key)

    def encrypt(self, plaintext: str) -> str:
        """加密明文，返回可直接写入 JSON 的字符串信封。"""
        if not plaintext:
            return ""
        nonce = secrets.token_bytes(NONCE_BYTES)
        ciphertext = self._aead.encrypt(nonce, plaintext.encode("utf-8"), None)
        return "$".join(
            [
                f"v{ENVELOPE_VERSION}",
                "aes-256-gcm",
                base64.b64encode(nonce).decode("ascii"),
                base64.b64encode(ciphertext).decode("ascii"),
            ]
        )

    def decrypt(self, envelope: str) -> str:
        """解密信封。格式非法或校验失败时抛 ValueError。"""
        if not envelope:
            return ""
        parts = envelope.split("$")
        if len(parts) != 4 or parts[0] != f"v{ENVELOPE_VERSION}":
            raise ValueError("密钥文件格式不受支持")
        if parts[1] != "aes-256-gcm":
            raise ValueError(f"不支持的加密算法: {parts[1]}")
        try:
            nonce = base64.b64decode(parts[2], validate=True)
            ciphertext = base64.b64decode(parts[3], validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("密钥文件内容损坏") from exc
        try:
            plaintext = self._aead.decrypt(nonce, ciphertext, None)
        except Exception as exc:  # InvalidTag 等
            raise ValueError("密钥解密失败（master key 可能已变更）") from exc
        return plaintext.decode("utf-8")

    def fingerprint(self, candidate: str) -> str:
        """返回密钥指纹，用于「保存的 Key 是否与当前一致」的校验，不暴露明文。"""
        return hmac.new(self._key, candidate.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
