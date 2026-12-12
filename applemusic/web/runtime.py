"""Per-application state shared by the Web UI and desktop server."""

import hashlib
import logging
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Optional, Tuple

from applemusic.auto_token import BrowserTokenCapturer
from applemusic.client import AppleMusicClient
from applemusic.config import Config, get_config
from applemusic.matcher.engine import MatchingEngine

logger = logging.getLogger(__name__)

EnginePair = Tuple[AppleMusicClient, MatchingEngine]
EngineProvider = Callable[[], EnginePair]
Validation = Tuple[float, bool, str]
AUTH_TTL_SECONDS = 30.0


def token_hash(token: Optional[str]) -> str:
    value = (token or "").strip()
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value else ""


def is_auth_rejection(message: str) -> bool:
    return bool(re.search(r"HTTP\s+(?:401|403)\b", message))


class WebRuntime:
    def __init__(self):
        self._engine_lock = threading.Lock()
        self._engine: Optional[EnginePair] = None
        self._fingerprint: Optional[str] = None
        self.auth_cache: dict[str, Validation] = {}
        self._login: Optional[Tuple[BrowserTokenCapturer, Future]] = None
        self._login_lock = threading.Lock()
        self._pool: Optional[ThreadPoolExecutor] = None
        self._pool_lock = threading.Lock()

    def get_shared_engine(self, force_reload: bool = False) -> EnginePair:
        """Publish the client and engine together. Existing requests keep their pair."""
        with self._engine_lock:
            config = get_config()
            fingerprint = config.get_fingerprint()
            if force_reload or self._engine is None or self._fingerprint != fingerprint:
                client = AppleMusicClient(config)
                self._engine = client, MatchingEngine(client, config)
                self._fingerprint = fingerprint
            return self._engine

    def invalidate_shared_engine(self) -> None:
        with self._engine_lock:
            self._engine = None
            self._fingerprint = None

    def cached_validation(self, key: str) -> Optional[Validation]:
        cached = self.auth_cache.get(key)
        if cached and time.time() - cached[0] < AUTH_TTL_SECONDS:
            return cached
        return None

    def cache_validation(self, key: str, valid: bool, info: str) -> None:
        # Transient failures must not invalidate a login or extend its TTL.
        if key and (valid or is_auth_rejection(info)):
            self.auth_cache[key] = (time.time(), valid, info)

    def on_auto_token_saved(self, saved_config: Config) -> None:
        key = token_hash(saved_config.media_user_token)
        self.cache_validation(key, True, saved_config.storefront or "cn")
        self.invalidate_shared_engine()
        logger.info("Auto-login token saved: shared engine invalidated and auth cache updated")

    def login_status(self) -> Optional[dict]:
        with self._login_lock:
            return self._login[0].get_state() if self._login else None

    def start_login(self) -> Optional[dict]:
        """Submit at most one login, including the time before its browser launches."""
        with self._login_lock:
            if self._login and not self._login[1].done():
                return self._login[0].get_state()
            capturer = BrowserTokenCapturer(on_token_saved=self.on_auto_token_saved)
            future = self.pool.submit(capturer.capture, timeout_seconds=240)
            self._login = capturer, future
            return None

    def cancel_login(self) -> None:
        with self._login_lock:
            if self._login:
                capturer, future = self._login
                self._login = None
                if not future.cancel() and not future.done():
                    capturer.cancel()

    @property
    def pool(self) -> ThreadPoolExecutor:
        with self._pool_lock:
            if self._pool is None:
                self._pool = ThreadPoolExecutor(max_workers=8)
            return self._pool

    def shutdown(self) -> None:
        """Stop background work when the server exits, including on desktop close."""
        self.cancel_login()
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool:
            pool.shutdown(wait=False, cancel_futures=True)
