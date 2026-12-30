"""模型配置键名归一化——全项目唯一实现。

前端存的是 camelCase，Python 下游读的是 snake_case。这份映射曾经在 5 个地方各写
一份（agent_stdio / server / ws_server / cli.app / orchestrator_llm），而且各写各的：
HTTP、WebSocket、CLI 三条通道只认前 4 个键，于是同一份配置走 stdio 能生效、走
HTTP 就丢掉字数带、文风包和 embedding 模型。这里取所有实现的并集，其余模块一律
委托过来。

只补 snake_case 别名，从不删原键——上游可能仍按 camelCase 读。
"""

from __future__ import annotations

from typing import Any, Dict

CAMEL_TO_SNAKE: Dict[str, str] = {
    "apiKey": "api_key",
    "baseUrl": "base_url",
    "chatPath": "chat_path",
    "modelsPath": "models_path",
    "anthropicVersion": "anthropic_version",
    "chapterWordMin": "chapter_word_min",
    "chapterWordMax": "chapter_word_max",
    "summaryWordMin": "summary_word_min",
    "summaryWordMax": "summary_word_max",
    "embeddingModel": "embedding_model",
    "styleProfile": "style_profile",
    "fallbackProvider": "fallback_provider",
    "fallbackModels": "fallback_models",
}


def normalize_model_config(cfg: Any) -> Dict[str, Any]:
    """返回补齐 snake_case 别名的浅拷贝（传入空值时返回空 dict）。"""
    normalized = dict(cfg or {})
    for camel, snake in CAMEL_TO_SNAKE.items():
        if camel in normalized and snake not in normalized:
            normalized[snake] = normalized[camel]
    return normalized
