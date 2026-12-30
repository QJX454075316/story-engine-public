"""
LLM 调用模块 - 支持多 provider（OpenAI、Anthropic、Gemini）
"""

import json
import os
import sys
import time
import random
import http.client
import httpx
from contextlib import contextmanager
from typing import Any, Optional
from urllib.parse import urlparse, urljoin

try:
    from openai import OpenAI, AsyncOpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

# Provider 默认基础 URL
PROVIDER_DEFAULT_BASES = {
    "openai_compatible": "https://api.openai.com/v1",
    "local_openai_compatible": "http://127.0.0.1:11434/v1",
    "qwen_openai_compatible": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "deepseek_openai_compatible": "https://api.deepseek.com/v1",
    "doubao_openai_compatible": "https://ark.cn-beijing.volces.com/api/v3",
    "zhipu_openai_compatible": "https://open.bigmodel.cn/api/paas/v4",
    "moonshot_openai_compatible": "https://api.moonshot.cn/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
}



def _llm_extra_body() -> dict:
    """LLM_EXTRA_BODY 环境变量（JSON）→ OpenAI 兼容请求体透传字段。

    用途：DashScope 的 enable_thinking 等厂商扩展参数。deepseek-v4-flash
    实测思维链会烧光全部 max_tokens 导致 content 为空（output_len=0），
    需 {"enable_thinking": false} 关闭。非法 JSON 静默忽略。
    """
    raw = os.environ.get("LLM_EXTRA_BODY", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def mask_secret(v: str) -> str:
    """脱敏显示密钥"""
    s = str(v or "")
    if not s:
        return ""
    if len(s) <= 8:
        return "***"
    return f"{s[:4]}***{s[-3:]}"


import threading

_last_usage_lock = threading.Lock()
_last_usage: dict = {}
_usage_totals: dict = {
    "call_count": 0,
    "total_duration_ms": 0,
    "input_tokens": 0,
    "cached_input_tokens": 0,
    "output_tokens": 0,
    "total_tokens": 0,
    "total_retries": 0,
    "providers": {},
    "models": {},
}


def get_last_token_usage() -> dict:
    """Return token usage from the most recent complete() call."""
    with _last_usage_lock:
        return dict(_last_usage)


def get_token_usage_totals() -> dict:
    """Return process-local aggregate usage for successful LLM calls.

    v7.2 P6: includes a derived ``cache_hit_rate`` (cached_input_tokens /
    input_tokens) so prompt-cache effectiveness of stable prefixes is
    observable. 0.0 when no input tokens have been recorded.
    """
    with _last_usage_lock:
        totals = json.loads(json.dumps(_usage_totals))
    input_tokens = int(totals.get("input_tokens") or 0)
    cached = int(totals.get("cached_input_tokens") or 0)
    totals["cache_hit_rate"] = round(cached / input_tokens, 4) if input_tokens else 0.0
    return totals


def reset_token_usage_totals() -> None:
    """Reset process-local aggregate usage counters."""
    with _last_usage_lock:
        _usage_totals.clear()
        _usage_totals.update({
            "call_count": 0,
            "total_duration_ms": 0,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "total_retries": 0,
            "providers": {},
            "models": {},
        })


def _set_usage(usage: dict) -> None:
    global _last_usage
    with _last_usage_lock:
        _last_usage = usage


def _value(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _safe_int(value: Any) -> int:
    try:
        if value is None:
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0


def _anthropic_system_param(system: str, cache_hint: Optional[dict] = None) -> Any:
    """Build Anthropic system content, marking the stable prefix cacheable."""
    if not system:
        return None
    if isinstance(cache_hint, dict) and cache_hint.get("stable_prefix_key"):
        return [
            {
                "type": "text",
                "text": system,
                "cache_control": {"type": "ephemeral"},
            }
        ]
    return system


def _openai_usage_dict(usage: Any) -> dict:
    """Normalize OpenAI-compatible usage, including prompt-cache read tokens."""
    if not usage:
        return {}
    input_tokens = _safe_int(_value(usage, "prompt_tokens", _value(usage, "input_tokens", 0)))
    output_tokens = _safe_int(_value(usage, "completion_tokens", _value(usage, "output_tokens", 0)))
    total_tokens = _safe_int(_value(usage, "total_tokens", input_tokens + output_tokens))
    details = (
        _value(usage, "prompt_tokens_details")
        or _value(usage, "input_tokens_details")
        or {}
    )
    cached_tokens = _safe_int(
        _value(details, "cached_tokens", _value(details, "cached_input_tokens", 0))
    )
    result = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }
    if cached_tokens:
        result["cached_input_tokens"] = cached_tokens
    return result


def _anthropic_usage_dict(usage: Any) -> dict:
    """Normalize Anthropic usage, including cache creation/read counters."""
    if not usage:
        return {}
    input_tokens = _safe_int(_value(usage, "input_tokens", 0))
    output_tokens = _safe_int(_value(usage, "output_tokens", 0))
    cache_creation = _safe_int(_value(usage, "cache_creation_input_tokens", 0))
    cache_read = _safe_int(_value(usage, "cache_read_input_tokens", 0))
    result = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    if cache_creation:
        result["cache_creation_input_tokens"] = cache_creation
    if cache_read:
        result["cached_input_tokens"] = cache_read
    return result


def _gemini_usage_dict(usage: Any) -> dict:
    """Normalize Gemini REST usage metadata."""
    if not usage:
        return {}
    input_tokens = _safe_int(
        _value(usage, "promptTokenCount", _value(usage, "prompt_tokens", 0))
    )
    output_tokens = _safe_int(
        _value(usage, "candidatesTokenCount", _value(usage, "completion_tokens", 0))
    )
    total_tokens = _safe_int(
        _value(usage, "totalTokenCount", _value(usage, "total_tokens", input_tokens + output_tokens))
    )
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }


