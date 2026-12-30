"""Provider circuit-breaker policy (v7.4 P6).

Extracted from core/llm.py so failure policy lives independently of transport.
When a provider fails N whole calls in a row (after its own retries), its circuit
opens for a cooldown window and further calls fast-fail with CircuitOpenError,
letting orchestrator-level fallback switch to a backup model/provider instead of
waiting out repeated timeouts. Default OFF (opt-in via LLM_CIRCUIT_BREAKER=1).
"""

import os
import threading
import time


class CircuitOpenError(Exception):
    """Raised when a provider's circuit is open and the call is short-circuited."""


class CircuitBreaker:
    def __init__(self, threshold: int, cooldown_s: float) -> None:
        self._lock = threading.Lock()
        self._threshold = threshold
        self._cooldown_s = cooldown_s
        self._state: dict = {}  # provider -> {"failures": int, "opened_until": float}

    @property
    def enabled(self) -> bool:
        return self._threshold > 0

    def allow(self, provider: str) -> bool:
        if not self.enabled:
            return True
        with self._lock:
            st = self._state.get(provider)
            if not st or not st["opened_until"]:
                return True
            return time.monotonic() >= st["opened_until"]

    def record_success(self, provider: str) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._state[provider] = {"failures": 0, "opened_until": 0.0}

    def record_failure(self, provider: str) -> None:
        if not self.enabled:
            return
        with self._lock:
            st = self._state.setdefault(provider, {"failures": 0, "opened_until": 0.0})
            if st["opened_until"] and time.monotonic() >= st["opened_until"]:
                st["failures"] = 0  # cooldown elapsed -> half-open, start fresh
                st["opened_until"] = 0.0
            st["failures"] += 1
            if st["failures"] >= self._threshold and not st["opened_until"]:
                st["opened_until"] = time.monotonic() + self._cooldown_s
                from ...core.logger import get_logger
                get_logger("core.llm").warning("circuit opened", extra={
                    "provider": provider, "consecutive_failures": st["failures"],
                    "cooldown_s": self._cooldown_s,
                })

    def snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            return {
                p: {"failures": s["failures"],
                    "open": bool(s["opened_until"]) and now < s["opened_until"],
                    "cooldown_remaining_s": round(max(0.0, s["opened_until"] - now), 1) if s["opened_until"] else 0.0}
                for p, s in self._state.items()
            }

    def reset(self) -> None:
        with self._lock:
            self._state.clear()


def build_circuit_breaker() -> CircuitBreaker:
    enabled = str(os.environ.get("LLM_CIRCUIT_BREAKER", "")).strip().lower() in ("1", "true", "yes", "on")
    threshold = int(os.environ.get("LLM_CIRCUIT_THRESHOLD", "4") or 4) if enabled else 0
    cooldown = float(os.environ.get("LLM_CIRCUIT_COOLDOWN_S", "30") or 30)
    return CircuitBreaker(threshold=threshold, cooldown_s=cooldown)
