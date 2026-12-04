"""In-memory sliding-window rate limiting (zero cost, no Redis).

Counts live in the process, so each gateway replica limits on its own and counts reset on restart. That is
enough for the single-VM deployment; a shared store (Redis) can replace SlidingWindowLimiter later without
changing callers.

client_ip() trusts X-Forwarded-For only when the direct peer is a trusted proxy. The default is loopback only:
with Docker port publishing, outside clients can appear to come from a private bridge address, so trusting
private ranges by default would let anyone choose their own bucket. The production overlay
(scripts/deploy/docker-compose.prod.yml) adds the bridge ranges because there the gateway port is bound to
127.0.0.1 and only Nginx, which replaces the header, can reach it.
"""

import ipaddress
import math
import os
import threading
import time
from collections import deque
from dataclasses import dataclass

DEFAULT_TRUSTED = "127.0.0.0/8,::1/128"


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: int = 0
    remaining: int = 0


class SlidingWindowLimiter:
    def __init__(self, max_keys: int = 50_000):
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys

    def hit(self, key: str, limit: int, window: float, now: float | None = None) -> Decision:
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                if len(self._hits) >= self._max_keys:
                    self._prune(now, window)
                hits = self._hits[key] = deque()
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return Decision(False, max(1, math.ceil(hits[0] + window - now)), 0)
            hits.append(now)
            return Decision(True, 0, limit - len(hits))

    def count(self, key: str, window: float, now: float | None = None) -> tuple[int, int]:
        """(hits in the window, seconds until the oldest expires) without recording a hit."""
        now = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits.get(key)
            if not hits:
                return 0, 0
            while hits and hits[0] <= now - window:
                hits.popleft()
            return len(hits), (max(1, math.ceil(hits[0] + window - now)) if hits else 0)

    def record(self, key: str, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            if key not in self._hits and len(self._hits) >= self._max_keys:
                self._prune(now, 3600)
            self._hits.setdefault(key, deque()).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _prune(self, now: float, window: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= now - window]:
            del self._hits[key]
        if len(self._hits) >= self._max_keys:  # still full: drop the oldest half rather than grow without bound
            for key in sorted(self._hits, key=lambda k: self._hits[k][-1])[: self._max_keys // 2]:
                del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def trusted_networks(raw: str | None = None) -> list:
    raw = os.getenv("TRUSTED_PROXIES", DEFAULT_TRUSTED) if raw is None else raw
    return [ipaddress.ip_network(part.strip(), strict=False) for part in raw.split(",") if part.strip()]


def _is_trusted(ip: str, networks: list) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def client_ip(peer: str | None, forwarded_for: str | None, networks: list) -> str:
    """The client address: the right-most X-Forwarded-For entry not added by one of our own proxies."""
    peer = peer or "unknown"
    if not forwarded_for or not _is_trusted(peer, networks):
        return peer
    for hop in reversed([h.strip() for h in forwarded_for.split(",") if h.strip()]):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer  # malformed chain: don't let arbitrary text become a rate-limit key
        if not _is_trusted(hop, networks):
            return hop
    return peer
