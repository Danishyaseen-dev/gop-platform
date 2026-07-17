"""
Tiny in-memory sliding-window rate limiter.

No external services (honours the SQLite-only, zero-dependency constraint). It is
per-process: with multiple workers each has its own window, so for a hard,
cluster-wide guarantee put a limiter at the proxy/gateway. For a single-process
deployment (the default here) it is effective against brute force and floods.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

_lock = threading.Lock()
_hits: dict[str, deque[float]] = defaultdict(deque)


def check(key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """
    Record a hit for `key`. Returns (allowed, retry_after_seconds).
    allowed is False once more than `limit` hits fall inside the window.
    """
    now = time.time()
    cutoff = now - window_seconds
    with _lock:
        q = _hits[key]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            retry = int(q[0] + window_seconds - now) + 1
            return False, max(retry, 1)
        q.append(now)
        # opportunistic cleanup so the dict doesn't grow unbounded
        if len(_hits) > 10000:
            for k in [k for k, v in list(_hits.items()) if not v or v[-1] < cutoff]:
                _hits.pop(k, None)
        return True, 0


def reset(key: str) -> None:
    """Clear a key's window (e.g. after a successful login)."""
    with _lock:
        _hits.pop(key, None)
