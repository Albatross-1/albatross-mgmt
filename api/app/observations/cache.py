"""Short-lived, shared read results for concurrent console requests."""

from collections import OrderedDict
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from threading import Lock
from time import monotonic


class ObservationCache[K: Hashable, V]:
    def __init__(self, *, capacity: int, ttl: float):
        self.capacity = capacity
        self.ttl = ttl
        self._values: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._pending: dict[K, Future[V]] = {}
        self._lock = Lock()

    def read(self, key: K, load: Callable[[], V]) -> V:
        with self._lock:
            started = monotonic()
            if cached := self._values.get(key):
                expires_at, value = cached
                if started < expires_at:
                    self._values.move_to_end(key)
                    return value
                del self._values[key]
            pending = self._pending.get(key)
            if pending is None:
                leader = True
                pending = self._pending[key] = Future()
            else:
                leader = False
        if not leader:
            return pending.result()

        try:
            value = load()
        except BaseException as exc:
            pending.set_exception(exc)
            with self._lock:
                del self._pending[key]
            raise
        with self._lock:
            expires_at = started + self.ttl
            if expires_at > monotonic():
                self._values[key] = (expires_at, value)
                if len(self._values) > self.capacity:
                    self._values.popitem(last=False)
            pending.set_result(value)
            del self._pending[key]
        return value
