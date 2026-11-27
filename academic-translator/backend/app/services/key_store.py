"""DeepSeek API Key 管理（含加密落盘）。

安全设计：
- Key 只存在于**服务端**。前端只能提交 Key、查询「是否已配置」与掩码，
  永远拿不回明文。
- 通过设置页提交的 Key 默认会**加密保存到磁盘**，重启后自动解密读取，
  因此不需要每次启动都重新填写。
- 磁盘上只保存密文（AES-256-GCM，见 utils/crypto.py），明文绝不落盘。
  如实说明：这是**本地静态加密**，能防「明文落盘 / grep 扫到 / 误传项目目录」，
  但防不住已经能读你磁盘的人（解密密钥必须能在本机派生）。详见 README。
- 若设置 `PERSIST_API_KEY=0`，则退回「只存内存」的旧行为。
- 若设置了环境变量 `DEEPSEEK_API_KEY`，它始终优先于磁盘上的 Key，
  适合 CI / Docker 等场景。
- Key 绝不写入日志（logging_config.redact 兜底脱敏）。
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.logging_config import mask_key, safe_exc_text
from app.utils.crypto import CryptoUnavailableError, KeyCipher, is_crypto_available

logger = logging.getLogger(__name__)

def default_store_file() -> Path:
    """密文文件的位置。

    默认放在**用户目录**（与 master.key 同处一个私有目录），原因：
      - 打包成独立软件后，程序目录可能是只读的（Program Files），不能写；
      - 用户目录天然按用户隔离，多用户互不影响；
      - 与项目目录解耦，项目目录仍可安全同步。
    可用环境变量 KEY_STORE_FILE 覆盖。
    """
    override = os.getenv("KEY_STORE_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".academic-translator" / "key_store.json"


#: 兼容旧代码的模块级常量（构造时会被 default_store_file() 覆盖）
_STORE_FILE = default_store_file()

#: 文件格式版本
_STORE_VERSION = 2


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on", "y"}


def persistence_enabled() -> bool:
    """是否允许把 Key 加密保存到磁盘（默认开启）。

    兼容旧变量 ALLOW_KEY_PERSIST；PERSIST_API_KEY 优先。
    """
    if os.getenv("PERSIST_API_KEY", "").strip():
        return _env_bool("PERSIST_API_KEY", True)
    return _env_bool("ALLOW_KEY_PERSIST", True)


class ApiKeyStore:
    """进程级 Key 仓库：内存 + 加密磁盘。"""

    def __init__(self, store_file: Path | None = None) -> None:
        self._store_file = store_file or default_store_file()
        self._runtime_key: str = ""
        self._persisted: bool = False
        self._saved_at: float | None = None
        self._cipher: KeyCipher | None = None
        self._cipher_error: str = ""
        """加密器本身的问题（例如缺少 cryptography）。"""
        self._write_error: str = ""
        """最近一次写入失败的原因。"""
        self._lock = threading.Lock()
        self._load_persisted()

    # ------------------------------------------------------------------
    # 加解密器（惰性创建，避免未启用持久化时也去读写 master key）
    # ------------------------------------------------------------------

    def _get_cipher(self) -> KeyCipher | None:
        """取得加解密器；不可用时返回 None 并记录原因（不抛异常打断启动）。"""
        if self._cipher is not None:
            return self._cipher
        if not is_crypto_available():
            self._cipher_error = "缺少 cryptography 依赖"
            return None
        try:
            self._cipher = KeyCipher()
            self._cipher_error = ""
            return self._cipher
        except (CryptoUnavailableError, RuntimeError, OSError) as exc:
            self._cipher_error = safe_exc_text(exc)
            logger.warning("无法初始化 Key 加密器：%s", self._cipher_error)
            return None

    # ------------------------------------------------------------------
    # 磁盘读写
    # ------------------------------------------------------------------

    def _load_persisted(self) -> None:
        """启动时解密读取已保存的 Key。失败只提示，不阻止服务启动。"""
        if not persistence_enabled():
            return
        if not self._store_file.is_file():
            return

        try:
            payload = json.loads(self._store_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Key 文件无法解析，已忽略：%s", safe_exc_text(exc))
            return

        if not isinstance(payload, dict):
            return

        version = payload.get("version")
        envelope = str(payload.get("ciphertext", "")).strip()

        if version != _STORE_VERSION or not envelope:
            # 旧版本（明文）或格式不符：不尝试迁移，直接忽略并提示重填
            logger.warning(
                "检测到旧版或无效的 Key 文件（version=%s），已忽略。"
                "请在设置页重新保存一次 API Key。",
                version,
            )
            return

        cipher = self._get_cipher()
        if cipher is None:
            logger.warning("无法解密已保存的 API Key：%s", self._cipher_error)
            return

        try:
            key = cipher.decrypt(envelope)
        except ValueError as exc:
            logger.warning("已保存的 API Key 解密失败：%s", safe_exc_text(exc))
            return

        if key:
            self._runtime_key = key
            self._persisted = True
            saved_at = payload.get("saved_at")
            self._saved_at = float(saved_at) if isinstance(saved_at, (int, float)) else None
            logger.info("已从加密文件载入 DeepSeek API Key（%s）", mask_key(key))

    def _write_persisted(self, key: str) -> bool:
        """把 Key 加密写入磁盘。返回是否成功。"""
        if not persistence_enabled():
            return False

        cipher = self._get_cipher()
        if cipher is None:
            return False

        try:
            envelope = cipher.encrypt(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("API Key 加密失败：%s", safe_exc_text(exc))
            return False

        payload: dict[str, Any] = {
            "version": _STORE_VERSION,
            "algorithm": "aes-256-gcm",
            "ciphertext": envelope,
            "saved_at": time.time(),
            # 仅用于界面回显，不含明文信息
            "hint": mask_key(key),
            "_comment": (
                "此文件由学术文献翻译工具自动生成，内容为 AES-256-GCM 密文。"
                "解密密钥存放在你的用户目录（默认 ~/.academic-translator/master.key），"
                "不在本目录中，因此本目录可以安全备份或同步。"
            ),
        }

        try:
            self._store_file.parent.mkdir(parents=True, exist_ok=True)
            self._store_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.chmod(self._store_file, 0o600)
        except OSError as exc:
            # 记录原因，便于界面明确告知用户「为什么没保存成功」
            self._write_error = f"无法写入 {self._store_file.parent}：{exc.strerror or exc}"
            logger.warning("API Key 写入失败：%s", safe_exc_text(exc))
            return False

        self._write_error = ""
        self._saved_at = payload["saved_at"]
        return True

    def _delete_persisted(self) -> None:
        try:
            if self._store_file.is_file():
                self._store_file.unlink()
        except OSError as exc:
            logger.warning("无法删除 Key 文件：%s", safe_exc_text(exc))

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------

    def get_effective_key(self) -> str:
        """优先级：环境变量 > 运行时/已保存的 Key。"""
        env_key = get_settings().deepseek_api_key.strip()
        if env_key:
            return env_key
        with self._lock:
            return self._runtime_key.strip()

    def source(self) -> str:
        """Key 来源：env / saved（已加密保存）/ runtime（仅内存）/ none。"""
        if get_settings().has_env_api_key:
            return "env"
        with self._lock:
            if not self._runtime_key.strip():
                return "none"
            return "saved" if self._persisted else "runtime"

    def set_key(self, key: str, *, persist: bool = True) -> bool:
        """保存 Key。

        :param persist: 是否加密写入磁盘。True 时重启后仍可用。
        :returns: 是否成功写入磁盘（persist=False 时返回 False）。
        """
        cleaned = (key or "").strip()
        with self._lock:
            self._runtime_key = cleaned

        if not persistence_enabled():
            with self._lock:
                self._persisted = False
            return False

        if not cleaned:
            self._delete_persisted()
            with self._lock:
                self._persisted = False
                self._saved_at = None
            return False

        if not persist:
            # 用户选择「仅本次使用」：不落盘，并把之前保存的删掉以免混淆
            self._delete_persisted()
            with self._lock:
                self._persisted = False
                self._saved_at = None
            return False

        ok = self._write_persisted(cleaned)
        with self._lock:
            self._persisted = ok
        return ok

    def clear_key(self) -> None:
        """清除 Key（内存与磁盘）。"""
        with self._lock:
            self._runtime_key = ""
            self._persisted = False
            self._saved_at = None
        self._delete_persisted()

    def is_configured(self) -> bool:
        return bool(self.get_effective_key())

    def masked(self) -> str:
        """返回掩码，用于前端显示「已配置的 Key」。"""
        return mask_key(self.get_effective_key())

    def is_persisted(self) -> bool:
        """当前 Key 是否已加密保存到磁盘（重启后仍可用）。"""
        with self._lock:
            return self._persisted

    def saved_at(self) -> float | None:
        with self._lock:
            return self._saved_at

    def persistence_available(self) -> bool:
        """加密持久化是否可用（依赖齐全、能拿到 master key、且目标目录可写）。"""
        if not persistence_enabled():
            return False
        return self._get_cipher() is not None

    def persistence_error(self) -> str:
        """持久化不可用的原因，直接展示给用户（中文）。

        分三种情况，顺序很重要：
          1. 功能被显式关闭；
          2. 加密器初始化失败（缺少依赖 / 拿不到 master key）；
          3. 加密器正常但**写入失败**（例如目录不可写）——这是最常见的
             「用户勾了记住但没生效」的原因，必须把真实原因透出来。
        """
        if not persistence_enabled():
            return "已通过 PERSIST_API_KEY=0 关闭加密保存。"
        if self._get_cipher() is None:
            return self._cipher_error or "无法初始化加密组件。"
        return self._write_error

    def store_file_path(self) -> Path:
        """当前密文文件路径（供测试与诊断使用）。"""
        return self._store_file

    def rebind_store_file(self, path: Path) -> None:
        """切换密文文件路径并重新载入。

        仅供测试隔离使用：把存储指向临时文件，避免污染用户真实的密钥文件。
        之所以需要它，是因为 `api_key_store` 被多个模块 `from ... import` 引用，
        直接替换模块属性无法影响那些已经导入的引用。
        """
        with self._lock:
            self._store_file = path
            self._runtime_key = ""
            self._persisted = False
            self._saved_at = None
        self._cipher = None
        self._cipher_error = ""
        self._load_persisted()


api_key_store = ApiKeyStore()
