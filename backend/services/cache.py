from __future__ import annotations

import time
from collections import OrderedDict
from threading import RLock
from typing import Any, Callable, Hashable, Tuple


class TTLCache:
    def __init__(self, ttl_seconds: int = 300, max_items: int = 128):
        self.ttl_seconds = ttl_seconds
        self.max_items = max_items
        self._items: OrderedDict[Hashable, Tuple[float, Any]] = OrderedDict()
        self._lock = RLock()

    def get_or_set(self, key: Hashable, factory: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._lock:
            expires_at, value = self._items.get(key, (0, None))
            if expires_at > now:
                self._items.move_to_end(key)
                return value
            self._items.pop(key, None)

        value = factory()
        with self._lock:
            self._items[key] = (now + self.ttl_seconds, value)
            self._items.move_to_end(key)
            self._evict_locked(now)
        return value

    def peek(self, key: Hashable) -> Any:
        """The live value for key, or None, without loading or reordering anything."""
        with self._lock:
            expires_at, value = self._items.get(key, (0, None))
            return value if expires_at > time.monotonic() else None

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def stats(self) -> dict[str, int]:
        now = time.monotonic()
        with self._lock:
            active = sum(1 for expires_at, _ in self._items.values() if expires_at > now)
            return {"active_items": active, "max_items": self.max_items, "ttl_seconds": self.ttl_seconds}

    def _evict_locked(self, now: float) -> None:
        expired_keys = [key for key, (expires_at, _) in self._items.items() if expires_at <= now]
        for key in expired_keys:
            self._items.pop(key, None)

        while len(self._items) > self.max_items:
            self._items.popitem(last=False)
