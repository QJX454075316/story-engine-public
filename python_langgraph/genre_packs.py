"""
Genre Packs — 档3 of 题材插件化.
JSON genre packs under ~/.ai-novel-agent/plugins/genres/ wrapped as
GenrePlugin adapters. Python plugins remain the advanced form (hooks).
See docs/superpowers/specs/2026-07-23-genre-pack-json-design.md.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core.logger import get_logger as _get_logger
from .genre_plugin import GenrePlugin, GenrePluginRegistry

_logger = _get_logger("genre_packs")

_PACK_KNOWN_KEYS = {
    "schema_version", "genre_name", "genre_tags", "extends",
    "writer_guidelines", "guidelines_mode", "world_rules",
    "critic_dimensions", "style_profile",
    "character_templates", "plot_patterns",
}


@dataclass
class GenrePack:
    genre_name: str
    genre_tags: List[str] = field(default_factory=list)
    extends: str = ""
    writer_guidelines: str = ""
    guidelines_mode: str = "append"  # append | replace
    world_rules: List[str] = field(default_factory=list)
    critic_dimensions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    style_profile: str = ""
    character_templates: List[Dict[str, Any]] = field(default_factory=list)
    plot_patterns: List[Dict[str, Any]] = field(default_factory=list)
    schema_version: str = "1.0"
    source_path: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any], source_path: str = "") -> "GenrePack":
        if not isinstance(data, dict):
            raise ValueError("genre pack must be a JSON object")
        name = data.get("genre_name")
        if not name or not isinstance(name, str):
            raise ValueError("genre pack requires a string 'genre_name'")
        unknown = set(data) - _PACK_KNOWN_KEYS
        if unknown:
            _logger.warning(f"Genre pack '{name}': unknown keys ignored: {sorted(unknown)}")

        def _str_list(key: str) -> List[str]:
            value = data.get(key) or []
            if not isinstance(value, list):
                _logger.warning(f"Genre pack '{name}': {key} must be a list, ignored")
                return []
            return [str(v) for v in value if str(v).strip()]

        def _dict_list(key: str) -> List[Dict[str, Any]]:
            value = data.get(key) or []
            if not isinstance(value, list):
                _logger.warning(f"Genre pack '{name}': {key} must be a list, ignored")
                return []
            return [v for v in value if isinstance(v, dict)]

        mode = str(data.get("guidelines_mode") or "append")
        if mode not in ("append", "replace"):
            _logger.warning(f"Genre pack '{name}': invalid guidelines_mode '{mode}', using append")
            mode = "append"

        dims: Dict[str, Dict[str, Any]] = {}
        raw_dims = data.get("critic_dimensions") or {}
        if not isinstance(raw_dims, dict):
            _logger.warning(f"Genre pack '{name}': critic_dimensions must be an object, ignored")
            raw_dims = {}
        for dim_name, dim in raw_dims.items():
            if not isinstance(dim, dict):
                _logger.warning(f"Genre pack '{name}': dimension '{dim_name}' must be an object, skipped")
                continue
            try:
                weight = float(dim.get("weight", 0.1))
            except (TypeError, ValueError):
                _logger.warning(f"Genre pack '{name}': dimension '{dim_name}' has invalid weight, skipped")
                continue
            dims[str(dim_name)] = {**dim, "weight": max(0.0, min(1.0, weight))}

        return cls(
            genre_name=name,
            genre_tags=_str_list("genre_tags"),
            extends=str(data.get("extends") or ""),
            writer_guidelines=str(data.get("writer_guidelines") or ""),
            guidelines_mode=mode,
            world_rules=_str_list("world_rules"),
            critic_dimensions=dims,
            style_profile=str(data.get("style_profile") or ""),
            character_templates=_dict_list("character_templates"),
            plot_patterns=_dict_list("plot_patterns"),
            schema_version=str(data.get("schema_version") or "1.0"),
            source_path=source_path,
        )


class JsonGenrePlugin(GenrePlugin):
    """GenrePlugin adapter backed by a GenrePack, optionally extending a base plugin.

    Data-surface only: lifecycle hooks stay on GenrePlugin defaults —
    JSON packs cannot define hooks.
    """

    def __init__(self, pack: GenrePack, base: Optional[GenrePlugin] = None):
        self.pack = pack
        self.base = base
        self.genre_name = pack.genre_name
        self.genre_tags = list(pack.genre_tags)

    def get_world_rules(self) -> List[str]:
        base_rules = self.base.get_world_rules() if self.base else []
        return list(base_rules) + list(self.pack.world_rules)

    def get_character_templates(self) -> List[Dict[str, Any]]:
        base_tpls = self.base.get_character_templates() if self.base else []
        return list(base_tpls) + list(self.pack.character_templates)

    def get_plot_patterns(self) -> List[Dict[str, Any]]:
        base_pats = self.base.get_plot_patterns() if self.base else []
        return list(base_pats) + list(self.pack.plot_patterns)

    def get_writer_guidelines(self) -> str:
        own = self.pack.writer_guidelines
        if self.base is None:
            return own
        if self.pack.guidelines_mode == "replace" and own:
            return own
        base_text = self.base.get_writer_guidelines()
        if own and base_text:
            return base_text + "\n\n" + own
        return own or base_text

    def get_critic_dimensions(self) -> Dict[str, Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        if self.base is not None:
            merged.update(self.base.get_critic_dimensions())
        merged.update(self.pack.critic_dimensions)
        return merged

    def get_style_profile(self):
        if self.pack.style_profile:
            try:
                from .writing.style_packs import get_style_pack_registry
                selection = get_style_pack_registry().resolve(self.pack.style_profile)
            except Exception as e:
                _logger.warning(f"Genre pack '{self.genre_name}': style resolve failed: {e}")
                selection = None
            if selection is not None:
                return selection.profile
            _logger.warning(
                f"Genre pack '{self.genre_name}': unknown style_profile "
                f"'{self.pack.style_profile}', falling back"
            )
        return self.base.get_style_profile() if self.base else None


DEFAULT_GENRE_PACKS: Dict[str, Dict[str, Any]] = {
    "wuxia": {
        "schema_version": "1.0",
        "genre_name": "武侠",
        "genre_tags": ["武侠", "江湖", "武林"],
        "writer_guidelines": (
            "【武侠写作指南】\n"
            "- 古代江湖背景，武学体系为核心：内功、轻功、招式有名有源，兵器拳脚为主\n"
            "- 对话要有古风侠气，避免现代口语和网络词汇\n"
            "- 情节围绕侠义恩仇、门派斗争、江湖奇遇展开\n"
            "- 打斗写招式交锋与胜负代价，不写数值\n"
            "- 严禁现代科技、警匪、侦探事务所等设定"
        ),
        "world_rules": [
            "武功习自师承或秘籍，不能凭空顿悟绝世神功",
            "内力有限，重伤后需调息恢复，不能无代价连续大战",
            "门派有规矩与辈分，坏规矩要付出江湖代价",
        ],
        "critic_dimensions": {
            "侠义精神": {"weight": 0.15, "description": "主角行事是否符合侠义逻辑，恩仇有因果"},
            "武学体系": {"weight": 0.12, "description": "招式、内功、兵器设定是否前后一致"},
            "江湖气氛": {"weight": 0.08, "description": "对话与场景是否有古风江湖质感"},
        },
        "style_profile": "web_novel_fast",
        "character_templates": [
            {"archetype": "少年侠客", "traits": ["重情义", "武学天赋", "初出江湖"]},
            {"archetype": "隐世高人", "traits": ["深藏不露", "背负旧怨"]},
        ],
        "plot_patterns": [
            {"name": "夺宝之争", "description": "秘籍/神兵现世引发各方争夺"},
            {"name": "血仇昭雪", "description": "灭门旧案层层揭开，仇人身份反转"},
        ],
    },
}

_pack_cache: Dict[str, Dict[str, GenrePack]] = {}


def _default_directory() -> Path:
    from .core.storage import get_user_data_dir
    return get_user_data_dir() / "plugins" / "genres"


def ensure_default_genre_packs(directory: Optional[Path] = None) -> None:
    """Create the packs dir + example pack on first run; never overwrite."""
    target = Path(directory) if directory is not None else _default_directory()
    try:
        target.mkdir(parents=True, exist_ok=True)
        for fname, data in DEFAULT_GENRE_PACKS.items():
            path = target / f"{fname}.json"
            if path.exists():
                continue
            path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    except Exception as e:
        _logger.error(f"ensure_default_genre_packs failed (non-fatal): {e}")


def _scan_packs(directory: Path) -> Dict[str, GenrePack]:
    key = str(Path(directory).resolve())
    if key in _pack_cache:
        return _pack_cache[key]
    packs: Dict[str, GenrePack] = {}
    try:
        if directory.is_dir():
            for path in sorted(directory.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    pack = GenrePack.from_dict(data, source_path=str(path))
                except Exception as e:
                    _logger.warning(f"Genre pack skipped ({path.name}): {e}")
                    continue
                if pack.genre_name in packs:
                    _logger.warning(
                        f"Duplicate genre pack '{pack.genre_name}' ({path.name} wins)"
                    )
                packs[pack.genre_name] = pack
    except Exception as e:
        _logger.error(f"Genre pack directory scan failed (non-fatal): {e}")
    _pack_cache[key] = packs
    return packs


def load_genre_packs(registry: GenrePluginRegistry, directory: Optional[Path] = None) -> None:
    """Register JSON genre packs into an existing registry (after builtins)."""
    if directory is None:
        directory = _default_directory()
        ensure_default_genre_packs(directory)
    for pack in _scan_packs(Path(directory)).values():
        try:
            # Builtins keep English genre_name (e.g. "scifi") and match Chinese
            # via genre_tags — resolve extends/override through both paths.
            base = None
            if pack.extends:
                base = registry.get_by_name(pack.extends) or registry.get(pack.extends)
                if base is None:
                    _logger.warning(
                        f"Genre pack '{pack.genre_name}': unknown extends "
                        f"'{pack.extends}', treating as self-contained"
                    )
            existing = registry.get_by_name(pack.genre_name) or registry.get(pack.genre_name)
            if existing is not None and existing.genre_name != pack.genre_name:
                _logger.warning(
                    f"Genre pack '{pack.genre_name}' shadows plugin "
                    f"'{existing.genre_name}' for its declared tags"
                )
            elif existing is not None:
                _logger.warning(
                    f"Genre pack '{pack.genre_name}' overrides builtin plugin "
                    f"'{existing.genre_name}'"
                )
            registry.register(JsonGenrePlugin(pack, base=base))
            registry.register_alias(pack.genre_name, pack.genre_name)
            for tag in pack.genre_tags:
                registry.register_alias(pack.genre_name, tag)
            _logger.info(f"Genre pack loaded: {pack.genre_name} ({pack.source_path})")
        except Exception as e:
            _logger.error(f"Genre pack '{pack.genre_name}' register failed (non-fatal): {e}")


def reset_genre_pack_cache() -> None:
    _pack_cache.clear()
