"""
动态获取可用模型列表
对应原 list-models.ts
"""

import json
import os
from typing import List, Optional
from urllib.parse import urljoin, urlparse, urlunparse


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


def http_get(url: str, headers: dict = None, timeout: int = 30) -> tuple:
    """
    HTTP GET 请求

    Returns:
        (status_code, body)
    """
    import requests

    if headers is None:
        headers = {}

    # 默认校验 TLS 证书；自签名本地网关可设 AI_NOVEL_TLS_INSECURE=1 显式跳过
    verify = os.environ.get("AI_NOVEL_TLS_INSECURE") != "1"

    try:
        response = requests.get(url, headers=headers, timeout=timeout, verify=verify)
        return response.status_code, response.text
    except requests.exceptions.RequestException as e:
        raise Exception(f"HTTP request failed: {str(e)}")


def list_openai_compatible_models(
    base_url: str,
    api_key: str = "",
    models_path: str = "models",
) -> List[str]:
    """
    获取 OpenAI 兼容 API 的模型列表
    """
    # 构建 URL
    base = base_url.rstrip("/") + "/"
    rel = models_path.lstrip("/")
    url = urljoin(base, rel)

    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    status, body = http_get(url, headers)

    if status < 200 or status >= 300:
        raise Exception(f"HTTP {status}: {body[:400]}")

    data = json.loads(body)
    rows = data.get("data", []) or data.get("models", [])

    ids = []
    for row in rows:
        model_id = row.get("id") or row.get("name") or row.get("model")
        if model_id and isinstance(model_id, str):
            ids.append(model_id)

    return sorted(set(ids))


def list_ollama_tags(openai_base_url: str) -> List[str]:
    """
    获取 Ollama 本地模型列表（通过 /api/tags）
    """
    # 提取 origin
    parsed = urlparse(openai_base_url)
    origin = urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))

    url = f"{origin}/api/tags"
    try:
        status, body = http_get(url, {"Accept": "application/json"})
        if status < 200 or status >= 300:
            return []

        data = json.loads(body)
        models = data.get("models", [])
        ids = [m.get("name") for m in models if m.get("name")]
        return sorted(set(ids))
    except Exception:
        return []


def list_anthropic_models(
    base_url: str,
    api_key: str,
    anthropic_version: str = "2023-06-01",
) -> List[str]:
    """
    获取 Anthropic 模型列表
    """
    if not api_key:
        raise Exception("需要 API Key")

    url = urljoin(base_url.rstrip("/") + "/", "v1/models")
    headers = {
        "Accept": "application/json",
        "x-api-key": api_key,
        "anthropic-version": anthropic_version,
    }

    status, body = http_get(url, headers)

    if status < 200 or status >= 300:
        raise Exception(f"HTTP {status}: {body[:400]}")

    data = json.loads(body)
    rows = data.get("data", [])
    ids = [r.get("id") for r in rows if r.get("id")]

    return sorted(set(ids))


def list_gemini_models(base_url: str, api_key: str) -> List[str]:
    """
    获取 Gemini 模型列表
    """
    if not api_key:
        raise Exception("需要 API Key")

    url = f"{base_url.rstrip('/')}/v1beta/models?key={api_key}"
    headers = {"Accept": "application/json"}

    status, body = http_get(url, headers)

    if status < 200 or status >= 300:
        raise Exception(f"HTTP {status}: {body[:400]}")

    data = json.loads(body)
    rows = data.get("models", [])

    ids = []
    for m in rows:
        name = m.get("name", "")
        short = name.replace("models/", "")
        if not short:
            continue

        methods = m.get("supportedGenerationMethods", [])
        if not methods or "generateContent" in methods:
            ids.append(short)

    return sorted(set(ids))


def list_models(
    provider: str,
    base_url: str = "",
    api_key: str = "",
    anthropic_version: str = "2023-06-01",
    models_path: str = "",
) -> List[str]:
    """
    获取指定 provider 的模型列表

    Args:
        provider: 提供者 ID
        base_url: 基础 URL（可选，使用默认值）
        api_key: API 密钥
        anthropic_version: Anthropic API 版本
        models_path: 自定义模型列表路径

    Returns:
        模型 ID 列表
    """
    provider = provider or "openai_compatible"
    base_url = base_url or PROVIDER_DEFAULT_BASES.get(provider, "https://api.openai.com/v1")

    openai_like = [
        "openai_compatible",
        "local_openai_compatible",
        "qwen_openai_compatible",
        "deepseek_openai_compatible",
        "doubao_openai_compatible",
        "zhipu_openai_compatible",
        "moonshot_openai_compatible",
    ]

    if provider in openai_like:
        ids = []
        try:
            ids = list_openai_compatible_models(base_url, api_key, models_path or "models")
        except Exception as e:
            if provider != "local_openai_compatible":
                raise

        if ids:
            return ids

        # 本地 Ollama 回退
        if provider == "local_openai_compatible":
            fallback = list_ollama_tags(base_url)
            if fallback:
                return fallback
            raise Exception("无法获取本地模型列表（请确认 Ollama 已启动且 Base URL 正确）")

        raise Exception("未返回任何模型")

    if provider == "anthropic":
        return list_anthropic_models(base_url, api_key, anthropic_version)

    if provider == "gemini":
        return list_gemini_models(base_url, api_key)

    raise Exception(f"不支持的 provider: {provider}")