def _cache_hint_usage(cache_hint: Optional[dict]) -> dict:
    """Normalize Context OS stable-prefix hints into usage/log metadata."""
    if not isinstance(cache_hint, dict):
        return {}
    stable_prefix_key = str(cache_hint.get("stable_prefix_key") or "")
    if not stable_prefix_key:
        return {}
    return {
        "context_cacheable": bool(cache_hint.get("cacheable", True)),
        "context_stable_prefix_key": stable_prefix_key,
        "context_stable_prefix_key_short": stable_prefix_key[:12],
        "context_stable_tokens": int(cache_hint.get("stable_estimated_tokens") or 0),
        "context_dynamic_tokens": int(cache_hint.get("dynamic_estimated_tokens") or 0),
        "context_stable_layers": list(cache_hint.get("stable_layer_names") or []),
        "context_dynamic_layers": list(cache_hint.get("dynamic_layer_names") or []),
    }


def _record_call_usage(
    provider: str,
    model: str,
    duration_ms: int,
    retries: int,
    usage: dict,
) -> None:
    usage = usage or {}
    input_tokens = int(usage.get("input_tokens") or 0)
    cached_input_tokens = int(usage.get("cached_input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or (input_tokens + output_tokens))
    with _last_usage_lock:
        _usage_totals["call_count"] = int(_usage_totals.get("call_count", 0)) + 1
        _usage_totals["total_duration_ms"] = int(_usage_totals.get("total_duration_ms", 0)) + int(duration_ms or 0)
        _usage_totals["input_tokens"] = int(_usage_totals.get("input_tokens", 0)) + input_tokens
        _usage_totals["cached_input_tokens"] = int(_usage_totals.get("cached_input_tokens", 0)) + cached_input_tokens
        _usage_totals["output_tokens"] = int(_usage_totals.get("output_tokens", 0)) + output_tokens
        _usage_totals["total_tokens"] = int(_usage_totals.get("total_tokens", 0)) + total_tokens
        _usage_totals["total_retries"] = int(_usage_totals.get("total_retries", 0)) + int(retries or 0)
        for bucket_name, key in (("providers", provider or "unknown"), ("models", model or "unknown")):
            bucket = _usage_totals.setdefault(bucket_name, {})
            item = bucket.setdefault(key, {
                "call_count": 0,
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "total_duration_ms": 0,
            })
            item["call_count"] += 1
            item["input_tokens"] += input_tokens
            item["cached_input_tokens"] += cached_input_tokens
            item["output_tokens"] += output_tokens
            item["total_tokens"] += total_tokens
            item["total_duration_ms"] += int(duration_ms or 0)


# v7.4 P6: retry decision + tuning live in the policy layer. Aliased here so
# existing `core.llm` importers keep working.
from ..llm.policies.retry import (
    DEFAULT_RETRY_POLICY,
    RETRYABLE_STATUS_CODES as _RETRYABLE_STATUS_CODES,
    NON_RETRYABLE_STATUS_CODES as _NON_RETRYABLE_STATUS_CODES,
    DEFAULT_MAX_RETRIES as _MAX_RETRIES,
    DEFAULT_BASE_DELAY as _BASE_DELAY,
)


# ==================== Provider circuit breaker (v7.2 P5 / v7.4 P6) ============
# Policy now lives in llm/policies/. Aliased here so `core.llm` importers keep
# working. Opt-in via LLM_CIRCUIT_BREAKER=1; default OFF.
from ..llm.policies.circuit_breaker import (
    CircuitOpenError,
    CircuitBreaker as _CircuitBreaker,
    build_circuit_breaker as _build_circuit_breaker,
)

_circuit_breaker = _build_circuit_breaker()


def get_circuit_breaker_state() -> dict:
    """Return a snapshot of per-provider circuit state (v7.2 P5)."""
    return _circuit_breaker.snapshot()


def reset_circuit_breaker() -> None:
    """Reset all circuit state; re-reads env config (test/ops helper, v7.2 P5)."""
    global _circuit_breaker
    _circuit_breaker = _build_circuit_breaker()


def _is_retryable(exc: Exception) -> bool:
    """Determine if an exception is transient and worth retrying (v7.4 P6 policy)."""
    return DEFAULT_RETRY_POLICY.is_retryable(exc)


def _extract_retry_after(exc: Exception) -> Optional[float]:
    """Extract Retry-After header value from exception if present (v7.4 P6 policy)."""
    return DEFAULT_RETRY_POLICY.extract_retry_after(exc)


def complete(
    system: str,
    user: str,
    provider: str = "openai_compatible",
    api_key: str = "",
    base_url: str = "",
    model: str = "",
    chat_path: str = "",
    anthropic_version: str = "2023-06-01",
    temperature: float = 0.75,
    max_tokens: int = 800,
    proxy: str = "",
    timeout: int = 60,
    cache_hint: Optional[dict] = None,
) -> str:
    """
    调用 LLM 完成文本生成

    Args:
        system: 系统提示
        user: 用户提示
        provider: 提供者 ID
        api_key: API 密钥
        base_url: 基础 URL
        model: 模型名称
        chat_path: 自定义聊天路径
        anthropic_version: Anthropic API 版本
        temperature: 温度参数
        max_tokens: 最大 token 数
        proxy: 代理地址（如 http://127.0.0.1:7890）
        timeout: 单次请求超时时间（秒）

    Returns:
        生成的文本
    """
    from .logger import get_logger
    _log = get_logger("core.llm")

    provider = provider or "openai_compatible"
    api_key = api_key or ""
    model = model or "gpt-4o-mini"
    _set_usage({})

    context_cache_usage = _cache_hint_usage(cache_hint)
    start_extra = {"provider": provider, "model": model}
    if context_cache_usage:
        start_extra.update({
            "context_cacheable": context_cache_usage["context_cacheable"],
            "context_stable_prefix": context_cache_usage["context_stable_prefix_key_short"],
            "context_stable_tokens": context_cache_usage["context_stable_tokens"],
            "context_dynamic_tokens": context_cache_usage["context_dynamic_tokens"],
        })
    _log.info("LLM call start", extra=start_extra)

    if not _circuit_breaker.allow(provider):
        raise CircuitOpenError(f"circuit open for provider '{provider}'")

    t0 = time.monotonic()
    last_exc: Optional[Exception] = None
    retries_used = 0

    for attempt in range(_MAX_RETRIES + 1):
        try:
            result = _complete_once(
                system=system, user=user, provider=provider, api_key=api_key,
                base_url=base_url, model=model, chat_path=chat_path,
                anthropic_version=anthropic_version, temperature=temperature,
                max_tokens=max_tokens, proxy=proxy, timeout=timeout,
                cache_hint=cache_hint,
            )
            duration_ms = int((time.monotonic() - t0) * 1000)
            usage = get_last_token_usage()
            if context_cache_usage:
                usage = {**usage, **context_cache_usage}
                _set_usage(usage)
            _record_call_usage(provider, model, duration_ms, retries_used, usage)
            _circuit_breaker.record_success(provider)
            _log.info("LLM call ok", extra={
                "provider": provider, "model": model,
                "duration_ms": duration_ms, "retries": retries_used,
                "output_len": len(result),
                **({f"tokens_{k}": v for k, v in usage.items()} if usage else {}),
            })
            return result
        except Exception as e:
            last_exc = e
            retries_used = attempt + 1
            if attempt < _MAX_RETRIES and _is_retryable(e):
                retry_after = _extract_retry_after(e)
                delay = retry_after if retry_after else _BASE_DELAY * (2 ** attempt) + random.uniform(0, 0.5)
                _log.warning("LLM retry", extra={
                    "attempt": retries_used, "max": _MAX_RETRIES,
                    "delay_s": round(delay, 1), "error": str(e),
                })
                time.sleep(delay)
            else:
                duration_ms = int((time.monotonic() - t0) * 1000)
                _circuit_breaker.record_failure(provider)
                _log.error("LLM call failed", extra={
                    "provider": provider, "model": model,
                    "duration_ms": duration_ms, "retries": retries_used - 1,
                    "error": str(e),
                })
                raise
    raise last_exc  # type: ignore[misc]


def _complete_once(
    system: str,
    user: str,
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    chat_path: str,
    anthropic_version: str,
    temperature: float,
    max_tokens: int,
    proxy: str,
    timeout: int,
    cache_hint: Optional[dict] = None,
) -> str:
    if provider == "anthropic":
        return _complete_anthropic(
            system=system, user=user, api_key=api_key,
            base_url=base_url or "https://api.anthropic.com",
            model=model, anthropic_version=anthropic_version,
            temperature=temperature, max_tokens=max_tokens, proxy=proxy,
            cache_hint=cache_hint,
        )
    if provider == "gemini":
        return _complete_gemini(
            system=system, user=user, api_key=api_key,
            base_url=base_url or "https://generativelanguage.googleapis.com",
            model=model, temperature=temperature, proxy=proxy,
        )
    return _complete_openai_compatible(
        system=system, user=user, provider=provider, api_key=api_key,
        base_url=base_url, model=model, chat_path=chat_path,
        temperature=temperature, max_tokens=max_tokens, timeout=timeout,
    )


@contextmanager
def _proxy_env(proxy: str):
    """临时把 proxy 写进 HTTP_PROXY/HTTPS_PROXY，退出时按原值精确还原。

    Anthropic / Gemini 的官方 SDK 只认这两个环境变量，没有 per-client 代理入口。
    以前这里是直接赋值不还原：一次带代理的调用会把整个进程钉死在那个代理上——
    之后所有 provider、chromadb、任意 requests 调用全部跟着走，切换作品配置后
    尤其难查。
    """
    if not proxy:
        yield
        return
    keys = ("HTTP_PROXY", "HTTPS_PROXY")
    saved = {key: os.environ.get(key) for key in keys}
    for key in keys:
        os.environ[key] = proxy
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _complete_anthropic(
    system: str,
    user: str,
    api_key: str,
    base_url: str,
    model: str,
    anthropic_version: str,
    temperature: float,
    max_tokens: int,
    proxy: str = "",
    cache_hint: Optional[dict] = None,
) -> str:
    """Anthropic Messages API 调用 - 使用官方 SDK"""
    import anthropic

    try:
        with _proxy_env(proxy):
            client = anthropic.Anthropic(api_key=api_key)

            system_param = _anthropic_system_param(system, cache_hint)
            message = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                system=system_param if system_param else anthropic.NOT_GIVEN,
                messages=[
                    {"role": "user", "content": user}
                ],
                thinking={"type": "disabled"},
            )

        if hasattr(message, "usage") and message.usage:
            _set_usage(_anthropic_usage_dict(message.usage))
        text_blocks = [b for b in message.content if hasattr(b, "text")]
        if text_blocks:
            return "\n".join(b.text for b in text_blocks).strip()
        thinking_blocks = [b for b in message.content if hasattr(b, "thinking")]
        if thinking_blocks:
            return "\n".join(b.thinking for b in thinking_blocks).strip()
        return ""
    except Exception as e:
        raise Exception(f"Anthropic SDK error: {str(e)}")


def _complete_gemini(
    system: str,
    user: str,
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    proxy: str = "",
) -> str:
    """Gemini generateContent API 调用 - 使用官方 SDK"""
    import google.generativeai as genai

    # 合并 system 和 user
    combined_text = f"{system}\n\n{user}" if system else user

    # 标准化模型名称
    model_name = model
    if not model_name.startswith("models/"):
        model_name = f"models/{model_name}"

    try:
        # SDK 只认环境变量代理，用完即还原
        with _proxy_env(proxy):
            genai.configure(api_key=api_key)

            # 获取模型
            gemini_model = genai.GenerativeModel(model_name)

            # 生成内容
            response = gemini_model.generate_content(
                combined_text,
                generation_config=genai.types.GenerationConfig(
                    temperature=temperature,
                ),
            )

        return response.text.strip() if response.text else ""
    except Exception as e:
        error_msg = str(e)
        # 如果遇到 Interactions API 错误，尝试使用 REST API
        if "Interactions API" in error_msg or "400" in error_msg:
            try:
                return _complete_gemini_rest(
                    system=system,
                    user=user,
                    api_key=api_key,
                    base_url=base_url,
                    model=model,
                    temperature=temperature,
                    proxy=proxy,
                )
            except Exception as rest_error:
                raise Exception(f"Gemini SDK error: {error_msg}")
        raise Exception(f"Gemini SDK error: {error_msg}")


def _complete_gemini_rest(
    system: str,
    user: str,
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    proxy: str = "",
) -> str:
    """Gemini REST API 调用（备用方案）"""
    import requests

    # requests 直接吃 proxies=，不需要动进程级环境变量
    proxies = {"http": proxy, "https": proxy} if proxy else None

    # 构建 URL
    model_name = model.replace("models/", "")
    url = f"{base_url.rstrip('/')}/v1beta/models/{model_name}:generateContent?key={api_key}"

    # 合并 system 和 user
    combined_text = f"{system}\n\n{user}" if system else user

    body = {
        "contents": [
            {"parts": [{"text": combined_text}]}
        ],
        "generationConfig": {
            "temperature": temperature,
        },
    }

    headers = {"Content-Type": "application/json"}

    try:
        response = requests.post(
            url,
            json=body,
            headers=headers,
            proxies=proxies,
            timeout=60,
        )
        response.raise_for_status()
        result = response.json()
        usage = result.get("usage") or result.get("usageMetadata") or {}
        if usage:
            input_tokens = (
                usage.get("prompt_tokens")
                or usage.get("input_tokens")
                or usage.get("promptTokenCount")
                or 0
            )
            output_tokens = (
                usage.get("completion_tokens")
                or usage.get("output_tokens")
                or usage.get("candidatesTokenCount")
                or 0
            )
            total_tokens = (
                usage.get("total_tokens")
                or usage.get("totalTokenCount")
                or (input_tokens + output_tokens)
            )
            _set_usage({
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": total_tokens,
            })

        # 提取文本
        candidates = result.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            if parts:
                return parts[0].get("text", "").strip()

        return ""
    except Exception as e:
        raise Exception(f"Gemini REST API error: {str(e)}")


def _complete_openai_compatible(
    system: str,
    user: str,
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    chat_path: str,
    temperature: float,
    max_tokens: int = 800,
    timeout: int = 60,
) -> str:
    """OpenAI 兼容 API 调用"""

    # 确定基础 URL
    default_base = PROVIDER_DEFAULT_BASES.get(provider, "https://api.openai.com/v1")
    base = base_url or default_base

    # 如果有自定义 chat_path 且不是标准的 chat/completions，使用 HTTP 回退
    if chat_path and chat_path != "chat/completions":
        return _complete_openai_http(
            system=system,
            user=user,
            api_key=api_key,
            base_url=base,
            model=model,
            chat_path=chat_path,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    # 使用 OpenAI SDK
    if not OPENAI_AVAILABLE:
        # SDK 不可用时回退到 HTTP
        return _complete_openai_http(
            system=system,
            user=user,
            api_key=api_key,
            base_url=base,
            model=model,
            chat_path="chat/completions",
            temperature=temperature,
            max_tokens=max_tokens,
        )

    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})

    try:
        client = OpenAI(api_key=api_key or "local-no-key", base_url=base, timeout=timeout)
        # max_tokens 必须透传：推理模型无上限生成会超过读超时，表现为
        # "Connection error." 重试循环（每次 ~4 分钟）
        completion = client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            extra_body=_llm_extra_body() or None,
        )
        if completion.usage:
            _set_usage(_openai_usage_dict(completion.usage))
        return completion.choices[0].message.content.strip() if completion.choices else ""
    except Exception as e:
        # 本地服务 404 时回退到 /api/chat
        if provider == "local_openai_compatible" and "404" in str(e):
            return _complete_openai_http(
                system=system,
                user=user,
                api_key=api_key,
                base_url=base,
                model=model,
                chat_path="/api/chat",
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=timeout,
            )
        raise


