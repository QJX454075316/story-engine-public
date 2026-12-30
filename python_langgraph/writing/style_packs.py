"""
Style Packs — 档2 of 文风插件化.
JSON style packs under ~/.ai-novel-agent/plugins/styles/ that extend the
builtin StyleProfile presets with knob overrides, word-band overrides and
extra prompt rules. See docs/superpowers/specs/2026-07-23-style-genre-plugin-design.md.
"""

import dataclasses
import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ..core.logger import get_logger as _get_logger
from .style_engine import StyleProfile

_logger = _get_logger("writing.style_packs")

BUILTIN_STYLE_PRESETS: Dict[str, Callable[[], StyleProfile]] = {
    "web_novel_fast": StyleProfile.web_novel_fast,
    "literary": StyleProfile.literary,
    "light_novel": StyleProfile.light_novel,
    "western_bestseller": StyleProfile.western_bestseller,
    "zijinchen": StyleProfile.zijinchen,
    "higashino": StyleProfile.higashino,
    "maoni": StyleProfile.maoni,
    "chendong": StyleProfile.chendong,
}

_PACK_KNOWN_KEYS = {
    "schema_version", "name", "label", "extends", "style_profile",
    "chapter_word_min", "chapter_word_max", "prompt_rules",
    "genre_guidelines_extra",
}


@dataclass
class StylePack:
    name: str
    label: str = ""
    extends: str = "web_novel_fast"
    style_profile: Dict[str, Any] = field(default_factory=dict)
    chapter_word_min: Optional[int] = None
    chapter_word_max: Optional[int] = None
    prompt_rules: List[str] = field(default_factory=list)
    genre_guidelines_extra: str = ""
    schema_version: str = "1.0"
    source_path: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any], source_path: str = "") -> "StylePack":
        if not isinstance(data, dict):
            raise ValueError("style pack must be a JSON object")
        name = data.get("name")
        if not name or not isinstance(name, str):
            raise ValueError("style pack requires a string 'name'")
        unknown = set(data) - _PACK_KNOWN_KEYS
        if unknown:
            _logger.warning(f"Style pack '{name}': unknown keys ignored: {sorted(unknown)}")

        def _opt_int(key: str) -> Optional[int]:
            value = data.get(key)
            if value in (None, ""):
                return None
            try:
                return int(value)
            except (TypeError, ValueError):
                _logger.warning(f"Style pack '{name}': invalid {key}={value!r}, ignored")
                return None

        rules = data.get("prompt_rules") or []
        if not isinstance(rules, list):
            _logger.warning(f"Style pack '{name}': prompt_rules must be a list, ignored")
            rules = []
        overrides = data.get("style_profile") or {}
        if not isinstance(overrides, dict):
            _logger.warning(f"Style pack '{name}': style_profile must be an object, ignored")
            overrides = {}
        return cls(
            name=name,
            label=str(data.get("label") or ""),
            extends=str(data.get("extends") or "web_novel_fast"),
            style_profile=overrides,
            chapter_word_min=_opt_int("chapter_word_min"),
            chapter_word_max=_opt_int("chapter_word_max"),
            prompt_rules=[str(r) for r in rules if str(r).strip()],
            genre_guidelines_extra=str(data.get("genre_guidelines_extra") or ""),
            schema_version=str(data.get("schema_version") or "1.0"),
            source_path=source_path,
        )


@dataclass
class StyleSelection:
    profile: StyleProfile
    pack: Optional[StylePack] = None
    source: str = ""


def build_pack_profile(pack: StylePack) -> StyleProfile:
    """Materialize a StyleProfile from extends-base + partial knob overrides."""
    factory = BUILTIN_STYLE_PRESETS.get(pack.extends)
    if factory is None:
        _logger.warning(
            f"Style pack '{pack.name}': unknown extends '{pack.extends}', using web_novel_fast"
        )
        factory = StyleProfile.web_novel_fast
    profile = factory()
    valid = {f.name for f in fields(StyleProfile)}
    overrides: Dict[str, Any] = {}
    for key, value in (pack.style_profile or {}).items():
        if key not in valid:
            _logger.warning(f"Style pack '{pack.name}': unknown style knob '{key}', skipped")
            continue
        overrides[key] = value
    overrides["name"] = pack.label or pack.name
    return dataclasses.replace(profile, **overrides)


