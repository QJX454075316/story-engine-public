"""
PluginRouter — 多题材插件组合与合并

根据 GenreRecognizer 结果选择多个 GenrePlugin，合并输出 MergedGenreProfile。
支持: 都市修仙 + 校园恋爱 → UrbanPlugin + XianxiaPlugin + CampusPlugin + RomancePlugin
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any


@dataclass
class MergedGenreProfile:
    """合并后的体裁配置"""
    primary_genre: str = ""
    secondary_genres: List[str] = field(default_factory=list)
    plugins_used: List[str] = field(default_factory=list)

    context_blocks: List[str] = field(default_factory=list)
    writer_guidelines: List[str] = field(default_factory=list)
    scene_guidelines: List[str] = field(default_factory=list)
    character_guidelines: List[str] = field(default_factory=list)
    arc_guidelines: List[str] = field(default_factory=list)

    world_rules: List[str] = field(default_factory=list)
    character_templates: List[Dict[str, Any]] = field(default_factory=list)
    plot_patterns: List[Dict[str, Any]] = field(default_factory=list)
    critic_dimensions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    style_config: Optional[Dict[str, Any]] = None
    merge_notes: str = ""

    def to_prompt_text(self) -> str:
        parts = []
        if self.context_blocks:
            parts.append("【体裁上下文】\n" + "\n\n".join(self.context_blocks))
        if self.writer_guidelines:
            parts.append("【写作指导】\n" + "\n".join(f"- {g}" for g in self.writer_guidelines))
        if self.scene_guidelines:
            parts.append("【场景指导】\n" + "\n".join(f"- {g}" for g in self.scene_guidelines))
        if self.character_guidelines:
            parts.append("【角色指导】\n" + "\n".join(f"- {g}" for g in self.character_guidelines))
        if self.arc_guidelines:
            parts.append("【弧线指导】\n" + "\n".join(f"- {g}" for g in self.arc_guidelines))
        if self.world_rules:
            parts.append("【世界规则】\n" + "\n".join(f"- {r}" for r in self.world_rules))
        return "\n\n".join(parts)


class PluginRouter:
    """插件路由器 — 多体裁组合"""

    def __init__(self, registry=None):
        self._registry = registry

    @property
    def registry(self):
        if self._registry is None:
            from .genre_plugin import GenrePluginRegistry
            self._registry = GenrePluginRegistry()
            self._registry.auto_register_builtins()
            try:
                from .genre_packs import load_genre_packs
                load_genre_packs(self._registry)
            except Exception as e:
                from .core.logger import get_logger
                get_logger("plugin_router").error(f"load_genre_packs failed (non-fatal): {e}")
        return self._registry

    def route(self, genres: List[str], recognizer_result: Optional[Any] = None) -> MergedGenreProfile:
        if not genres:
            return MergedGenreProfile()

        selected = []
        for genre in genres:
            plugin = self.registry.get(genre, recognizer_result=recognizer_result)
            if plugin and plugin not in selected:
                selected.append(plugin)

        if not selected:
            return MergedGenreProfile(primary_genre=genres[0] if genres else "")

        return self._merge_plugins(selected, genres)

    def route_single(self, genre: str, recognizer_result: Optional[Any] = None) -> MergedGenreProfile:
        return self.route([genre], recognizer_result)

    def route_from_recognizer(self, recognizer_result: Any) -> MergedGenreProfile:
        genres = []
        if hasattr(recognizer_result, 'primary_genre'):
            try:
                pg = recognizer_result.primary_genre
                genres.append(pg.value if hasattr(pg, 'value') else str(pg))
            except Exception:
                pass
        if hasattr(recognizer_result, 'secondary_genres'):
            for sg in recognizer_result.secondary_genres or []:
                try:
                    genres.append(sg.value if hasattr(sg, 'value') else str(sg))
                except Exception:
                    genres.append(str(sg))
        return self.route(genres, recognizer_result)

    def _merge_plugins(self, plugins: List[Any], genres: List[str]) -> MergedGenreProfile:
        profile = MergedGenreProfile(
            primary_genre=genres[0] if genres else "",
            secondary_genres=genres[1:] if len(genres) > 1 else [],
            plugins_used=[p.genre_name for p in plugins],
        )

        for plugin in plugins:
            try:
                block = plugin.get_context_block()
                if block:
                    profile.context_blocks.append(f"[{plugin.genre_name}]\n{block}")
            except Exception:
                pass
            try:
                p = plugin.get_plot_patterns()
                if p:
                    profile.plot_patterns.extend(p)
            except Exception:
                pass
            try:
                r = plugin.get_world_rules()
                if r:
                    profile.world_rules.extend(r)
            except Exception:
                pass
            try:
                t = plugin.get_character_templates()
                if t:
                    profile.character_templates.extend(t)
            except Exception:
                pass
            try:
                d = plugin.get_critic_dimensions()
                if d:
                    profile.critic_dimensions.update(d)
            except Exception:
                pass
            try:
                style = plugin.get_style_profile()
                if style and not profile.style_config:
                    profile.style_config = style.to_dict() if hasattr(style, 'to_dict') else style
            except Exception:
                pass

        if len(plugins) > 1:
            profile.merge_notes = (
                f"合并了 {len(plugins)} 个体裁插件: {', '.join(profile.plugins_used)}。"
                f"主体裁 '{profile.primary_genre}' 的风格优先。"
            )
            profile.scene_guidelines = self._derive_scene_guidelines(profile)
            profile.character_guidelines = self._derive_character_guidelines(profile)
            profile.arc_guidelines = self._derive_arc_guidelines(profile)

        return profile

    def _derive_scene_guidelines(self, profile: MergedGenreProfile) -> List[str]:
        g = []
        if profile.plot_patterns:
            g.append(f"可使用的情节模式: {len(profile.plot_patterns)} 种")
        if len(profile.plugins_used) > 1:
            g.append(f"注意融合多种体裁元素: {', '.join(profile.plugins_used)}")
        return g

    def _derive_character_guidelines(self, profile: MergedGenreProfile) -> List[str]:
        g = []
        if profile.character_templates:
            g.append(f"可用角色原型: {len(profile.character_templates)} 种")
        return g

    def _derive_arc_guidelines(self, profile: MergedGenreProfile) -> List[str]:
        return [f"按主体裁 '{profile.primary_genre}' 的弧线框架推进"]
