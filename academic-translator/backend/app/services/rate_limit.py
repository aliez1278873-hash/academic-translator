"""本地请求频率限制。

两层保护：
1. **突发限制**（burst）：极短时间内的密集请求直接拒绝，防止误触/脚本刷接口。
2. **滑动窗口限制**（per minute）：限制每分钟请求数。

同时提供一个全局并发上限，避免用户一次选中大量文本时并发打满上游。
"""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowLimiter:
    """滑动窗口限流器（线程安全）。"""

    def __init__(self, max_events: int, window_seconds: float) -> None:
        self._max_events = max(1, max_events)
        self._window = max(0.1, window_seconds)
        self._events: deque[float] = deque()
        self._lock = threading.Lock()

    def check(self) -> tuple[bool, float]:
        """检查是否允许一次请求。

        返回 (是否允许, 需要等待的秒数)。允许时也会记录本次请求。
        """
        now = time.time()
        with self._lock:
            cutoff = now - self._window
            while self._events and self._events[0] <= cutoff:
                self._events.popleft()

            if len(self._events) >= self._max_events:
                # 最早的事件滚出窗口即可放行
                wait = self._window - (now - self._events[0])
                return False, max(0.05, wait)

            self._events.append(now)
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()

    @property
    def current(self) -> int:
        now = time.time()
        with self._lock:
            cutoff = now - self._window
            while self._events and self._events[0] <= cutoff:
                self._events.popleft()
            return len(self._events)


class ConcurrencyGuard:
    """简单的在途请求计数守卫。"""

    def __init__(self, limit: int) -> None:
        self._limit = max(1, limit)
        self._active = 0
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        with self._lock:
            if self._active >= self._limit:
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)

    @property
    def active(self) -> int:
        with self._lock:
            return self._active
