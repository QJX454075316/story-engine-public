"""OutlineInjectionMixin — extracted from smart_loop.py."""

from ..core.chapter_number import parse_chapter_number
from ..outline_model import OutlineDoc, flatten_outline_items, parse_chapter_order, _safe_int
from .smart_loop_types import LoopTask
from typing import Any
from typing import Dict
from typing import List
import json
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("task.smart_loop")


class OutlineInjectionMixin:
    def _expand_outline(self, needed_idx: int, context: Dict, outline_data, outline_raw: str) -> List[Dict[str, Any]]:
        """Auto-expand outline when existing items are exhausted.

        Generates outline items from len(existing) through needed_idx (inclusive),
        appends them, persists as v2 nested outline, and returns the flat item list.
        """
        items = flatten_outline_items(outline_data)
        existing_count = len(items)
        needed_count = needed_idx - existing_count + 1  # needed_idx is 0-based
        if needed_count <= 0:
            return items

        _logger.info(f"Auto-expanding outline: {existing_count} -> {needed_idx + 1} ({needed_count} new items)")

        # Gather context: last 3 outline items + recent chapters
        last_items = items[-3:] if len(items) >= 3 else items
        last_titles = [it.get("title", "") for it in last_items]
        last_summaries = [it.get("summary", "") for it in last_items]

        recent = context.get("recent_chapters", [])
        recent_summaries = ""
        if recent:
            recent_summaries = "\n".join(
                f"- {ch.get('title', '?')}: {str(ch.get('summary', ch.get('content', '')))[:200]}"
                for ch in recent[-3:]
            )

        novel_title = context.get("novel_title", "未命名")
        novel_genre = context.get("novel_genre", "其他")

        system = f"""你是小说大纲扩展专家。现有大纲已用尽，需要为后续章节生成新大纲。

作品：{novel_title}
类型：{novel_genre}

最近大纲条目：
{chr(10).join(f"- {t}: {s[:100]}" for t, s in zip(last_titles, last_summaries))}

最近已写章节概要：
{recent_summaries or "无"}

请基于以上内容，生成{needed_count}个新大纲条目（从第{existing_count + 1}章到第{needed_idx + 1}章），延续剧情发展。

返回JSON数组：
[{{"title":"第N章 标题","summary":"章节概要（50-150字）","key_events":["事件1","事件2"],"characters_involved":["角色A","角色B"],"volume":"第一卷"}}]

要求：
- 剧情自然延续，保持风格一致
- 每章有明确的起承转合
- key_events 2-4个关键事件
- characters_involved 列出本章出场的主要角色"""

        try:
            raw = self._llm_fn(system, "请生成大纲扩展条目")
            data = self._extract_json(raw)
            if isinstance(data, list) and data:
                existing_count = self._append_outline_items(items, data, existing_count)
                _logger.info(f"Outline expanded to {len(items)} items")
            else:
                _logger.warning(f"Outline expansion returned unexpected format: {type(data)}; using local fallback")
                self._append_outline_fallback_items(items, needed_idx, novel_title)
        except Exception as e:
            _logger.warning(f"Outline expansion LLM failed: {e}; using local fallback")
            self._append_outline_fallback_items(items, needed_idx, novel_title)
        if len(items) <= needed_idx:
            self._append_outline_fallback_items(items, needed_idx, novel_title)
        self._save_expanded_outline(context, items, self._outline_total(outline_data, len(items)), outline_data)
        return items

    async def _expand_outline_async(self, needed_idx: int, context: Dict, outline_data, outline_raw: str) -> List[Dict[str, Any]]:
        """Async outline auto-expansion for the write_chapter execution path."""
        items = flatten_outline_items(outline_data)
        existing_count = len(items)
        needed_count = needed_idx - existing_count + 1
        if needed_count <= 0:
            return items

        _logger.info(f"Auto-expanding outline: {existing_count} -> {needed_idx + 1} ({needed_count} new items)")

        last_items = items[-3:] if len(items) >= 3 else items
        last_titles = [it.get("title", "") for it in last_items]
        last_summaries = [it.get("summary", "") for it in last_items]

        recent = context.get("recent_chapters", [])
        recent_summaries = ""
        if recent:
            recent_summaries = "\n".join(
                f"- {ch.get('title', '?')}: {str(ch.get('summary', ch.get('content', '')))[:200]}"
                for ch in recent[-3:]
            )

        novel_title = context.get("novel_title", "未命名")
        novel_genre = context.get("novel_genre", "其他")

        system = f"""你是小说大纲扩展专家。现有大纲已用尽，需要为后续章节生成新大纲。

作品：{novel_title}
类型：{novel_genre}

最近大纲条目：
{chr(10).join(f"- {t}: {s[:100]}" for t, s in zip(last_titles, last_summaries))}

最近已写章节概要：
{recent_summaries or "无"}

请基于以上内容，生成{needed_count}个新大纲条目（从第{existing_count + 1}章到第{needed_idx + 1}章），延续剧情发展。

返回JSON数组：
[{{"title":"第N章 标题","summary":"章节概要（50-150字）","key_events":["事件1","事件2"],"characters_involved":["角色A","角色B"],"volume":"第一卷"}}]

要求：
- 剧情自然延续，保持风格一致
- 每章有明确的起承转合
- key_events 2-4个关键事件
- characters_involved 列出本章出场的主要角色"""

        try:
            raw = await self._call_llm_async(system, "请生成大纲扩展条目")
            data = self._extract_json(raw)
            if isinstance(data, list) and data:
                existing_count = self._append_outline_items(items, data, existing_count)
                _logger.info(f"Outline expanded to {len(items)} items")
            else:
                _logger.warning(f"Outline expansion returned unexpected format: {type(data)}; using local fallback")
                self._append_outline_fallback_items(items, needed_idx, novel_title)
        except Exception as e:
            _logger.warning(f"Outline expansion LLM failed: {e}; using local fallback")
            self._append_outline_fallback_items(items, needed_idx, novel_title)
        if len(items) <= needed_idx:
            self._append_outline_fallback_items(items, needed_idx, novel_title)
        self._save_expanded_outline(context, items, self._outline_total(outline_data, len(items)), outline_data)
        return items

    @staticmethod
    def _append_outline_items(items: List[Dict[str, Any]], new_items: List[Dict[str, Any]], existing_count: int) -> int:
        """Append LLM outline items while enforcing sequential chapter titles."""
        for new_item in new_items:
            if not isinstance(new_item, dict):
                continue
            chapter_num = existing_count + 1
            old_title = str(new_item.get("title", ""))
            parts = old_title.split(" ", 1)
            subtitle = parts[1] if len(parts) > 1 else ""
            new_item["title"] = f"第{chapter_num}章 {subtitle}" if subtitle else f"第{chapter_num}章"
            existing_count = chapter_num
            items.append(new_item)
        return existing_count

    @staticmethod
    def _append_outline_fallback_items(items: List[Dict[str, Any]], needed_idx: int, novel_title: str) -> None:
        """Append conservative local outline items when LLM expansion is unavailable."""
        last_volume = ""
        for item in reversed(items):
            if isinstance(item, dict) and item.get("volume"):
                last_volume = item.get("volume")
                break
        while len(items) <= needed_idx:
            chapter_num = len(items) + 1
            fallback = {
                "title": f"第{chapter_num}章",
                "summary": f"延续《{novel_title}》已有剧情，承接上一章线索，推进主要冲突，并为后续章节保留转折。",
                "key_events": ["承接上一章结果", "推进核心冲突", "留下后续钩子"],
                "characters_involved": [],
            }
            if last_volume:
                fallback["volume"] = last_volume
            items.append(fallback)
        _logger.warning(f"Outline locally expanded to {len(items)} items without LLM")

    @staticmethod
    def _outline_total(outline_data: Any, item_count: int) -> int:
        """已有 total_chapters 与实际条数取较大值。"""
        current_total = 0
        if isinstance(outline_data, dict):
            try:
                current_total = int(outline_data.get("total_chapters") or 0)
            except (TypeError, ValueError):
                current_total = 0
        return max(current_total, item_count)

    @staticmethod
    def _save_expanded_outline(
        context: Dict[str, Any],
        items: List[Dict[str, Any]],
        total_chapters: int,
        source: Any = None,
    ) -> None:
        """Persist expanded outline as v2 nested and update runtime context."""
        arc = str(source.get("arc_overview") or "") if isinstance(source, dict) else ""
        doc = OutlineDoc.from_raw({
            "items": items,
            "total_chapters": total_chapters,
            "arc_overview": arc,
        })
        work_path = context.get("work_path", "")
        if work_path:
            try:
                from pathlib import Path
                outline_path = Path(work_path) / "outline.json"
                doc.save(outline_path)
                _logger.info(f"Saved expanded outline to {outline_path}")
            except Exception as e:
                _logger.error(f"Failed to save expanded outline: {e}")
        context["outline"] = json.dumps(doc.to_dict(), ensure_ascii=False)

    def _inject_chapter_outline(self, task: LoopTask, context: Dict) -> None:
        """Look up the matching outline item for this write_chapter task and inject it into context.

        Uses chapter number parsed from task description (写第N章) as the binding index,
        NOT completed_count, so retries won't cause index drift.

        Returns True if outline was successfully injected, False if the chapter is out of range.
        """
        outline_raw = context.get("outline", "")
        if not outline_raw:
            _logger.info(f"_inject_chapter_outline: outline is empty/falsy, type={type(outline_raw)}, val={str(outline_raw)[:100]}")
            return

        try:
            if isinstance(outline_raw, str):
                outline_data = self._extract_json(outline_raw)
            else:
                outline_data = outline_raw
            # 认 v2 嵌套 / 旧扁平 items / 裸 list
            items = flatten_outline_items(outline_data)
        except (json.JSONDecodeError, TypeError) as e:
            _logger.error(f"_inject_chapter_outline: failed to parse outline: {e}, raw[:100]={str(outline_raw)[:100]}")
            return

        if not items:
            _logger.info(f"_inject_chapter_outline: outline has no items, keys={list(outline_data.keys()) if isinstance(outline_data, dict) else 'N/A'}")
            return

        chapter_no = parse_chapter_number(task.description)
        if chapter_no > 0:
            chapter_idx = chapter_no - 1  # 1-based → 0-based
        else:
            # Fallback to completed_count for backward compatibility
            completed_count = sum(
                1 for t in (self._state.completed_tasks if self._state else [])
                if t.intent == "write_chapter"
            )
            chapter_idx = completed_count
            chapter_no = chapter_idx + 1

        # Auto-expand outline if we've exhausted existing items
        if chapter_idx >= len(items) and self._llm_fn:
            items = self._expand_outline(chapter_idx, context, outline_data, outline_raw)

        self._apply_chapter_outline_binding(chapter_idx, chapter_no, items, context)

    async def _inject_chapter_outline_async(self, task: LoopTask, context: Dict) -> None:
        """Async variant used by the write_chapter execution path."""
        outline_raw = context.get("outline", "")
        if not outline_raw:
            _logger.info(f"_inject_chapter_outline: outline is empty/falsy, type={type(outline_raw)}, val={str(outline_raw)[:100]}")
            return

        try:
            if isinstance(outline_raw, str):
                outline_data = self._extract_json(outline_raw)
            else:
                outline_data = outline_raw
            items = flatten_outline_items(outline_data)
        except (json.JSONDecodeError, TypeError) as e:
            _logger.error(f"_inject_chapter_outline: failed to parse outline: {e}, raw[:100]={str(outline_raw)[:100]}")
            return

        if not items:
            _logger.info(f"_inject_chapter_outline: outline has no items, keys={list(outline_data.keys()) if isinstance(outline_data, dict) else 'N/A'}")
            return

        chapter_no = parse_chapter_number(task.description)
        if chapter_no > 0:
            chapter_idx = chapter_no - 1
        else:
            completed_count = sum(
                1 for t in (self._state.completed_tasks if self._state else [])
                if t.intent == "write_chapter"
            )
            chapter_idx = completed_count
            chapter_no = chapter_idx + 1

        if chapter_idx >= len(items) and (self._async_llm_fn or self._llm_fn):
            items = await self._expand_outline_async(chapter_idx, context, outline_data, outline_raw)

        self._apply_chapter_outline_binding(chapter_idx, chapter_no, items, context)

    @staticmethod
    def _locate_outline_item(items: List[Dict[str, Any]], chapter_no: int, chapter_idx: int) -> int:
        """Find the index of the outline item for ``chapter_no``.

        Binding by array position breaks whenever the outline has gaps, is
        unsorted, or mixes schema versions, so match on the declared chapter
        order instead. An explicit ``order`` field wins over an order inferred
        from the title; positional lookup is only the last resort.
        """
        if chapter_no > 0:
            for idx, item in enumerate(items):
                if _safe_int(item.get("order")) == chapter_no:
                    return idx
            for idx, item in enumerate(items):
                if parse_chapter_order(item) == chapter_no:
                    return idx
        if 0 <= chapter_idx < len(items):
            _logger.warning(
                f"Outline has no item for chapter {chapter_no}; falling back to positional "
                f"index {chapter_idx} (title={items[chapter_idx].get('title', 'N/A')})"
            )
            return chapter_idx
        return -1

    @staticmethod
    def _iter_timeline_events(tl_data: Any) -> List[Dict[str, Any]]:
        """Collect events from either timelines.json shape.

        Flat:   {"name": ..., "events": [...], "plot_timeline": [...]}
        Nested: {"<timeline_id>": {"events": [...]}, ...}
        """
        events: List[Dict[str, Any]] = []
        if not isinstance(tl_data, dict):
            return events
        for key in ("events", "plot_timeline"):
            value = tl_data.get(key)
            if isinstance(value, list):
                events.extend(ev for ev in value if isinstance(ev, dict))
        for value in tl_data.values():
            if isinstance(value, dict):
                nested = value.get("events")
                if isinstance(nested, list):
                    events.extend(ev for ev in nested if isinstance(ev, dict))
        return events

    @classmethod
    def _apply_chapter_outline_binding(
        cls,
        chapter_idx: int,
        chapter_no: int,
        items: List[Dict[str, Any]],
        context: Dict,
    ) -> None:
        item_idx = cls._locate_outline_item(items, chapter_no, chapter_idx)

        # Store binding metadata in context for persistence
        context["_outline_item_index"] = item_idx
        context["_timeline_event_ids"] = []
        context["chapter_id"] = chapter_no
        context["chapter_index"] = chapter_no

        if item_idx >= 0:
            item = items[item_idx]
            # 与 M7 标题剥离一致：存储/展示用不带「第X章」前缀的标题，
            # 序号由 order 字段承载（前缀混存会导致章节标题风格不一致）。
            from ..outline_model import _strip_chapter_prefix
            raw_title = item.get("title", "")
            context["chapter_title"] = _strip_chapter_prefix(raw_title) or raw_title
            context["chapter_outline"] = item.get("summary", "")
            key_events = item.get("key_events", [])
            if key_events:
                context["chapter_key_events"] = "\n".join(f"- {e}" for e in key_events)
            chars = item.get("characters_involved", [])
            if chars:
                context["chapter_characters"] = ", ".join(chars)
            _logger.info(f"Inject outline[{item_idx}] for chapter {chapter_no}: title={item.get('title','')}, "
                  f"outline_len={len(item.get('summary',''))}, events={len(key_events)}, chars={chars}")

            # Inject matching timeline events for this chapter
            timeline_raw = context.get("timeline", "")
            if timeline_raw:
                try:
                    if isinstance(timeline_raw, str):
                        tl_data = json.loads(timeline_raw)
                    else:
                        tl_data = timeline_raw
                    tl_events = [
                        ev for ev in cls._iter_timeline_events(tl_data)
                        if _safe_int(ev.get("source_outline_item", -1)) == item_idx
                        or (chapter_no > 0 and _safe_int(ev.get("chapter")) == chapter_no)
                    ]
                    if tl_events:
                        context["chapter_timeline_events"] = tl_events
                        context["_timeline_event_ids"] = [ev.get("id") for ev in tl_events if ev.get("id")]
                        _logger.info(f"Injected {len(tl_events)} timeline events for chapter {chapter_no}")
                    else:
                        _logger.info(f"No timeline events matched chapter {chapter_no} (outline item {item_idx})")
                except (json.JSONDecodeError, TypeError, AttributeError):
                    pass

            _logger.info(f"Injected outline for chapter {chapter_no}: {item.get('title', 'N/A')}")

    def _inject_scene_plan(self, task: LoopTask, context: Dict) -> None:
        """Phase 3.1: Scene-level planning — load character states, conflicts, arc positions.

        Injects scene_plan into context for WriterAgent to use as character-driven guidance.
        """
        if not self.orch:
            return

        try:
            # Access character-driven components via orchestrator
            orch = self.orch
            work_id = getattr(orch, 'work_id', '') or context.get("work_id", "")
            if not work_id:
                return

            db = self._scene_plan_db(orch)
            if not db:
                return

            from ..character.unified_character_state import StateManager
            from ..character.character_behavior import BehaviorManager

            state_mgr = StateManager(db)
            behavior_mgr = getattr(orch, '_behavior_manager', None) or BehaviorManager(db)

            char_list = self._scene_plan_char_list(context)
            if not char_list:
                return

            state_lines, arc_lines = self._scene_plan_character_lines(char_list, state_mgr, behavior_mgr, context)
            conflict_lines = self._scene_plan_conflict_lines(orch, work_id)

            # Build and inject scene plan
            parts = []
            if arc_lines:
                parts.append("角色弧位置:\n" + "\n".join(f"- {l}" for l in arc_lines))
            if conflict_lines:
                parts.append("活跃冲突:\n" + "\n".join(f"- {l}" for l in conflict_lines))
            if state_lines:
                parts.append("角色触发条件:\n" + "\n".join(state_lines))

            arc_progress_block = self._scene_plan_arc_progress(db, work_id)
            if arc_progress_block:
                parts.append(arc_progress_block)

            if parts:
                context["scene_plan"] = "\n\n".join(parts)
                _logger.info(f"Scene plan: {len(arc_lines)} arcs, {len(conflict_lines)} conflicts, {len(state_lines)} triggers")

        except Exception as e:
            _logger.error(f"Scene plan injection failed (non-fatal): {e}")

    @staticmethod
    def _scene_plan_db(orch: Any) -> Any:
        """Resolve the world DB via the StateManager factory (None when unavailable)."""
        # Load character states via StateManager
        state_factory = getattr(orch, '_state_updater_factory', None)
        if not state_factory:
            return None
        db = getattr(state_factory.updater, '_db', None)
        if db:
            return db
        # v7.9 顺带发现修复：原写法 ``A or B if C else None`` 解析为 ``(A or B) if C else None``，
        # orchestrator 没有 _get_world_db 时即使 updater._db 存在也返回 None，场景规划整体静默跳过。
        return orch._get_world_db() if hasattr(orch, '_get_world_db') else None

    @staticmethod
    def _scene_plan_char_list(context: Dict) -> List[Any]:
        """Get active characters from context (roles JSON / list / dict); [] when unusable."""
        chars_data = context.get("roles", "")
        if not chars_data:
            return []
        try:
            import json as _json
            if isinstance(chars_data, str):
                roles = _json.loads(chars_data)
            else:
                roles = chars_data
            if isinstance(roles, list):
                char_list = roles
            elif isinstance(roles, dict) and "roles" in roles:
                char_list = roles["roles"]
            else:
                char_list = list(roles.values()) if isinstance(roles, dict) else []
        except Exception:
            return []
        return char_list

    @staticmethod
    def _scene_plan_character_lines(
        char_list: List[Any], state_mgr: Any, behavior_mgr: Any, context: Dict
    ) -> "tuple[List[str], List[str]]":
        """Per-character compact state + arc hints + behavior triggers → (state_lines, arc_lines)."""
        state_lines: List[str] = []
        arc_lines: List[str] = []
        for char in char_list[:6]:
            if isinstance(char, dict):
                name = char.get("name", char.get("static", {}).get("name", ""))
            elif hasattr(char, 'static'):
                name = char.static.name
            elif hasattr(char, 'name'):
                name = char.name
            else:
                name = str(char)

            if not name:
                continue

            try:
                state = state_mgr.get_or_create(char, context.get("_outline_item_index", 0))
                if state:
                    state_lines.append(state.to_prompt_compact())

                    # Arc stage awareness
                    arc_labels = {
                        "refusal_of_call": "拒绝召唤→需要推动力",
                        "crossing_threshold": "跨越门槛→展示决心",
                        "trials": "试炼之中→遭遇挫折或小胜",
                        "abyss": "深渊时刻→最大危机",
                        "transformation": "蜕变重生→获得新认知",
                        "atonement": "赎罪/和解→修复关系",
                        "return": "回归→展现成长结果",
                    }
                    arc_hint = arc_labels.get(state.arc_stage, "")
                    if arc_hint:
                        arc_lines.append(f"{name}: {arc_hint}")
            except Exception:
                pass

            try:
                behavior = behavior_mgr.get_or_infer(name)
                if behavior and behavior.triggers:
                    trigger_strs = []
                    for t in behavior.triggers[:2]:
                        trigger_strs.append(f"触发'{t.trigger_keywords}': {t.behavior_tendency}")
                    if trigger_strs:
                        state_lines.append(f"  [{name}触发条件] {'; '.join(trigger_strs)}")
            except Exception:
                pass
        return state_lines, arc_lines

    @staticmethod
    def _scene_plan_conflict_lines(orch: Any, work_id: str) -> List[str]:
        """Check active conflicts (non-fatal)."""
        conflict_lines: List[str] = []
        try:
            conflict_mgr = getattr(orch, 'conflict_manager', None)
            if conflict_mgr and work_id:
                active_conflicts = conflict_mgr.get_active_conflicts(work_id, limit=3)
                for ac in active_conflicts:
                    conflict_lines.append(
                        f"{ac.description} ({ac.conflict_type}, 强度:{ac.intensity:.1f})"
                    )
        except Exception:
            pass
        return conflict_lines

    @staticmethod
    def _scene_plan_arc_progress(db: Any, work_id: str) -> str:
        """Story Engine: fetch arc progress block ("" when none / on error)."""
        try:
            from ..arc_manager import ArcManager
            arc_mgr = ArcManager(db=db)
            arc_progress = arc_mgr.get_story_progress(work_id)
            if arc_progress:
                progress_lines = ["弧线进度:"]
                for arc_type, info in arc_progress.items():
                    progress_lines.append(f"  - {arc_type}: {info.get('count', 0)}个弧线, 平均{info.get('average_progress', 0)}%")
                return "\n".join(progress_lines)
        except Exception:
            pass
        return ""


def bind_chapter_outline(context: Dict, chapter_no: int) -> bool:
    """Bind the outline item for ``chapter_no`` into ``context``.

    Standalone entry for non-SmartLoop write paths (V1 pipeline / GoalRunner
    override-intent runs)：这些路径此前从不注入 chapter_outline，模型只能
    从整包大纲里猜「下一章」，会写偏或复写前章。

    Returns True when an outline item was bound.
    """
    if not chapter_no or chapter_no <= 0:
        return False
    if context.get("chapter_outline"):
        return False  # 已有绑定（如 SmartLoop 注入过），不覆盖
    outline_raw = context.get("outline", "")
    if not outline_raw:
        return False
    try:
        if isinstance(outline_raw, str):
            from ..core.json_utils import extract_json
            outline_data = extract_json(outline_raw)
        else:
            outline_data = outline_raw
        items = flatten_outline_items(outline_data)
    except (json.JSONDecodeError, TypeError) as e:
        _logger.error(f"bind_chapter_outline: failed to parse outline: {e}")
        return False
    if not items:
        return False
    OutlineInjectionMixin._apply_chapter_outline_binding(
        chapter_no - 1, chapter_no, items, context
    )
    return _safe_int(context.get("_outline_item_index", -1)) >= 0
