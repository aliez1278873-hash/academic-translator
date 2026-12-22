"""服务端内存翻译缓存（LRU + TTL）。

为什么在服务端也做缓存：前端 IndexedDB 缓存只覆盖同一个浏览器；服务端缓存
可以在重复请求（例如同一段文本在两个浮窗中被翻译）时**完全避免调用 DeepSeek**，
从而同时降低延迟与费用。

注意：本缓存只保存「用户主动选中并提交翻译的文本片段」，**不保存 PDF 全文**，
符合安全要求中「不在服务器永久保存论文全文」的约束。
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True)
class CacheEntry:
    value: str
    created_at: float
    hits: int = 0


def make_cache_key(*parts: str) -> str:
    """对参与缓存的字段做稳定哈希。

    调用方传入原文、上下文、版本、模型等影响译文的字段。
    这样修改 Prompt 版本后旧缓存会自动失效，不会返回过时译文。
    """
    hasher = hashlib.sha256()
    for part in parts:
        hasher.update((part or "").encode("utf-8"))
        # 用不可打印分隔符避免 "ab"+"c" 与 "a"+"bc" 撞键
        hasher.update(b"\x1f")
    return hasher.hexdigest()


class TranslationCache:
    """线程安全的 LRU + TTL 缓存。"""

    def __init__(self, max_entries: int = 2048, ttl_seconds: int = 86400) -> None:
        self._max_entries = max(1, max_entries)
        self._ttl = max(0, ttl_seconds)
        self._data: "OrderedDict[str, CacheEntry]" = OrderedDict()
        self._lock = threading.Lock()
        self._stats = {"hits": 0, "misses": 0, "evictions": 0}

    def _expired(self, entry: CacheEntry, now: float) -> bool:
        return self._ttl > 0 and (now - entry.created_at) > self._ttl

    def get(self, key: str) -> str | None:
        now = time.time()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                self._stats["misses"] += 1
                return None
            if self._expired(entry, now):
                del self._data[key]
                self._stats["misses"] += 1
                return None
            # 命中后移到队尾（最近使用）
            self._data.move_to_end(key)
            self._data[key] = CacheEntry(entry.value, entry.created_at, entry.hits + 1)
            self._stats["hits"] += 1
            return entry.value

    def set(self, key: str, value: str) -> None:
        if not value:
            return
        with self._lock:
            self._data[key] = CacheEntry(value, time.time())
            self._data.move_to_end(key)
            while len(self._data) > self._max_entries:
                self._data.popitem(last=False)
                self._stats["evictions"] += 1

    def clear(self) -> int:
        with self._lock:
            count = len(self._data)
            self._data.clear()
            return count

    def purge_expired(self) -> int:
        now = time.time()
        with self._lock:
            stale = [k for k, v in self._data.items() if self._expired(v, now)]
            for key in stale:
                del self._data[key]
            return len(stale)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._data),
                "max_entries": self._max_entries,
                "ttl_seconds": self._ttl,
                **self._stats,
            }


#: 进程级单例
_settings = get_settings()
translation_cache = TranslationCache(
    max_entries=_settings.cache_max_entries,
    ttl_seconds=_settings.cache_ttl_seconds,
)
