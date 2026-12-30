"""可插拔 embedding provider：默认本地 all-MiniLM，可切 OpenAI 兼容 /embeddings。

背景：memory.py 早先创建了 DefaultEmbeddingFunction 却从未传入集合，是死代码。
本模块把「文本→向量」独立出来，供 MemorySystem 真正接入 Chroma 集合。
"""

import hashlib
import time
from dataclasses import dataclass
from typing import List, Optional

from chromadb.utils import embedding_functions

from ..core.logger import get_logger as _get_logger

_logger = _get_logger("memory.embedding")

# 顶层 import，测试可 patch 本模块的 OpenAI 符号
from openai import OpenAI  # noqa: E402

DEFAULT_COLLECTION = "novel_memory"


@dataclass
class EmbeddingConfig:
    provider: str = ""
    api_key: str = ""
    base_url: str = ""
    embedding_model: str = ""
    proxy: str = ""
    timeout: int = 30

    @property
    def is_api(self) -> bool:
        return bool(self.embedding_model.strip())


def embedding_config_from_model_config(cfg: dict) -> EmbeddingConfig:
    """从（已 snake 归一的）model_config 抽取 embedding 相关字段。"""
    cfg = cfg or {}
    return EmbeddingConfig(
        provider=str(cfg.get("provider") or ""),
        api_key=str(cfg.get("api_key") or cfg.get("apiKey") or ""),
        base_url=str(cfg.get("base_url") or cfg.get("baseUrl") or ""),
        embedding_model=str(cfg.get("embedding_model") or cfg.get("embeddingModel") or ""),
        proxy=str(cfg.get("proxy") or ""),
    )


class ApiEmbeddingFunction:
    """Chroma EmbeddingFunction：走 OpenAI 兼容 /embeddings。

    失败时指数退避重试；仍失败则抛出，由调用方（已有 try/except）干净跳过本次
    记忆读写。不返回本地默认向量——本地默认维度（384）与 API 维度（如 1536）不同，
    塞进已按 API 维度锁定的 Chroma 集合会触发维度错误并静默丢数据（审查 Finding 2）。
    """

    _MAX_RETRIES = 2
    _BASE_DELAY = 0.5

    def __init__(self, config: EmbeddingConfig):
        self._config = config

    def name(self) -> str:
        """Chroma 兼容：返回embedding函数标识"""
        return "ApiEmbeddingFunction"

    def __call__(self, input: List[str]) -> List[List[float]]:
        last_exc: Optional[Exception] = None
        for attempt in range(self._MAX_RETRIES + 1):
            try:
                client = OpenAI(
                    api_key=self._config.api_key or "local-no-key",
                    base_url=self._config.base_url or None,
                    timeout=self._config.timeout,
                )
                resp = client.embeddings.create(model=self._config.embedding_model, input=list(input))
                return [list(item.embedding) for item in resp.data]
            except Exception as exc:
                last_exc = exc
                if attempt < self._MAX_RETRIES:
                    time.sleep(self._BASE_DELAY * (2 ** attempt))
        _logger.warning("API embedding 失败（重试 %d 次后放弃）: %s", self._MAX_RETRIES, last_exc)
        raise last_exc


def build_embedding_function(config: Optional[EmbeddingConfig]):
    if config is not None and config.is_api:
        return ApiEmbeddingFunction(config)
    return embedding_functions.DefaultEmbeddingFunction()


def embedding_signature(config: Optional[EmbeddingConfig]) -> Optional[str]:
    if config is None or not config.is_api:
        return None
    raw = f"{config.provider}:{config.base_url}:{config.embedding_model}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def collection_name_for(config: Optional[EmbeddingConfig]) -> str:
    sig = embedding_signature(config)
    return DEFAULT_COLLECTION if sig is None else f"{DEFAULT_COLLECTION}__{sig}"
