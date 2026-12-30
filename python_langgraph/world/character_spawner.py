"""
CharacterSpawner — V2.3 centralized NPC creation. **已弃用（2026-08）。**

本模块自引入（commit 5c8413c）起从未有过生产调用点：spawn()/spawn_batch()
只被定义，chapter_pipeline/planning.py 里也只有一句从不调用的空实例化
（已移除）。核查 17 个真实作品共 199 个角色档案，npc_ 前缀 0 个、遗留
S/A/B/C/D/E tier 0 个，world_state.db 亦无命中——它从未写入过任何数据。

不接线而弃用的三条理由：
  1. tier 语义冲突：本模块写 tier="D"/"C"（V2.1 遗留 S/A/B/C/D/E），而
     character/tier.py 是分级唯一真相源，只认字面 "minor"，其余一律归为
     major——spawn 出的店小二会被判定成 major 角色，绕过 minor 每章 ≤3
     配额与升格评估。
  2. 存储割裂：_save_char 只写 SQLite，不写 characters.json。而 F4 出场
     角色硬卡读的是 raw["roles"]（characters.json 内容），且
     character/undeclared_guard.py 也对照 characters.json 检出未申报名
     ——接线会同时造成硬卡缺字段与假告警。
  3. 题材漂移：DEFAULT_TEMPLATES 与 _generate_name 全是古风/武侠硬编码
     （店小二、铁柱、长风），与 genre_packs + OPT-02 题材 P0 段的既有治理
     正面冲突；且 _generate_new 从不调 LLM（self.llm 存而不用）。

替代路径（均落 characters.json + SQLite，统一受 character/tier.py 分级）：
  - 规划期缺主要角色 → character/major_creator.py（planning 的
    _ensure_required_roles 入口）
  - 写作期路人      → writer 申报 new_minor_characters +
    character/minor_registrar.py（每章 ≤3，配未申报守卫与升格建议）
  - 存量孤儿清理    → world/character_orphan_gc.py（`/characters gc`），
    独立于本模块

保留而非物理删除：F8 的 cap/dedup/adopt 设计仍有参考价值，且本模块是
shadow_character.py 的唯一使用者，一并删除牵动面更大。若半年内（至
2027-02）无接线需求，可连同 shadow_character.py 一并移除。

原始流程（仅供参考，从未运行）：
  1. receive role requirement (e.g. "店小二", location="烟雨楼")
  2. query CharacterLifecycleManager for reusable dormant/retired characters
  3. if reuse found → revive and return
  4. else → generate new NPC from template → register → return
"""

import uuid
import json as _json
import warnings
from datetime import datetime
from typing import Dict, List, Optional, Any


def _uid(prefix: str = "npc") -> str:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    r = uuid.uuid4().hex[:6]
    return f"{prefix}_{ts}_{r}"


