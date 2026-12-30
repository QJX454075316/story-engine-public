"""Retry policy (v7.4 P6).

Encapsulates the "should this exception be retried and for how long" decision so
transport code (core/llm.py) no longer inlines it. Pure and HTTP-free: unit
tests exercise it without any network.
"""

import random
from typing import Optional

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 529}
NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404}
DEFAULT_MAX_RETRIES = 3
DEFAULT_BASE_DELAY = 1.0


class RetryPolicy:
    def __init__(self, max_retries: int = DEFAULT_MAX_RETRIES,
                 base_delay: float = DEFAULT_BASE_DELAY):
        self.max_retries = max_retries
        self.base_delay = base_delay

    def is_retryable(self, exc: Exception) -> bool:
        """Determine if an exception is transient and worth retrying."""
        if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
            return True
        msg = str(exc).lower()
        for code in RETRYABLE_STATUS_CODES:
            if str(code) in msg:
                return True
        for code in NON_RETRYABLE_STATUS_CODES:
            if str(code) in msg:
                return False
        if "rate" in msg and "limit" in msg:
            return True
        if "timeout" in msg or "timed out" in msg:
            return True
        if "connection" in msg and ("reset" in msg or "refused" in msg or "error" in msg):
            return True
        if "overloaded" in msg or "capacity" in msg:
            return True
        return False

    def extract_retry_after(self, exc: Exception) -> Optional[float]:
        """Extract Retry-After header value from exception if present."""
        resp = getattr(exc, "response", None)
        if resp is not None:
            headers = getattr(resp, "headers", {}) or {}
            val = headers.get("retry-after") or headers.get("Retry-After")
            if val:
                try:
                    return float(val)
                except (ValueError, TypeError):
                    pass
        return None

    def compute_delay(self, attempt: int, retry_after: Optional[float] = None) -> float:
        """Delay before the next attempt: honor Retry-After, else expo backoff+jitter."""
        if retry_after:
            return retry_after
        return self.base_delay * (2 ** attempt) + random.uniform(0, 0.5)


DEFAULT_RETRY_POLICY = RetryPolicy()
