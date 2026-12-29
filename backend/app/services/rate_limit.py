import ipaddress
import math
import threading
import time
from collections import OrderedDict, deque
from typing import Deque, Dict, Tuple

from fastapi import HTTPException, Request, Response

from app.core.config import settings

MAX_RATE_LIMIT_BUCKETS = 10_000
_SWEEP_EVERY_N_CALLS = 64


class RateLimiter:
    """Thread-safe, memory-bounded in-memory sliding-window rate limiter."""

    def __init__(self, max_buckets: int = MAX_RATE_LIMIT_BUCKETS) -> None:
        self._lock = threading.Lock()
        self._max_buckets = max_buckets
        self._buckets: "OrderedDict[str, Tuple[Deque[float], float]]" = OrderedDict()
        self._calls_since_sweep = 0

    def _sweep_locked(self, now: float) -> None:
        stale_keys = [
            key
            for key, (dq, window_s) in self._buckets.items()
            if not dq or dq[-1] <= (now - window_s)
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)

    def check(
        self, key: str, limit: int, window_seconds: int, cost: int = 1
    ) -> Tuple[bool, int, int]:
        """Returns (allowed, remaining, retry_after_seconds)."""
        now = time.monotonic()
        win = float(window_seconds)
        cutoff = now - win
        effective_cost = max(1, int(cost))
        with self._lock:
            self._calls_since_sweep += 1
            if self._calls_since_sweep >= _SWEEP_EVERY_N_CALLS:
                self._calls_since_sweep = 0
                self._sweep_locked(now)

            entry = self._buckets.get(key)
            if entry is None:
                while len(self._buckets) >= self._max_buckets:
                    self._buckets.popitem(last=False)
                dq: Deque[float] = deque()
            else:
                dq = entry[0]
                self._buckets.move_to_end(key)

            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) + effective_cost > limit:
                retry_after = (
                    max(1, math.ceil((dq[0] + win) - now)) if dq else max(1, window_seconds)
                )
                self._buckets[key] = (dq, win)
                return False, 0, retry_after

            for _ in range(effective_cost):
                dq.append(now)
            self._buckets[key] = (dq, win)
            remaining = max(0, limit - len(dq))
            return True, remaining, 0

    def bucket_count(self) -> int:
        with self._lock:
            return len(self._buckets)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._calls_since_sweep = 0


rate_limiter = RateLimiter()


def _ip_in_trusted_proxies(ip_str: str) -> bool:
    if not ip_str or not settings.trusted_proxy_ips:
        return False
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for raw_net in settings.trusted_proxy_ips:
        try:
            if addr in ipaddress.ip_network(raw_net, strict=False):
                return True
        except ValueError:
            continue
    return False


def get_client_ip(request: Request) -> str:
    peer_ip = request.client.host if (request.client and request.client.host) else "unknown"
    if _ip_in_trusted_proxies(peer_ip):
        cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
        if cf_ip:
            try:
                return str(ipaddress.ip_address(cf_ip))
            except ValueError:
                pass
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            # Walk right-to-left skipping trusted proxy hops
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            for candidate in reversed(parts):
                try:
                    normalized = str(ipaddress.ip_address(candidate))
                except ValueError:
                    continue
                if not _ip_in_trusted_proxies(normalized):
                    return normalized
    return peer_ip


def enforce_rate_limit(
    request: Request,
    response: Response,
    *,
    scope: str,
    subject: str,
    limit: int,
    window_seconds: int,
    cost: int = 1,
    detail: str = "Rate limit exceeded. Please wait before trying again.",
) -> None:
    if not settings.rate_limit_enabled or settings.auth_mode != "multiuser":
        return
    bucket_key = f"{scope}:{subject}"
    allowed, remaining, retry_after = rate_limiter.check(
        bucket_key, limit, window_seconds, cost=cost
    )
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
    }
    response.headers["X-RateLimit-Limit"] = headers["X-RateLimit-Limit"]
    response.headers["X-RateLimit-Remaining"] = headers["X-RateLimit-Remaining"]
    request.state.rate_limit_headers = headers
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=detail,
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
