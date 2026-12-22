import hashlib
import time
from threading import Lock


class RateLimiter:

    def __init__(self, min_interval=2.1):
        self.min_interval = min_interval
        self.next_allowed = 0.0
        self.lock = Lock()

    def wait(self):
        with self.lock:

            now = time.monotonic()

            if now < self.next_allowed:
                time.sleep(self.next_allowed - now)

            self.next_allowed = (
                time.monotonic() + self.min_interval
            )

    def defer(self, seconds):
        with self.lock:
            self.next_allowed = max(
                self.next_allowed,
                time.monotonic() + seconds
            )


_limiters = {}
_registry_lock = Lock()


def get_rate_limiter(base_url, api_key):

    key_hash = hashlib.sha256(
        api_key.encode("utf-8")
    ).hexdigest()

    identity = (base_url.rstrip("/"), key_hash)

    with _registry_lock:

        if identity not in _limiters:
            _limiters[identity] = RateLimiter()

        return _limiters[identity]