DEFAULT_PACKS: Dict[str, Dict[str, Any]] = {
    "fanqie_scifi": {
        "schema_version": "1.0",
        "name": "fanqie_scifi",
        "label": "番茄-快节奏科幻",
        "extends": "web_novel_fast",
        "style_profile": {"pace": 0.9, "dialogue_ratio": 0.45, "sentence_length": "short"},
        "chapter_word_min": 1800,
        "chapter_word_max": 2500,
        "prompt_rules": [
            "每章新术语不超过2个，其余转成画面与压力",
            "每章至少一个爽点回路：困境→反制→即时反馈",
            "段落不超过60字，每章末尾必留强钩子",
        ],
    },
    "qidian_scifi": {
        "schema_version": "1.0",
        "name": "qidian_scifi",
        "label": "起点-设定流科幻",
        "extends": "western_bestseller",
        "style_profile": {"pace": 0.7, "world_building": "heavy", "psychology_ratio": 0.15},
        "chapter_word_min": 3000,
        "chapter_word_max": 5000,
        "prompt_rules": [
            "允许每章展开1-2处技术/世界观设定，设定必须通过场景与冲突呈现",
            "章节结构完整：铺垫→冲突升级→阶段性解决，末尾留中等强度悬念",
        ],
    },
}


class StylePackRegistry:
    """Scan/cache JSON style packs and resolve style names (builtin or pack)."""

    def __init__(self, directory: Optional[Path] = None):
        if directory is None:
            from ..core.storage import get_user_data_dir
            directory = get_user_data_dir() / "plugins" / "styles"
        self.directory = Path(directory)
        self._packs: Optional[Dict[str, StylePack]] = None

    def load(self, force: bool = False) -> Dict[str, StylePack]:
        if self._packs is not None and not force:
            return self._packs
        packs: Dict[str, StylePack] = {}
        try:
            if self.directory.is_dir():
                for path in sorted(self.directory.glob("*.json")):
                    try:
                        data = json.loads(path.read_text(encoding="utf-8"))
                        pack = StylePack.from_dict(data, source_path=str(path))
                    except Exception as e:
                        _logger.warning(f"Style pack skipped ({path.name}): {e}")
                        continue
                    if pack.name in BUILTIN_STYLE_PRESETS:
                        _logger.warning(
                            f"Style pack '{pack.name}' overrides builtin preset ({path.name})"
                        )
                    if pack.name in packs:
                        _logger.warning(
                            f"Duplicate style pack name '{pack.name}' ({path.name} wins)"
                        )
                    packs[pack.name] = pack
        except Exception as e:
            _logger.error(f"Style pack directory scan failed (non-fatal): {e}")
        self._packs = packs
        return packs

    def resolve(self, name: str) -> Optional[StyleSelection]:
        if not name or not isinstance(name, str):
            return None
        pack = self.load().get(name)
        if pack is not None:
            return StyleSelection(profile=build_pack_profile(pack), pack=pack)
        factory = BUILTIN_STYLE_PRESETS.get(name)
        if factory is not None:
            return StyleSelection(profile=factory(), pack=None)
        return None

    def ensure_default_packs(self) -> None:
        """Create the packs dir + example packs on first run; never overwrite."""
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            for name, data in DEFAULT_PACKS.items():
                path = self.directory / f"{name}.json"
                if path.exists():
                    continue
                path.write_text(
                    json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            self._packs = None  # force re-scan after seeding
        except Exception as e:
            _logger.error(f"ensure_default_packs failed (non-fatal): {e}")


_registry_singleton: Optional[StylePackRegistry] = None


def get_style_pack_registry() -> StylePackRegistry:
    global _registry_singleton
    if _registry_singleton is None:
        _registry_singleton = StylePackRegistry()
        _registry_singleton.ensure_default_packs()
    return _registry_singleton


def reset_style_pack_registry() -> None:
    global _registry_singleton
    _registry_singleton = None


def resolve_export_min_chars(
    default: int = 2400,
    cfg: Optional[Dict[str, Any]] = None,
    registry: Optional["StylePackRegistry"] = None,
) -> int:
    """Export quality gate default: active style pack's word floor beats 2400.

    Without this, a 1800-2500 字/章 pack (fanqie) always fails the 2400 gate.
    An explicit --min-chars from the user still wins at the call site.
    """
    try:
        if cfg is None:
            from ..core.storage import model_config_file_path, read_file_safe
            cfg = read_file_safe(model_config_file_path()) or {}
        name = cfg.get("style_profile") or ""
        if not name:
            return default
        reg = registry or get_style_pack_registry()
        selection = reg.resolve(str(name))
        if selection is not None and selection.pack is not None and selection.pack.chapter_word_min:
            return int(selection.pack.chapter_word_min)
    except Exception as e:
        _logger.error(f"resolve_export_min_chars failed (non-fatal): {e}")
    return default
