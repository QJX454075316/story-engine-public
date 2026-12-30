"""Tests for the opt-in provider circuit breaker (v7.2 P5)."""

import unittest
from unittest.mock import patch

from python_langgraph.core.llm import (
    CircuitOpenError,
    _CircuitBreaker,
    complete,
    get_circuit_breaker_state,
    reset_circuit_breaker,
)


class CircuitBreakerUnitTest(unittest.TestCase):
    def test_disabled_by_default(self):
        cb = _CircuitBreaker(threshold=0, cooldown_s=30)
        self.assertFalse(cb.enabled)
        for _ in range(10):
            cb.record_failure("p")
        self.assertTrue(cb.allow("p"))  # never opens when disabled

    def test_opens_after_threshold(self):
        cb = _CircuitBreaker(threshold=3, cooldown_s=60)
        for _ in range(2):
            cb.record_failure("p")
        self.assertTrue(cb.allow("p"))  # still closed
        cb.record_failure("p")  # 3rd -> open
        self.assertFalse(cb.allow("p"))
        snap = cb.snapshot()
        self.assertTrue(snap["p"]["open"])
        self.assertEqual(snap["p"]["failures"], 3)

    def test_success_resets(self):
        cb = _CircuitBreaker(threshold=2, cooldown_s=60)
        cb.record_failure("p")
        cb.record_success("p")
        cb.record_failure("p")
        self.assertTrue(cb.allow("p"))  # counter was reset, only 1 failure

    def test_cooldown_elapsed_allows_half_open(self):
        cb = _CircuitBreaker(threshold=1, cooldown_s=0.0)
        cb.record_failure("p")  # opens, but cooldown 0 -> immediately half-open
        self.assertTrue(cb.allow("p"))


class CircuitBreakerIntegrationTest(unittest.TestCase):
    def tearDown(self):
        reset_circuit_breaker()  # restore default (disabled) for other tests

    def test_complete_short_circuits_when_open(self):
        with patch.dict("os.environ", {
            "LLM_CIRCUIT_BREAKER": "1", "LLM_CIRCUIT_THRESHOLD": "2",
            "LLM_CIRCUIT_COOLDOWN_S": "60",
        }):
            reset_circuit_breaker()
            # non-retryable 400 -> no retry/sleep, records one failure per call
            with patch("python_langgraph.core.llm._complete_once",
                       side_effect=RuntimeError("400 bad request")):
                for _ in range(2):
                    with self.assertRaises(RuntimeError):
                        complete("s", "u", provider="openai_compatible")
            state = get_circuit_breaker_state()
            self.assertTrue(state["openai_compatible"]["open"])
            # circuit now open: next call fast-fails without touching _complete_once
            with patch("python_langgraph.core.llm._complete_once",
                       side_effect=AssertionError("should not be called")):
                with self.assertRaises(CircuitOpenError):
                    complete("s", "u", provider="openai_compatible")

    def test_default_off_never_opens(self):
        reset_circuit_breaker()  # default env -> disabled
        with patch("python_langgraph.core.llm._complete_once",
                   side_effect=RuntimeError("400 bad request")):
            for _ in range(5):
                with self.assertRaises(RuntimeError):
                    complete("s", "u", provider="openai_compatible")
        self.assertEqual(get_circuit_breaker_state(), {})


if __name__ == "__main__":
    unittest.main()
