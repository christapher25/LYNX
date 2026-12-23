"""APP-3: per-IP and per-token rate limits for the API (R23-2b). A fixed window per key in Redis (INCR plus EXPIRE in one transaction). Redis comes only
through config.REDIS_URL (password-protected, localhost).

Keys: the visitor's network address (client_key) on every route, and, when a bearer token is presented, a second counter keyed by the token's sha256
(the token itself never reaches Redis). Sign-in-class routes (SIGNIN_PREFIXES) have their own, stricter per-address counter.

The visitor's address is the peer address. Only when the peer is loopback (the reverse proxy or the website on the same server) is X-Forwarded-For
read, and only as one single address; a second header, a list, a port, a zone or anything else falls back to the peer. So whoever can connect from
loopback is trusted to name the visitor. uvicorn's own proxy handling is off (api/server.py): this is the only rule. An IPv6 visitor is counted by
its /64, because one subscriber usually holds a whole /64 and could otherwise take a fresh allowance for every address.

When Redis is unavailable (down, timing out, or not configured): sign-in-class routes FAIL CLOSED (503, nobody can sign in unthrottled); every other
route fails OPEN with a WARNING (a Redis outage must not take the read-only signal service down). After a failure the store is not asked again for
DOWN_RETRY_S seconds, so a dead Redis costs one short timeout, not one per request.
"""
from __future__ import annotations

import hashlib
import ipaddress
import math
import threading
import time
from dataclasses import dataclass

from loguru import logger

SIGNIN_PREFIXES = ("/v1/auth/", "/v1/recovery/", "/v1/me/")      # /v1/me/: consent, export, deletion (ACCOUNT-1)
WINDOW_S = 60
DOWN_RETRY_S = 5.0
_WARN_EVERY_S = 60.0


@dataclass(frozen=True)
class Limits:
    ip_per_window: int = 120
    token_per_window: int = 60
    signin_per_window: int = 10
    window_s: int = WINDOW_S


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    status: int = 200                  # 429 over the limit, 503 sign-in route with the limiter down
    retry_after: int = 0
    degraded: bool = False             # allowed only because Redis is down (fail open)


class StoreDown(Exception):
    """The counter store cannot be reached."""


class RedisStore:
    """hit(key, window_s) -> the count in the current window. One transaction: INCR, then EXPIRE only when the key is new (NX)."""

    def __init__(self, url: str | None = None, timeout_s: float = 0.25):
        self._url, self._timeout, self._client = url, timeout_s, None

    def _redis(self):
        if self._client is None:
            import redis
            from config import REDIS_URL
            self._client = redis.Redis.from_url(self._url or REDIS_URL, socket_timeout=self._timeout, socket_connect_timeout=self._timeout,
                                                health_check_interval=0)
        return self._client

    def hit(self, key: str, window_s: int) -> int:
        try:
            pipe = self._redis().pipeline(transaction=True)
            pipe.incr(key)
            pipe.expire(key, window_s + 1, nx=True)
            return int(pipe.execute()[0])
        except Exception as exc:                                         # noqa: BLE001 - redis errors, a missing setting, a missing package
            raise StoreDown(type(exc).__name__) from None                # the type only: never a URL or a password


def is_signin_route(path: str) -> bool:
    return path.startswith(SIGNIN_PREFIXES)


def _address(text: str):
    if "%" in text:
        return None
    try:
        a = ipaddress.ip_address(text)
    except ValueError:
        return None
    return getattr(a, "ipv4_mapped", None) or a


def client_key(peer: str, forwarded: list[str]) -> str:
    """What the per-address counters are keyed by; see the module text. `forwarded` holds every X-Forwarded-For header as received."""
    a = _address(peer)
    if a is None:
        return peer
    if a.is_loopback and len(forwarded) == 1:
        a = _address(forwarded[0]) or a
    if a.version == 6 and not a.is_loopback:
        return str(ipaddress.ip_network((a, 64), strict=False))
    return str(a)


def token_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]


class Limiter:
    def __init__(self, store, limits: Limits = Limits(), clock=time.time):
        self.store, self.limits, self._clock = store, limits, clock
        self._down_until = 0.0
        self._last_warn = 0.0
        self._lock = threading.Lock()

    def _retry_after(self) -> int:
        w = self.limits.window_s
        return max(1, math.ceil(w - (self._clock() % w)))

    def _window(self) -> int:
        return int(self._clock() // self.limits.window_s)

    def _warn(self, reason: str) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last_warn < _WARN_EVERY_S:
                return
            self._last_warn = now
        logger.warning("rate limiter unavailable ({}): read-only routes are served without limits until it is back", reason)

    def check(self, path: str, ip: str, token: str | None) -> Verdict:
        signin = is_signin_route(path)
        now = time.monotonic()
        if now < self._down_until:
            return self._down(signin, "store down, not retried yet")
        w, lim = self._window(), self.limits
        counters = [("signin" if signin else "ip", ip, lim.signin_per_window if signin else lim.ip_per_window)]
        if token is not None and not signin:
            counters.append(("tok", token_key(token), lim.token_per_window))
        try:
            for scope, ident, cap in counters:
                if self.store.hit(f"lynx:rl:{scope}:{ident}:{w}", lim.window_s) > cap:
                    return Verdict(False, 429, self._retry_after())
        except StoreDown as exc:
            self._down_until = time.monotonic() + DOWN_RETRY_S
            return self._down(signin, str(exc))
        return Verdict(True)

    def _down(self, signin: bool, reason: str) -> Verdict:
        if signin:
            logger.error("rate limiter unavailable ({}): sign-in route refused (fail closed)", reason)
            return Verdict(False, 503, int(DOWN_RETRY_S))
        self._warn(reason)
        return Verdict(True, degraded=True)


def _default_store():
    return RedisStore()


class LazyStore:
    """The default store of create_app(): the real one is built at the first request, so importing the API needs no Redis setting."""

    def __init__(self):
        self._store = None

    def hit(self, key: str, window_s: int) -> int:
        if self._store is None:
            self._store = _default_store()
        return self._store.hit(key, window_s)