def _complete_openai_http(
    system: str,
    user: str,
    api_key: str,
    base_url: str,
    model: str,
    chat_path: str,
    temperature: float,
    max_tokens: int = 800,
    timeout: int = 60,
) -> str:
    """OpenAI 兼容 HTTP 调用（用于非标准路径）"""
    import requests

    # 构建 URL
    if chat_path.startswith("/"):
        url = f"{base_url.rstrip('/')}{chat_path}"
    else:
        url = urljoin(base_url, chat_path)

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ] if system else [{"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    # 默认校验 TLS 证书；自签名本地网关可设 AI_NOVEL_TLS_INSECURE=1 显式跳过
    verify = os.environ.get("AI_NOVEL_TLS_INSECURE") != "1"

    try:
        response = requests.post(
            url,
            json=body,
            headers=headers,
            timeout=timeout,
            verify=verify,
        )
        response.raise_for_status()
        result = response.json()
        usage = result.get("usage") or {}
        if usage:
            _set_usage(_openai_usage_dict(usage))

        # 尝试不同格式的响应
        text = (
            result.get("choices", [{}])[0].get("message", {}).get("content", "") or
            result.get("choices", [{}])[0].get("delta", {}).get("content", "") or
            result.get("message", {}).get("content", "") or
            ""
        )
        return text.strip()
    except requests.exceptions.HTTPError as e:
        try:
            error_data = e.response.json()
            raise Exception(error_data.get("error", {}).get("message", str(e)))
        except:
            raise Exception(f"OpenAI compatible API error: {e.response.status_code} - {e.response.text}")
    except Exception as e:
        raise Exception(f"OpenAI compatible request failed: {str(e)}")


# ==================== Async LLM Interface ====================

async def async_complete(
    system: str,
    user: str,
    provider: str = "openai_compatible",
    api_key: str = "",
    base_url: str = "",
    model: str = "",
    chat_path: str = "",
    anthropic_version: str = "2023-06-01",
    temperature: float = 0.75,
    max_tokens: int = 800,
    proxy: str = "",
    timeout: int = 60,
    cache_hint: Optional[dict] = None,
) -> str:
    """Async version of complete(). Enables parallel LLM calls within async code.

    Same parameters and retry logic as complete(). Uses AsyncOpenAI and
    httpx instead of synchronous SDKs.
    """
    from .logger import get_logger
    _log = get_logger("core.llm")

    provider = provider or "openai_compatible"
    api_key = api_key or ""
    model = model or "gpt-4o-mini"
    _set_usage({})
    context_cache_usage = _cache_hint_usage(cache_hint)

    if not _circuit_breaker.allow(provider):
        raise CircuitOpenError(f"circuit open for provider '{provider}'")

    t0 = time.monotonic()
    last_exc: Optional[Exception] = None
    retries_used = 0

    for attempt in range(_MAX_RETRIES + 1):
        try:
            result = await _async_complete_once(
                system=system, user=user, provider=provider, api_key=api_key,
                base_url=base_url, model=model, chat_path=chat_path,
                anthropic_version=anthropic_version, temperature=temperature,
                max_tokens=max_tokens, proxy=proxy, timeout=timeout,
                cache_hint=cache_hint,
            )
            duration_ms = int((time.monotonic() - t0) * 1000)
            usage = get_last_token_usage()
            if context_cache_usage:
                usage = {**usage, **context_cache_usage}
                _set_usage(usage)
            _record_call_usage(provider, model, duration_ms, retries_used, usage)
            _circuit_breaker.record_success(provider)
            _log.info("async LLM call ok", extra={
                "provider": provider, "model": model,
                "duration_ms": duration_ms, "retries": retries_used,
                "output_len": len(result),
                **({f"tokens_{k}": v for k, v in usage.items()} if usage else {}),
            })
            return result
        except Exception as e:
            last_exc = e
            retries_used = attempt + 1
            if attempt < _MAX_RETRIES and _is_retryable(e):
                import asyncio
                retry_after = _extract_retry_after(e)
                delay = retry_after if retry_after else _BASE_DELAY * (2 ** attempt) + random.uniform(0, 0.5)
                _log.warning("async LLM retry", extra={
                    "attempt": retries_used, "max": _MAX_RETRIES,
                    "delay_s": round(delay, 1), "error": str(e),
                })
                await asyncio.sleep(delay)
            else:
                duration_ms = int((time.monotonic() - t0) * 1000)
                _circuit_breaker.record_failure(provider)
                _log.error("async LLM call failed", extra={
                    "provider": provider, "model": model,
                    "duration_ms": duration_ms, "error": str(e),
                })
                raise
    raise last_exc  # type: ignore[misc]


def _httpx_async_client(proxy: str, timeout: int) -> httpx.AsyncClient:
    kwargs: dict = {
        "timeout": timeout,
        "verify": os.environ.get("AI_NOVEL_TLS_INSECURE") != "1",
    }
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.AsyncClient(**kwargs)


def _anthropic_messages_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    return f"{base}/messages" if base.endswith("/v1") else f"{base}/v1/messages"


def _anthropic_headers(api_key: str, anthropic_version: str) -> dict:
    return {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": anthropic_version,
    }


def _anthropic_request_body(
    system: str,
    user: str,
    model: str,
    temperature: float,
    max_tokens: int,
    cache_hint: Optional[dict],
    stream: bool,
) -> dict:
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": [{"role": "user", "content": user}],
        "thinking": {"type": "disabled"},
        "stream": stream,
    }
    system_param = _anthropic_system_param(system, cache_hint)
    if system_param:
        body["system"] = system_param
    return body


def _gemini_generate_url(base_url: str, model: str, stream: bool) -> str:
    base = base_url.rstrip("/")
    if not base.endswith("/v1beta"):
        base = f"{base}/v1beta"
    model_name = model.removeprefix("models/")
    action = "streamGenerateContent?alt=sse" if stream else "generateContent"
    return f"{base}/models/{model_name}:{action}"


def _gemini_headers(api_key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }


def _gemini_request_body(
    system: str,
    user: str,
    temperature: float,
    max_tokens: int,
) -> dict:
    combined_text = f"{system}\n\n{user}" if system else user
    return {
        "contents": [{"parts": [{"text": combined_text}]}],
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }


def _gemini_response_text(result: dict) -> str:
    candidates = result.get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict)
    )


