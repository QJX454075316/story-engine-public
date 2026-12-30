#!/usr/bin/env python3
"""v7.4 P6: LLM policy layer (retry / circuit breaker / fallback) — no HTTP."""

import unittest

from python_langgraph.llm.policies.retry import RetryPolicy
from python_langgraph.llm.policies.circuit_breaker import (
    CircuitBreaker,
    CircuitOpenError,
)
from python_langgraph.llm.policies.fallback import (
    build_fallback_configs,
    is_creative_stage,
)


class RetryPolicyTest(unittest.TestCase):
    def setUp(self):
        self.policy = RetryPolicy()

    def test_transient_errors_retryable(self):
        self.assertTrue(self.policy.is_retryable(TimeoutError("x")))
        self.assertTrue(self.policy.is_retryable(Exception("429 rate limit")))
        self.assertTrue(self.policy.is_retryable(Exception("503 overloaded")))

    def test_client_errors_not_retryable(self):
        self.assertFalse(self.policy.is_retryable(Exception("400 bad request")))
        self.assertFalse(self.policy.is_retryable(Exception("401 unauthorized")))

    def test_extract_retry_after(self):
        exc = Exception("rate limited")
        exc.response = type("R", (), {"headers": {"retry-after": "3.5"}})()
        self.assertEqual(self.policy.extract_retry_after(exc), 3.5)
        self.assertIsNone(self.policy.extract_retry_after(Exception("none")))

    def test_compute_delay_honors_retry_after(self):
        self.assertEqual(self.policy.compute_delay(0, retry_after=7.0), 7.0)
        d = self.policy.compute_delay(2)
        self.assertGreaterEqual(d, 4.0)  # base 1.0 * 2^2


class CircuitBreakerTest(unittest.TestCase):
    def test_disabled_breaker_always_allows(self):
        cb = CircuitBreaker(threshold=0, cooldown_s=30)
        self.assertTrue(cb.allow("p"))
        for _ in range(10):
            cb.record_failure("p")
        self.assertTrue(cb.allow("p"))

    def test_opens_after_threshold(self):
        cb = CircuitBreaker(threshold=2, cooldown_s=60)
        cb.record_failure("p")
        self.assertTrue(cb.allow("p"))
        cb.record_failure("p")
        self.assertFalse(cb.allow("p"))
        self.assertTrue(cb.snapshot()["p"]["open"])

    def test_success_resets_failures(self):
        cb = CircuitBreaker(threshold=2, cooldown_s=60)
        cb.record_failure("p")
        cb.record_success("p")
        cb.record_failure("p")
        self.assertTrue(cb.allow("p"))

    def test_circuit_open_error_is_exception(self):
        self.assertTrue(issubclass(CircuitOpenError, Exception))


class FallbackPolicyTest(unittest.TestCase):
    @staticmethod
    def _norm(cfg):
        return cfg

    def test_creative_stage_detection(self):
        self.assertTrue(is_creative_stage("writer"))
        self.assertTrue(is_creative_stage("Scene"))
        self.assertFalse(is_creative_stage("planner"))
        self.assertFalse(is_creative_stage(""))

    def test_model_level_fallbacks(self):
        cfg = {"provider": "openai_compatible", "model": "a",
               "fallback_models": ["b", "c"]}
        out = build_fallback_configs(cfg, self._norm)
        self.assertEqual([c["model"] for c in out], ["b", "c"])

    def test_provider_level_fallback_appended(self):
        cfg = {"provider": "openai_compatible", "model": "a",
               "fallback_provider": {"provider": "anthropic", "model": "z"}}
        out = build_fallback_configs(cfg, self._norm)
        self.assertEqual(out[-1]["provider"], "anthropic")
        self.assertEqual(out[-1]["model"], "z")

    def test_duplicates_dropped(self):
        cfg = {"provider": "openai_compatible", "model": "a",
               "fallback_models": ["a", "b"]}
        out = build_fallback_configs(cfg, self._norm)
        self.assertEqual([c["model"] for c in out], ["b"])  # "a" == primary


if __name__ == "__main__":
    unittest.main()
