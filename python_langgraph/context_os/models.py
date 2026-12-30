"""Shared data models for Context OS."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


def estimate_tokens(text: Any) -> int:
    """Return a stable local token estimate for budget decisions."""
    raw = "" if text is None else str(text)
    if not raw:
        return 0
    return max(1, (len(raw) + 4) // 5)


@dataclass
class PromptSpec:
    stage: str
    system_prompt: str
    stable: bool = True
    version: str = "1.0"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "system_prompt": self.system_prompt,
            "stable": self.stable,
            "version": self.version,
        }


@dataclass
class ContextLayer:
    name: str
    content: str
    priority: int = 3
    stable: bool = False
    discardable: bool = True
    source: str = ""
    estimated_tokens: int = 0

    def __post_init__(self) -> None:
        self.content = "" if self.content is None else str(self.content)
        if not self.estimated_tokens:
            self.estimated_tokens = estimate_tokens(self.content)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "content": self.content,
            "priority": self.priority,
            "stable": self.stable,
            "discardable": self.discardable,
            "source": self.source,
            "estimated_tokens": self.estimated_tokens,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ContextLayer":
        return cls(
            name=str(data.get("name") or ""),
            content=str(data.get("content") or ""),
            priority=int(data.get("priority") or 3),
            stable=bool(data.get("stable")),
            discardable=bool(data.get("discardable", True)),
            source=str(data.get("source") or ""),
            estimated_tokens=int(data.get("estimated_tokens") or 0),
        )


@dataclass
class ContextPacket:
    stage: str
    layers: List[ContextLayer] = field(default_factory=list)
    token_budget: int = 8000
    excluded_layers: List[str] = field(default_factory=list)
    truncated_layers: List[str] = field(default_factory=list)

    @property
    def estimated_tokens(self) -> int:
        return sum(layer.estimated_tokens for layer in self.layers)

    def cache_hint(self) -> Dict[str, Any]:
        """Return a deterministic hint for provider-side stable prefix caching."""
        stable_layers = [layer for layer in self.layers if layer.stable]
        dynamic_layers = [layer for layer in self.layers if not layer.stable]
        stable_payload = {
            "stage": self.stage,
            "layers": [
                {
                    "name": layer.name,
                    "source": layer.source,
                    "content": layer.content,
                }
                for layer in stable_layers
            ],
        }
        stable_prefix_key = hashlib.sha256(
            json.dumps(stable_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return {
            "cacheable": bool(stable_layers),
            "stable_prefix_key": stable_prefix_key if stable_layers else "",
            "stable_layer_names": [layer.name for layer in stable_layers],
            "stable_estimated_tokens": sum(layer.estimated_tokens for layer in stable_layers),
            "dynamic_layer_names": [layer.name for layer in dynamic_layers],
            "dynamic_estimated_tokens": sum(layer.estimated_tokens for layer in dynamic_layers),
        }

    def trim_to_budget(self) -> "ContextPacket":
        layers = list(self.layers)
        excluded = list(self.excluded_layers)
        truncated = list(self.truncated_layers)

        def total() -> int:
            return sum(layer.estimated_tokens for layer in layers)

        for layer in sorted(
            [item for item in layers if item.discardable and not item.stable],
            key=lambda item: (item.priority, item.estimated_tokens),
            reverse=True,
        ):
            if total() <= self.token_budget:
                break
            layers.remove(layer)
            excluded.append(layer.name)

        if total() > self.token_budget:
            overflow = total() - self.token_budget
            for index, layer in enumerate(list(layers)):
                if layer.stable:
                    continue
                keep_tokens = max(layer.estimated_tokens - overflow, 8)
                keep_chars = max(keep_tokens * 5, 40)
                if len(layer.content) > keep_chars:
                    layers[index] = ContextLayer(
                        name=layer.name,
                        content=layer.content[:keep_chars].rstrip() + "\n[...truncated...]",
                        priority=layer.priority,
                        stable=layer.stable,
                        discardable=layer.discardable,
                        source=layer.source,
                    )
                    truncated.append(layer.name)
                if sum(item.estimated_tokens for item in layers) <= self.token_budget:
                    break

        return ContextPacket(
            stage=self.stage,
            layers=layers,
            token_budget=self.token_budget,
            excluded_layers=excluded,
            truncated_layers=truncated,
        )

    def to_prompt_parts(self) -> Tuple[str, str, Dict[str, Any]]:
        system_layers = [layer.content for layer in self.layers if layer.name in {"system_prompt", "tool_definitions"}]
        user_layers = [layer for layer in self.layers if layer.name not in {"system_prompt", "tool_definitions"}]
        system = "\n\n".join(item for item in system_layers if item).strip()
        user = "\n\n".join(
            f"【{layer.name}】\n{layer.content}"
            for layer in user_layers
            if layer.content
        ).strip()
        metadata = {
            "context_os_enabled": True,
            "stage": self.stage,
            "layer_count": len(self.layers),
            "total_estimated_tokens": self.estimated_tokens,
            "token_budget": self.token_budget,
            "cache_hint": self.cache_hint(),
            "excluded_layers": list(self.excluded_layers),
            "truncated_layers": list(self.truncated_layers),
            "layers": [
                {
                    "name": layer.name,
                    "estimated_tokens": layer.estimated_tokens,
                    "priority": layer.priority,
                    "stable": layer.stable,
                    "discardable": layer.discardable,
                    "source": layer.source,
                }
                for layer in self.layers
            ],
        }
        return system, user, metadata

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "layers": [layer.to_dict() for layer in self.layers],
            "token_budget": self.token_budget,
            "estimated_tokens": self.estimated_tokens,
            "cache_hint": self.cache_hint(),
            "excluded_layers": list(self.excluded_layers),
            "truncated_layers": list(self.truncated_layers),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ContextPacket":
        return cls(
            stage=str(data.get("stage") or "default"),
            layers=[ContextLayer.from_dict(item) for item in data.get("layers") or [] if isinstance(item, dict)],
            token_budget=int(data.get("token_budget") or 8000),
            excluded_layers=[str(item) for item in data.get("excluded_layers") or []],
            truncated_layers=[str(item) for item in data.get("truncated_layers") or []],
        )


@dataclass
class LongTermMemory:
    user_preferences: str = ""
    project_constraints: str = ""
    canon_summary: str = ""
    forbidden_actions: List[str] = field(default_factory=list)

    def to_layer(self) -> ContextLayer | None:
        parts = []
        if self.user_preferences:
            parts.append(f"用户偏好：{self.user_preferences}")
        if self.project_constraints:
            parts.append(f"项目约束：{self.project_constraints}")
        if self.forbidden_actions:
            parts.append("禁止动作：" + "、".join(self.forbidden_actions))
        if self.canon_summary:
            parts.append(f"Canon 摘要：{self.canon_summary}")
        if not parts:
            return None
        return ContextLayer(
            name="long_term_memory",
            content="\n".join(parts),
            priority=1,
            stable=True,
            discardable=False,
            source="workspace_memory",
        )


@dataclass
class HistorySummary:
    summary_text: str = ""
    estimated_tokens: int = 0
    source_files: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.estimated_tokens:
            self.estimated_tokens = estimate_tokens(self.summary_text)

    def to_layer(self) -> ContextLayer | None:
        if not self.summary_text:
            return None
        return ContextLayer(
            name="compacted_history",
            content=self.summary_text,
            priority=2,
            stable=False,
            discardable=True,
            source="goal_runs",
        )


@dataclass
class ContextualLLMResult:
    text: str
    metadata: Dict[str, Any]
    packet: ContextPacket
