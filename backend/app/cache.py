import threading
import time


class TTLCache:
    """Small in-process cache whose entries expire; safe to use from the request thread pool."""

    def __init__(self, max_items: int = 10_000):
        self._items: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()
        self._max_items = max_items

    def get(self, key: str):
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            if item[0] <= time.monotonic():
                del self._items[key]
                return None
            return item[1]

    def set(self, key: str, value, ttl: float) -> None:
        if ttl <= 0:
            return
        now = time.monotonic()
        with self._lock:
            if len(self._items) >= self._max_items:
                self._items = {k: v for k, v in self._items.items() if v[0] > now}
                if len(self._items) >= self._max_items:
                    self._items.clear()
            self._items[key] = (now + ttl, value)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
