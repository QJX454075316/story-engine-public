"""Layered LLM stack (v7.4 P6): policies, streaming, providers, service.

    llm/policies/   RetryPolicy, CircuitBreaker, fallback policy
    llm/streaming/  StreamEvent, StreamNormalizer
    llm/providers/  ProviderClient registry
    llm/service.py  LlmService facade

core/llm.py holds provider transport (HTTP/SDK) and re-exports the policy
classes for backward compatibility.
"""