def _sse_json(line: str) -> Optional[dict]:
    if not line.startswith("data:"):
        return None
    payload = line[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


async def _async_complete_once(
    system: str, user: str, provider: str, api_key: str,
    base_url: str, model: str, chat_path: str,
    anthropic_version: str, temperature: float,
    max_tokens: int, proxy: str, timeout: int,
    cache_hint: Optional[dict] = None,
) -> str:
    if provider == "anthropic":
        return await _async_complete_anthropic(
            system=system, user=user, api_key=api_key,
            base_url=base_url or "https://api.anthropic.com",
            model=model, anthropic_version=anthropic_version,
            temperature=temperature, max_tokens=max_tokens,
            proxy=proxy, timeout=timeout, cache_hint=cache_hint,
        )
    if provider == "gemini":
        return await _async_complete_gemini(
            system=system, user=user, api_key=api_key,
            base_url=base_url or "https://generativelanguage.googleapis.com",
            model=model, temperature=temperature, max_tokens=max_tokens,
            proxy=proxy, timeout=timeout,
        )
    # OpenAI-compatible providers.
    return await _async_complete_openai(
        system=system, user=user, api_key=api_key,
        base_url=base_url or PROVIDER_DEFAULT_BASES.get(provider, "https://api.openai.com/v1"),
        model=model, temperature=temperature, max_tokens=max_tokens, timeout=timeout,
    )


async def _async_complete_anthropic(
    system: str, user: str, api_key: str, base_url: str,
    model: str, anthropic_version: str,
    temperature: float, max_tokens: int,
    proxy: str = "", timeout: int = 60,
    cache_hint: Optional[dict] = None,
) -> str:
    body = _anthropic_request_body(
        system=system, user=user, model=model, temperature=temperature,
        max_tokens=max_tokens, cache_hint=cache_hint, stream=False,
    )
    async with _httpx_async_client(proxy=proxy, timeout=timeout) as client:
        response = await client.post(
            _anthropic_messages_url(base_url),
            headers=_anthropic_headers(api_key, anthropic_version),
            json=body,
        )
        response.raise_for_status()
        result = response.json()

    usage = _anthropic_usage_dict(result.get("usage") or {})
    if usage:
        _set_usage(usage)
    text_parts = [
        str(block.get("text") or "")
        for block in result.get("content", [])
        if isinstance(block, dict) and block.get("type") == "text"
    ]
    return "\n".join(part for part in text_parts if part).strip()


async def _async_complete_gemini(
    system: str, user: str, api_key: str, base_url: str,
    model: str, temperature: float, max_tokens: int,
    proxy: str = "", timeout: int = 60,
) -> str:
    body = _gemini_request_body(
        system=system, user=user, temperature=temperature,
        max_tokens=max_tokens,
    )
    async with _httpx_async_client(proxy=proxy, timeout=timeout) as client:
        response = await client.post(
            _gemini_generate_url(base_url, model, stream=False),
            headers=_gemini_headers(api_key),
            json=body,
        )
        response.raise_for_status()
        result = response.json()

    usage = _gemini_usage_dict(result.get("usageMetadata") or result.get("usage") or {})
    if usage:
        _set_usage(usage)
    return _gemini_response_text(result).strip()


async def _async_complete_openai(
    system: str, user: str, api_key: str, base_url: str,
    model: str, temperature: float, timeout: int,
    max_tokens: int = 800,
) -> str:
    if not OPENAI_AVAILABLE:
        import asyncio
        return await asyncio.get_event_loop().run_in_executor(
            None, lambda: _complete_openai_compatible(
                system=system, user=user, provider="openai_compatible",
                api_key=api_key, base_url=base_url, model=model,
                chat_path="", temperature=temperature, timeout=timeout,
            )
        )
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    client = AsyncOpenAI(api_key=api_key or "local-no-key", base_url=base_url, timeout=timeout)
    # max_tokens 必须透传（同 _complete_openai_compatible 的说明）
    completion = await client.chat.completions.create(
        model=model, messages=messages, temperature=temperature,
        max_tokens=max_tokens, stream=False,
        extra_body=_llm_extra_body() or None,
    )
    if completion.usage:
        _set_usage(_openai_usage_dict(completion.usage))
    return completion.choices[0].message.content.strip() if completion.choices else ""


# Public alias for the plan's naming (v7.2 P1). `acomplete` is the native-async
# entry point; sync `complete()` remains the compat shim for CLI/tests/sync callers.
acomplete = async_complete


async def _astream_anthropic(
    system: str, user: str, api_key: str, base_url: str,
    model: str, anthropic_version: str,
    temperature: float, max_tokens: int,
    proxy: str, timeout: int,
    cache_hint: Optional[dict],
):
    body = _anthropic_request_body(
        system=system, user=user, model=model, temperature=temperature,
        max_tokens=max_tokens, cache_hint=cache_hint, stream=True,
    )
    usage_seen: dict = {}
    async with _httpx_async_client(proxy=proxy, timeout=timeout) as client:
        async with client.stream(
            "POST",
            _anthropic_messages_url(base_url),
            headers=_anthropic_headers(api_key, anthropic_version),
            json=body,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                event = _sse_json(line)
                if not event:
                    continue
                event_type = event.get("type")
                if event_type == "message_start":
                    usage_seen = _anthropic_usage_dict(
                        event.get("message", {}).get("usage") or {}
                    )
                elif event_type == "message_delta":
                    output_tokens = _safe_int(
                        (event.get("usage") or {}).get("output_tokens")
                    )
                    usage_seen["output_tokens"] = output_tokens
                    usage_seen["total_tokens"] = (
                        _safe_int(usage_seen.get("input_tokens")) + output_tokens
                    )
                elif event_type == "content_block_delta":
                    delta = event.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield str(delta["text"])
    if usage_seen:
        _set_usage(usage_seen)


async def _astream_gemini(
    system: str, user: str, api_key: str, base_url: str,
    model: str, temperature: float, max_tokens: int,
    proxy: str, timeout: int,
):
    body = _gemini_request_body(
        system=system, user=user, temperature=temperature,
        max_tokens=max_tokens,
    )
    usage_seen: dict = {}
    async with _httpx_async_client(proxy=proxy, timeout=timeout) as client:
        async with client.stream(
            "POST",
            _gemini_generate_url(base_url, model, stream=True),
            headers=_gemini_headers(api_key),
            json=body,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                event = _sse_json(line)
                if not event:
                    continue
                usage = _gemini_usage_dict(
                    event.get("usageMetadata") or event.get("usage") or {}
                )
                if usage:
                    usage_seen = usage
                text = _gemini_response_text(event)
                if text:
                    yield text
    if usage_seen:
        _set_usage(usage_seen)


async def astream(
    system: str,
    user: str,
    provider: str = "openai_compatible",
    api_key: str = "",
    base_url: str = "",
    model: str = "",
    anthropic_version: str = "2023-06-01",
    temperature: float = 0.75,
    max_tokens: int = 800,
    proxy: str = "",
    timeout: int = 60,
    cache_hint: Optional[dict] = None,
):
    """Async generator yielding incremental text chunks for all providers."""
    from .logger import get_logger
    _log = get_logger("core.llm")

    provider = provider or "openai_compatible"
    api_key = api_key or ""
    model = model or "gpt-4o-mini"
    _set_usage({})

    t0 = time.monotonic()
    if provider == "anthropic":
        async for piece in _astream_anthropic(
            system=system, user=user, api_key=api_key,
            base_url=base_url or PROVIDER_DEFAULT_BASES["anthropic"],
            model=model, anthropic_version=anthropic_version,
            temperature=temperature, max_tokens=max_tokens,
            proxy=proxy, timeout=timeout, cache_hint=cache_hint,
        ):
            yield piece
        usage_seen = get_last_token_usage()
        context_usage = _cache_hint_usage(cache_hint)
        if context_usage:
            usage_seen = {**usage_seen, **context_usage}
            _set_usage(usage_seen)
        if usage_seen:
            _record_call_usage(
                provider, model, int((time.monotonic() - t0) * 1000), 0, usage_seen,
            )
        _log.info("astream done", extra={
            "provider": provider, "model": model,
            **({f"tokens_{k}": v for k, v in usage_seen.items()} if usage_seen else {}),
        })
        return

    if provider == "gemini":
        async for piece in _astream_gemini(
            system=system, user=user, api_key=api_key,
            base_url=base_url or PROVIDER_DEFAULT_BASES["gemini"],
            model=model, temperature=temperature, max_tokens=max_tokens,
            proxy=proxy, timeout=timeout,
        ):
            yield piece
        usage_seen = get_last_token_usage()
        if usage_seen:
            _record_call_usage(
                provider, model, int((time.monotonic() - t0) * 1000), 0, usage_seen,
            )
        _log.info("astream done", extra={
            "provider": provider, "model": model,
            **({f"tokens_{k}": v for k, v in usage_seen.items()} if usage_seen else {}),
        })
        return

    # SDK-unavailable OpenAI-compatible providers retain the whole-result fallback.
    if not OPENAI_AVAILABLE:
        text = await acomplete(
            system=system, user=user, provider=provider, api_key=api_key,
            base_url=base_url, model=model,
            anthropic_version=anthropic_version, temperature=temperature,
            max_tokens=max_tokens, proxy=proxy, timeout=timeout, cache_hint=cache_hint,
        )
        if text:
            yield text
        return

    base = base_url or PROVIDER_DEFAULT_BASES.get(provider, "https://api.openai.com/v1")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})

    client = AsyncOpenAI(api_key=api_key or "local-no-key", base_url=base, timeout=timeout)
    stream = await client.chat.completions.create(
        model=model, messages=messages, temperature=temperature,
        max_tokens=max_tokens, stream=True,
        stream_options={"include_usage": True},
        extra_body=_llm_extra_body() or None,
    )
    usage_seen: dict = {}
    async for chunk in stream:
        chunk_usage = getattr(chunk, "usage", None)
        if chunk_usage:
            usage_seen = _openai_usage_dict(chunk_usage)
        choices = getattr(chunk, "choices", None)
        if not choices:
            continue
        piece = getattr(choices[0].delta, "content", None)
        if piece:
            yield piece
    if usage_seen:
        _set_usage(usage_seen)
        _record_call_usage(provider, model, int((time.monotonic() - t0) * 1000), 0, usage_seen)
    _log.info("astream done", extra={"provider": provider, "model": model,
                                     **({f"tokens_{k}": v for k, v in usage_seen.items()} if usage_seen else {})})
