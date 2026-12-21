"""A dict that cannot grow without limit, for the server's in-memory caches.

Most caches here were plain dicts checked for freshness on read and never
emptied: every stock anyone opened, and every distinct screener download, stayed
in memory until the 512 MB server ran out and was restarted (Dec 2026: one
instance climbed from ~290 MB to ~470 MB over 4-6 days, then OOM).

A ``BoundedCache`` reads and writes like a dict, so callers keep their own
freshness checks, but it:

* holds at most ``maxsize`` entries: storing one more drops the least recently
  used;
* keeps an entry at most ``max_age`` seconds after it was stored: on every write
  older entries are dropped, and a read of one finds nothing.

``max_age`` is how long an entry is worth *keeping*, which may be longer than the
caller's freshness window: a quote older than two minutes is refreshed, but is
still the best answer for a while if Yahoo is down.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterator, MutableMapping
from typing import Any


class BoundedCache(MutableMapping):
    def __init__(self, maxsize: int, max_age: float | None = None, clock: Callable[[], float] = time.time):
        if maxsize < 1:
            raise ValueError("maxsize must be at least 1")
        self.maxsize = maxsize
        self.max_age = max_age
        self._clock = clock
        # key -> (stored_at, value), least recently used first.
        self._data: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()
        self._lock = threading.RLock()

    def _expired(self, stored_at: float, now: float) -> bool:
        return self.max_age is not None and now - stored_at >= self.max_age

    def _drop_expired(self, now: float) -> None:
        if self.max_age is None:
            return
        for key in [k for k, (stored_at, _) in self._data.items() if self._expired(stored_at, now)]:
            del self._data[key]

    def __setitem__(self, key: Hashable, value: Any) -> None:
        with self._lock:
            now = self._clock()
            self._drop_expired(now)
            self._data.pop(key, None)
            while len(self._data) >= self.maxsize:
                self._data.popitem(last=False)
            self._data[key] = (now, value)

    def __getitem__(self, key: Hashable) -> Any:
        with self._lock:
            stored_at, value = self._data[key]
            if self._expired(stored_at, self._clock()):
                del self._data[key]
                raise KeyError(key)
            self._data.move_to_end(key)
            return value

    def __delitem__(self, key: Hashable) -> None:
        with self._lock:
            del self._data[key]

    def __contains__(self, key: object) -> bool:
        with self._lock:
            item = self._data.get(key)  # type: ignore[call-overload]
            return item is not None and not self._expired(item[0], self._clock())

    def __iter__(self) -> Iterator[Hashable]:
        # A copy, so another thread's write can't break the loop.
        with self._lock:
            now = self._clock()
            return iter([k for k, (stored_at, _) in self._data.items() if not self._expired(stored_at, now)])

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __repr__(self) -> str:
        return f"BoundedCache(maxsize={self.maxsize}, max_age={self.max_age}, size={len(self)})"
