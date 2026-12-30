"""
Genre Plugin Framework — ABC for genre-specific writing plugins.
Each genre plugin provides world_rules, character_templates, plot_patterns,
writer_guidelines, and critic_dimensions.
"""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Any, TYPE_CHECKING
from dataclasses import dataclass, field

if TYPE_CHECKING:
    from .writing.style_engine import StyleProfile


@dataclass
class PluginContext:
    """Context passed to plugin lifecycle hooks."""
    chapter_id: int = 0
    work_id: str = ""
    genre: str = ""
    characters: List[Dict] = field(default_factory=list)
    plot_state: Dict[str, Any] = field(default_factory=dict)
    chapter_text: str = ""


class GenrePlugin(ABC):
    """Abstract base for genre-specific writing plugins."""

    genre_name: str = ""
    genre_tags: List[str] = []

    @abstractmethod
    def get_world_rules(self) -> List[str]:
        """Return genre-specific world constraint rules."""

    @abstractmethod
    def get_character_templates(self) -> List[Dict[str, Any]]:
        """Return genre-specific character archetypes."""

    @abstractmethod
    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        """Return genre-specific plot pattern templates."""

    @abstractmethod
    def get_writer_guidelines(self) -> str:
        """Return genre-specific writing instructions for WriterAgent."""

    def get_context_block(self) -> str:
        """Return the unified prompt block for this genre plugin.

        The legacy writer/world methods remain the source of truth by default,
        while specialized plugins may override this to provide a custom block.
        """
        guidelines = self.get_writer_guidelines()
        world_rules = self.get_world_rules()
        parts = []
        if guidelines:
            parts.append(guidelines)
        if world_rules:
            parts.append("【世界观约束】\n" + "\n".join(f"- {rule}" for rule in world_rules))
        return "\n".join(parts)

    @abstractmethod
    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        """Return extra critic scoring dimensions."""

    def get_style_profile(self) -> Optional["StyleProfile"]:
        """Return the default style profile for this genre, or None for auto-detect."""
        return None

    def on_pre_chapter(self, ctx: PluginContext) -> PluginContext:
        """Hook: before chapter writing. Return modified context."""
        return ctx

    def on_post_chapter(self, ctx: PluginContext) -> PluginContext:
        """Hook: after chapter writing. Return modified context."""
        return ctx

    def match_genre(self, genre: str) -> bool:
        """Check if this plugin matches a genre string."""
        g = genre.lower()
        return any(tag in g for tag in self.genre_tags)


class GenrePluginRegistry:
    """Registry for genre plugins with auto-detection and alias support."""

    def __init__(self):
        self._plugins: Dict[str, GenrePlugin] = {}
        self._aliases: Dict[str, str] = {}

    def register(self, plugin: GenrePlugin):
        self._plugins[plugin.genre_name] = plugin

    def register_alias(self, canonical_name: str, alias: str):
        self._aliases[alias.lower()] = canonical_name

    def resolve_alias(self, genre: str) -> Optional[str]:
        return self._aliases.get(genre.lower())

    def unregister(self, genre_name: str):
        self._plugins.pop(genre_name, None)

    def get(self, genre: str, recognizer_result: Optional[Any] = None) -> Optional[GenrePlugin]:
        """Find plugin for genre. If recognizer_result given, use exact match first."""
        if recognizer_result and hasattr(recognizer_result, 'genre_plugin_name'):
            pname = recognizer_result.genre_plugin_name
            if pname and pname in self._plugins:
                return self._plugins[pname]
        canonical = self.resolve_alias(genre)
        if canonical and canonical in self._plugins:
            return self._plugins[canonical]
        for name, plugin in self._plugins.items():
            if plugin.match_genre(genre):
                return plugin
        return None

    def list_all(self) -> List[str]:
        return list(self._plugins.keys())

    def get_by_name(self, genre_name: str) -> Optional[GenrePlugin]:
        """Exact-name lookup (no alias/tag matching)."""
        return self._plugins.get(genre_name)

    def get_world_rules_for(self, genre: str) -> List[str]:
        plugin = self.get(genre)
        return plugin.get_world_rules() if plugin else []

    def get_writer_guidelines_for(self, genre: str) -> str:
        plugin = self.get(genre)
        return plugin.get_writer_guidelines() if plugin else ""

    def get_context_block_for(self, genre: str) -> str:
        plugin = self.get(genre)
        return plugin.get_context_block() if plugin else ""

    def auto_register_builtins(self):
        """Auto-discover and register built-in genre plugins."""
        from .genre_plugins.mystery import MysteryPlugin
        from .genre_plugins.xianxia import XianxiaPlugin
        from .genre_plugins.romance import RomancePlugin
        from .genre_plugins.fantasy import FantasyPlugin
        from .genre_plugins.scifi import SciFiPlugin
        from .genre_plugins.historical import HistoricalPlugin

        self.register(MysteryPlugin())
        self.register(XianxiaPlugin())
        self.register(RomancePlugin())
        self.register(FantasyPlugin())
        self.register(SciFiPlugin())
        self.register(HistoricalPlugin())
