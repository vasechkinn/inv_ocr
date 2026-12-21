from collections import OrderedDict, deque
from collections.abc import Callable
from math import ceil
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

from .config import get_settings


class SlidingWindow:
    def __init__(self) -> None:
        self._hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._lock = Lock()

    def hit(self, key: tuple[str, str], limit: int) -> None:
        with self._lock:
            now = monotonic()
            while self._hits and next(iter(self._hits.values()))[-1] <= now - 60:
                self._hits.popitem(last=False)
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= limit:
                raise HTTPException(
                    429,
                    "Too many requests",
                    headers={"Retry-After": str(ceil(60 - (now - hits[0])))},
                )
            hits.append(now)
            self._hits.move_to_end(key)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindow()


def rate_limit(scope: str, max_per_min_attr: str) -> Callable[[Request], None]:
    def check(request: Request) -> None:
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED or (
            settings.TESTING and "RATE_LIMIT_ENABLED" not in settings.model_fields_set
        ):
            return
        ip = request.client.host if request.client else "unknown"
        limiter.hit((scope, ip), getattr(settings, max_per_min_attr))

    return check
