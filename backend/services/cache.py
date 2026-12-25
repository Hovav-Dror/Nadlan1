from __future__ import annotations

import time
import weakref
from collections import OrderedDict
from threading import RLock, Timer, current_thread
from typing import Any, Callable, Hashable, Optional, Tuple


class TTLCache:
    """LRU limited by item count and optionally by measured size.

    Only weighted caches schedule idle expiry. One timer per cache, started
    lazily (after Gunicorn forks), wakes at the earliest possible expiry.
    """

    def __init__(self, ttl_seconds: int = 300, max_items: int = 128, *,
                 max_bytes: Optional[int] = None, size_of: Callable[[Any], int] = lambda _: 0):
        self.ttl_seconds = ttl_seconds
        self.max_items = max_items
        self.max_bytes = max_bytes
        self._size_of = size_of
        self._bytes = 0
        self._items: OrderedDict[Hashable, Tuple[float, Any, int]] = OrderedDict()
        self._lock = RLock()
        self._timer: Optional[Timer] = None
        self.on_idle_expire: Optional[Callable[[], None]] = None

    def get_or_set(self, key: Hashable, factory: Callable[[], Any]) -> Any:
        with self._lock:
            self._expire_locked()
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key][1]

        value = factory()
        if self.ttl_seconds <= 0 or self.max_items <= 0 or self.max_bytes == 0:
            return value
        size = self._size_of(value)
        if self.max_bytes is not None and size > self.max_bytes:
            return value
        with self._lock:
            self._expire_locked()
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key][1]
            self._items[key] = (time.monotonic() + self.ttl_seconds, value, size)
            self._bytes += size
            while len(self._items) > self.max_items or (self.max_bytes is not None and self._bytes > self.max_bytes):
                self._bytes -= self._items.popitem(last=False)[1][2]
            self._schedule_locked()
        return value

    def peek(self, key: Hashable) -> Any:
        """The live value for key, or None, without loading or reordering anything."""
        with self._lock:
            self._expire_locked()
            return self._items[key][1] if key in self._items else None

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def stats(self) -> dict[str, int]:
        with self._lock:
            self._expire_locked()
            result = {"active_items": len(self._items), "max_items": self.max_items, "ttl_seconds": self.ttl_seconds}
            if self.max_bytes is not None:
                result.update(bytes=self._bytes, max_bytes=self.max_bytes)
            return result

    def _expire_locked(self) -> bool:
        now = time.monotonic()
        expired = [k for k, (expires, _, _) in self._items.items() if expires <= now]
        for key in expired:
            self._bytes -= self._items.pop(key)[2]
        return bool(expired)

    def _schedule_locked(self) -> None:
        if self.max_bytes is None or not self._items or self._timer is not None:
            return
        deadline = min(item[0] for item in self._items.values())
        timer = Timer(max(0, deadline - time.monotonic()), self._wake, (weakref.ref(self),))
        timer.daemon = True
        self._timer = timer
        timer.start()

    @staticmethod
    def _wake(ref):
        cache = ref()
        if cache is not None:
            with cache._lock:
                if cache._timer is not current_thread():
                    return
                cache._timer = None
                expired = cache._expire_locked()
                cache._schedule_locked()
                callback = cache.on_idle_expire
            # A timer can drop large frames long after the last request teardown.
            if expired and callback is not None:
                callback()