class CharacterSpawner:
    """Centralized NPC spawner. **已弃用**——见模块 docstring。

    实例化会发出 DeprecationWarning。新代码请改用
    character/major_creator.py（规划期）或 character/minor_registrar.py
    （写作期申报）。
    """

    DEFAULT_TEMPLATES: Dict[str, dict] = {
        "店小二": {"identity": "店小二", "personality": "机灵勤快", "tier": "D"},
        "掌柜": {"identity": "掌柜", "personality": "精明老练", "tier": "D"},
        "船夫": {"identity": "船夫", "personality": "沉默寡言", "tier": "D"},
        "守卫": {"identity": "守卫", "personality": "尽职尽责", "tier": "D"},
        "老樵夫": {"identity": "老樵夫", "personality": "朴实憨厚", "tier": "D"},
        "书生": {"identity": "书生", "personality": "文雅清高", "tier": "D"},
        "侠客": {"identity": "流浪侠客", "personality": "豪爽仗义", "tier": "C"},
        "药铺掌柜": {"identity": "药铺掌柜", "personality": "仁心仁术", "tier": "D"},
        "铁匠": {"identity": "铁匠", "personality": "粗犷直率", "tier": "D"},
        "客栈老板娘": {"identity": "客栈老板娘", "personality": "热情精明", "tier": "D"},
    }

    COMMON_SURNAMES = [
        "李", "王", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴",
        "徐", "孙", "马", "朱", "胡", "郭", "何", "高", "林", "罗",
    ]

    # F8: 同 tier 在世角色数上限（超限强制复用），可被环境变量覆盖
    DEFAULT_TIER_CAPS = {"D": 10}

    def __init__(self, db=None, llm_complete_fn=None, tier_caps=None):
        import os
        warnings.warn(
            "CharacterSpawner 已弃用（2026-08，从无生产调用点）：规划期缺角请用 "
            "character.major_creator，写作期路人请用 writer 申报 + "
            "character.minor_registrar。详见模块 docstring。",
            DeprecationWarning,
            stacklevel=2,
        )
        self.db = db
        self.llm = llm_complete_fn
        self._lifecycle = None
        self._shadow_system = None
        caps = dict(tier_caps) if tier_caps else dict(self.DEFAULT_TIER_CAPS)
        env_cap = os.environ.get("CHARACTER_TIER_CAP_D", "")
        if not tier_caps and str(env_cap).strip():
            try:
                caps["D"] = max(1, int(env_cap))
            except (TypeError, ValueError):
                pass
        self.tier_caps = caps

    @property
    def lifecycle(self):
        if self._lifecycle is None:
            from .character_lifecycle_manager import CharacterLifecycleManager
            self._lifecycle = CharacterLifecycleManager()
        return self._lifecycle

    @property
    def shadow_system(self):
        if self._shadow_system is None:
            from .shadow_character import ShadowCharacterSystem
            self._shadow_system = ShadowCharacterSystem()
        return self._shadow_system

    def spawn(self, work_id: str, role: str,
              location: str = "",
              current_chapter: int = 0,
              existing_characters: Optional[List[Dict[str, Any]]] = None,
              adopt: bool = False) -> Dict[str, Any]:
        """Spawn or reuse a character for the given role.

        Priority: reuse dormant/retired → identity+location dedup →
        tier-cap force reuse → create new NPC.

        F8: 新生成的角色默认**不落库**——只有被场景规划采用后
        （adopt=True 或调用 adopt_spawned）才持久化，避免孤儿膨胀。
        """
        chars = existing_characters if existing_characters is not None else self._list_chars(work_id)
        reused = self.lifecycle.find_reusable(chars, role, location)
        if reused:
            revived = self.lifecycle.revive_character(reused, current_chapter)
            self._save_char(work_id, revived)
            revived["_spawn_source"] = "reused"
            return revived

        # F8: identity+location 查重——同身份在世角色直接复用
        deduped = self._find_identity_match(chars, role, location)
        if deduped is not None:
            deduped["_spawn_source"] = "deduped"
            return deduped

        # F8: 同 tier 在世角色数超上限 → 强制复用同 tier 角色
        template = self._find_template(role)
        tier = template.get("tier", "D")
        cap = self.tier_caps.get(tier)
        if cap is not None:
            alive = [c for c in chars if self._is_alive(c) and c.get("tier") == tier]
            if len(alive) >= cap:
                fallback = alive[0]
                fallback["_spawn_source"] = "cap_reuse"
                return fallback

        new_char = self._generate_new(work_id, role, location, current_chapter)
        # F8: shadow 概率默认 0（SHADOW_CHARACTER_PROBABILITY 可开）
        if self.shadow_system.should_be_shadow():
            self._spawn_shadow(new_char, current_chapter)
        new_char["_spawn_source"] = "generated"
        if adopt:
            self._save_char(work_id, new_char)
            new_char["_persisted"] = True
        return new_char

    def adopt_spawned(self, work_id: str, char: Dict[str, Any]) -> None:
        """F8: 场景规划采用后落库（与 F4 硬卡合流的挂钩点）。"""
        self._save_char(work_id, char)
        char["_persisted"] = True

    @staticmethod
    def _is_alive(char: Dict[str, Any]) -> bool:
        status = str(char.get("status") or "active")
        return not status.startswith(("archived", "retired", "dead"))

    def _find_identity_match(self, chars: List[Dict[str, Any]], role: str,
                             location: str) -> Optional[Dict[str, Any]]:
        for char in chars or []:
            if not isinstance(char, dict) or not self._is_alive(char):
                continue
            identity = str(char.get("identity") or "")
            if not identity or role not in identity:
                continue
            if location and location not in identity and char.get("location") != location:
                continue
            return char
        return None

    def _spawn_shadow(self, npc: Dict[str, Any], current_chapter: int = 0):
        """V3.0: Create a shadow character with hidden identity.
        Shadow reveal window: reveal_start = current + random(10,40) chapters later.
        """
        import random
        reveal_start = current_chapter + random.randint(10, 40)
        reveal_end = reveal_start + random.randint(5, 20)
        shadow = self.shadow_system.create_shadow(npc, reveal_start, reveal_end)
        if shadow and current_chapter > 0:
            shadow.plant_foreshadowing(current_chapter)
        # Mark the NPC as a shadow
        if shadow:
            npc["is_shadow"] = True
            npc["shadow_of"] = ""
            npc["hidden_identity"] = shadow.hidden_identity

    def spawn_batch(self, work_id: str, required_roles: List[Dict[str, str]],
                    location: str = "",
                    current_chapter: int = 0) -> List[Dict[str, Any]]:
        """Spawn multiple roles at once."""
        chars = self._list_chars(work_id)
        results = []
        for req in required_roles:
            role = req.get("role", "")
            loc = req.get("location", location)
            result = self.spawn(work_id, role, loc, current_chapter,
                                existing_characters=chars)
            if result.get("_spawn_source") == "generated":
                chars.append(result)
            results.append(result)
        return results

    def _list_chars(self, work_id: str) -> List[Dict[str, Any]]:
        if self.db is None:
            return []
        try:
            profiles = self.db.get_character_profiles(work_id)
            return [p.get("profile_data", p) for p in profiles]
        except Exception:
            return []

    def _save_char(self, work_id: str, char: Dict[str, Any]) -> None:
        if self.db is None:
            return
        name = char.get("name", "unknown")
        clean = {k: v for k, v in char.items() if not k.startswith("_")}
        try:
            self.db.save_character_profile(work_id, name, clean)
            self.db.create_entity(work_id, "character", name, clean)
        except Exception:
            pass

    def _generate_new(self, work_id: str, role: str, location: str,
                      current_chapter: int) -> Dict[str, Any]:
        name = self._generate_name(role)
        template = self._find_template(role)

        identity = template.get("identity", role)
        if location and location not in identity:
            identity = f"{location}{identity}"

        return {
            "id": _uid("npc"),
            "name": name,
            "identity": identity,
            "personality": template.get("personality", ""),
            "goals": template.get("goals", ""),
            "speech_style": template.get("speech_style", ""),
            "background": template.get("background", ""),
            "flaws": template.get("flaws", ""),
            "tier": template.get("tier", "D"),
            "status": "active",
            "role_type": "npc",
            "appearance_count": 1,
            "first_appearance_chapter": current_chapter,
            "last_appearance_chapter": current_chapter,
            "importance_score": template.get("importance_score", 0.0),
            "reusable": True,
        }

    def _generate_name(self, role: str) -> str:
        import random
        surname = random.choice(self.COMMON_SURNAMES)

        given_names = {
            "店小二": ["福", "顺", "安", "吉", "财"],
            "掌柜": ["万金", "富贵", "德才", "永昌"],
            "船夫": ["水生", "大河", "老鱼", "江平"],
            "守卫": ["铁柱", "大勇", "虎子", "铁牛"],
            "老樵夫": ["老根", "木生", "山林"],
            "书生": ["文远", "子安", "明德", "清和"],
            "侠客": ["长风", "孤云", "剑鸣", "飞鸿"],
            "药铺掌柜": ["仁心", "济世", "杏林"],
            "铁匠": ["铁锤", "大锤", "铁山"],
            "客栈老板娘": ["三娘", "巧云", "秀娘"],
        }

        given = random.choice(given_names.get(role, ["阿" + random.choice("福顺安吉财寿康平")]))
        return surname + given

    def _find_template(self, role: str) -> dict:
        if role in self.DEFAULT_TEMPLATES:
            return dict(self.DEFAULT_TEMPLATES[role])

        role_lower = role.lower()
        for key, tmpl in self.DEFAULT_TEMPLATES.items():
            if key in role or role in key:
                return dict(tmpl)

        return {"identity": role, "personality": "", "tier": "D"}
