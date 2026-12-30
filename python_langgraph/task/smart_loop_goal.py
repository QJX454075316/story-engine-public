"""GoalDecomposeMixin — extracted from smart_loop.py."""

from ..core.chapter_number import chapter_order_from_data
from ..core.chapter_number import parse_chapter_number
from ..genre_recognizer import GENRE_KEYWORDS
from ..intent.intent_decision import decide_intent
from ..intent.intent_decision import final_user_instruction
from ..intent.capability_registry import get_capability
from .smart_loop_types import GoalAnalysis
from .smart_loop_types import LoopTask
from .smart_loop_types import _context_has_content
from datetime import datetime
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
import json
import re
import uuid
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("task.smart_loop")

# Correct writing flow order: 大纲 → 时间线 → 章节 → 一致性检查
_FALLBACK_INTENT_KEYWORDS = [
    ("删除", "delete_chapter"),
    ("移除", "delete_chapter"),
    ("删掉", "delete_chapter"),
    ("去掉", "delete_chapter"),
    ("清理", "delete_chapter"),
    ("世界", "generate_worldview"),
    ("角色", "generate_roles"),
    ("大纲", "generate_outline"),       # Outline before timeline!
    ("时间线", "generate_timeline"),     # Timeline after outline
    ("拆分", "split_outline"),
    ("写", "write_chapter"),
    ("章", "write_chapter"),
    ("继续", "write_chapter"),
    ("检查", "check_consistency"),
    ("一致", "check_consistency"),
    ("改写", "rewrite_text"),
    ("润色", "rewrite_text"),
    ("修改", "rewrite_text"),
    ("总结", "summarize_chapter"),
    ("摘要", "summarize_chapter"),
]

_FALLBACK_SKIP_MAP = {
    "generate_worldview": "worldview",
    "generate_roles": "roles",
    "generate_outline": "outline",
    "generate_timeline": "timeline",
}


class GoalDecomposeMixin:
    async def _analyze_goal(self, user_message: str, context: Dict) -> GoalAnalysis:
        """Deep LLM-driven analysis of what the user really wants.

        v6: Delegates to GoalAnalyzer for goal-type classification and volume estimation.
        """
        # v6: Use GoalAnalyzer for initial classification
        try:
            from ..intent.goal_analyzer import GoalAnalyzer
            from ..intent.intent_router import IntentResult, IntentDomain
            intent_result = IntentResult(domain=IntentDomain.NOVEL, action="write_chapter", confidence=0.5, detail=user_message)
            goal_result = await GoalAnalyzer().analyze(user_message, intent_result, context)
            if goal_result and goal_result.goal_type:
                goal = GoalAnalysis(
                    primary_goal=user_message,
                    goal_type=goal_result.goal_type,
                    subtasks_needed=goal_result.subtasks,
                    estimated_chapters=goal_result.estimated_chapters,
                    success_criteria="",
                    target_volume="",
                )
                return self._enrich_goal_analysis(goal, user_message, context)
        except Exception as e:
            _logger.error(f"GoalAnalyzer failed, using LLM/fallback: {e}")

        ctx_summary = self._build_context_summary(context)

        system = """你是小说创作目标分析专家。深度分析用户输入，理解他们真正想要什么。

分析维度：
1. 核心目标（1句话概括）
2. 目标类型：create_world / write_chapters / revise_content / query_info / mixed
3. 完成此目标需要哪些子任务（按正确写作流程排序）
4. 估算需要写多少章（写作类目标）
5. 成功标准（如何判断目标已完成）
6. 注意事项（已有内容的复用、依赖关系等）

**正确写作流程：角色+世界观 → 大纲 → 时间线 → 章节 → 一致性检查**
- 大纲基于角色设定和世界观生成，不能凭空编造
- 时间线基于大纲生成，不能反过来
- 生成/重新生成多个内容时，必须按这个顺序排列子任务

关键：用户可能用模糊语言（"继续"、"开始吧"、"往下推"），根据作品状态推断具体需求。"""

        user = f"""{ctx_summary}

用户输入：{user_message}

只返回JSON：
{{"primary_goal":"...","goal_type":"...","subtasks_needed":[...],"estimated_chapters":0,"priority_order":[...],"success_criteria":"...","notes":"...","target_volume":""}}

**重要**：
- **若用户说"重新生成第X卷"，target_volume 必须填写为"第X卷"（如"第一卷"），estimated_chapters 必须反映该卷实际章节数**
- 若用户要求写多章、"第X章到第Y章"，estimated_chapters 必须反映实际章节数
- **重新生成/重写已有内容时，subtasks_needed 只包含写章节和检查一致性，不要包含"生成世界观""生成角色""生成大纲""生成时间线"等结构创建任务**（这些结构已存在，只需基于它们写新内容）
- 若用户要求生成大纲+时间线+章节，subtasks_needed 必须按顺序排列：先生成大纲 → 再生成时间线 → 再写章节
- 大纲是时间线的上游，永远不要先于大纲创建时间线"""

        if self._llm_fn:
            try:
                data = self._extract_json(await self._call_llm_async(system, user))
                if data:
                    goal = GoalAnalysis(
                        primary_goal=data.get("primary_goal") or user_message,
                        goal_type=data.get("goal_type") or "mixed",
                        subtasks_needed=data.get("subtasks_needed") or [user_message],
                        estimated_chapters=data.get("estimated_chapters") or 0,
                        priority_order=data.get("priority_order") or [],
                        success_criteria=data.get("success_criteria") or "",
                        notes=data.get("notes") or "",
                        target_volume=data.get("target_volume") or "",
                    )
                    # Post-process: fill in missing fields from fallback logic
                    return self._enrich_goal_analysis(goal, user_message, context)
            except Exception as e:
                _logger.error(f"LLM goal analysis failed: {e}")

        return self._fallback_goal_analysis(user_message, context)

    def _auto_detect_genre(self, user_message: str, context: Dict) -> None:
        """Auto-detect genre from user message and update meta.json if genre is unset."""
        current_genre = context.get("novel_genre", "")
        if current_genre and current_genre != "其他":
            return  # Genre already set by user

        work_path = context.get("work_path", "")
        if not work_path:
            return

        matched: Dict[str, int] = {}
        for genre, keywords in GENRE_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in user_message)
            if score > 0:
                matched[genre.value] = score
        if not matched:
            return

        best_genre = max(matched, key=matched.get)
        max_score = matched[best_genre]
        confidence = min(0.9, max_score / 5.0)
        if confidence < 0.2:
            return

        _logger.info(f"Auto-detected genre: {best_genre} (confidence={confidence:.2f}, keywords matched)")
        context["novel_genre"] = best_genre

        # Update meta.json
        import json as _json
        from pathlib import Path as _Path
        meta_path = _Path(work_path) / ".novel" / "meta.json"
        try:
            if meta_path.exists():
                meta = _json.loads(meta_path.read_text(encoding="utf-8"))
                meta["genre"] = best_genre
                meta["updatedAt"] = datetime.now().isoformat()
                meta_path.write_text(_json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                _logger.info(f"Updated meta.json genre to: {best_genre}")
        except Exception as e:
            _logger.error(f"Failed to update meta.json genre: {e}")

    def _enrich_goal_analysis(self, goal: GoalAnalysis, user_message: str, context: Dict) -> GoalAnalysis:
        """Post-process goal analysis to fill in fields the LLM may have missed."""
        # Auto-detect genre from user message if current genre is "其他" or empty
        self._auto_detect_genre(user_message, context)

        delete_chapter_no = self._delete_chapter_number(user_message)
        if delete_chapter_no > 0:
            self._enrich_as_delete_chapter(goal, delete_chapter_no)
            return goal

        self._enrich_structure_only_request(goal, user_message)

        # Fill target_volume from user message pattern
        if not goal.target_volume:
            vol_match = re.search(r'第[一二三四五六七八九十\d]+卷', user_message)
            if vol_match:
                goal.target_volume = vol_match.group(0)

        # V6.5: cap single-chapter requests（须匹配中文数字；不要在函数内 import re——
        # 局部 import 曾使 re 成为局部变量，令上方 re.search 抛 UnboundLocalError，
        # 单章保护整体失效并引发整卷误删，见 test_goal_enrich.py）
        single_chapter = bool(re.search(r'写第\s*[一二三四五六七八九十百零两\d]+\s*章\s*$', user_message))
        if single_chapter and goal.estimated_chapters > 1:
            goal.estimated_chapters = 1

        explicit_range = self._explicit_chapter_range(user_message)
        if explicit_range:
            goal.target_chapter_start, goal.target_chapter_end = explicit_range
            goal.estimated_chapters = goal.target_chapter_end - goal.target_chapter_start + 1

        self._enrich_estimated_chapters_from_outline(goal, context, explicit_range, single_chapter)
        self._enrich_regeneration_subtasks(goal, user_message, context)
        return goal

    def _enrich_as_delete_chapter(self, goal: GoalAnalysis, delete_chapter_no: int) -> None:
        subtask = self._delete_chapter_task_description(delete_chapter_no)
        goal.primary_goal = subtask
        goal.goal_type = "manage_chapters"
        goal.subtasks_needed = [subtask]
        goal.priority_order = [subtask]
        goal.estimated_chapters = 0
        goal.success_criteria = "指定章节已移入回收目录，可恢复"
        goal.notes = "删除章节请求不会触发章节写作或前置结构生成"
        goal.target_chapter_start = delete_chapter_no
        goal.target_chapter_end = delete_chapter_no

    def _enrich_structure_only_request(self, goal: GoalAnalysis, user_message: str) -> None:
        """Structure-only requests (no explicit write) become create_world with mapped subtasks."""
        requested_structure = self._requested_structure_intents(user_message)
        explicit_write = self._explicit_write_requested(user_message)
        if not (requested_structure and not explicit_write):
            return
        label_map = {
            "generate_worldview": "生成世界观",
            "generate_roles": "生成角色设定",
            "generate_timeline": "生成时间线",
            "generate_outline": "生成故事大纲",
            "split_outline": "拆分大纲",
        }
        allowed = set(requested_structure)
        goal.goal_type = "create_world"
        goal.estimated_chapters = 0
        goal.subtasks_needed = [label_map[intent] for intent in requested_structure if intent in allowed]
        goal.priority_order = list(goal.subtasks_needed)

    @staticmethod
    def _enrich_estimated_chapters_from_outline(
        goal: GoalAnalysis, context: Dict, explicit_range: Any, single_chapter: bool
    ) -> None:
        """Fill/override estimated_chapters from outline (source of truth)."""
        if goal.goal_type not in ("write_chapters", "revise_content"):
            return
        outline = context.get("outline", "")
        outline_count = 0
        if outline and isinstance(outline, str):
            try:
                outline_data = json.loads(outline)
                items = outline_data.get("items", [])
                if items:
                    outline_count = len(items)
            except (json.JSONDecodeError, TypeError):
                pass
            if not outline_count:
                ch_matches = re.findall(r'第[一二三四五六七八九十百千\d]+章', str(outline))
                if ch_matches:
                    outline_count = len(ch_matches)
        if outline_count > 0 and explicit_range:
            pass
        elif outline_count > 0:
            if goal.estimated_chapters > outline_count:
                missing = goal.estimated_chapters - outline_count
                _logger.info(
                    f'Outline has {outline_count} items, need {goal.estimated_chapters} chapters — '
                    f'will append missing outline items during chapter injection ({missing} missing)'
                )
            elif goal.estimated_chapters < outline_count and not single_chapter:
                _logger.info(f'Outline has {outline_count} items, but goal only targets {goal.estimated_chapters} — increasing to {outline_count}')
                goal.estimated_chapters = outline_count
            elif goal.estimated_chapters <= 0:
                goal.estimated_chapters = outline_count
        elif goal.estimated_chapters <= 0:
            goal.estimated_chapters = 1

    @staticmethod
    def _enrich_regeneration_subtasks(goal: GoalAnalysis, user_message: str, context: Dict) -> None:
        """Strip generate_outline/generate_timeline/regenerate_structure subtasks
        when outline/timeline already exist (regeneration case)."""
        has_outline = _context_has_content(context.get("outline"))
        has_timeline = _context_has_content(context.get("timeline"))
        is_regen = any(kw in user_message for kw in ["重新", "重写", "重新生成"])
        if not is_regen:
            return
        goal.subtasks_needed = [
            s for s in goal.subtasks_needed
            if not (has_outline and "大纲" in s and "重新生成大纲" not in user_message)
            and not (has_timeline and "时间线" in s and "重新生成时间线" not in user_message)
        ]
        # Add generate_outline if user explicitly asked to regenerate outline
        if "大纲" in user_message and not any("generate_outline" == s or "生成大纲" in s or "大纲" in s for s in goal.subtasks_needed):
            goal.subtasks_needed.insert(0, "重新生成大纲")
        # Add generate_timeline if user explicitly asked to regenerate timeline
        if "时间线" in user_message and not any("generate_timeline" == s or "时间线" in s for s in goal.subtasks_needed):
            idx = 1 if "大纲" in user_message else 0
            goal.subtasks_needed.insert(idx, "重新生成时间线")
        # Ensure write_chapter is present
        if not any("章" in s or "写" in s for s in goal.subtasks_needed):
            goal.subtasks_needed.append("写新章节")
        # Ensure check_consistency is present
        if not any("一致" in s or "检查" in s for s in goal.subtasks_needed):
            goal.subtasks_needed.append("检查一致性")

    @staticmethod
    def _final_user_instruction(user_message: str) -> str:
        """Return the last explicit instruction, ignoring quoted/design context."""
        return final_user_instruction(user_message)

    @staticmethod
    def _clear_chapter_files(work_path: str) -> int:
        """整卷重生成前清理旧章节：移入 .novel/trash/<时间戳>/，绝不硬删。

        2026-07-09 事故防御：unlink 无备份曾造成 5 章不可恢复丢失。
        """
        import shutil
        import time
        from pathlib import Path as _Path

        chapters_dir = _Path(work_path) / "chapters"
        if not chapters_dir.exists():
            return 0
        old_files = list(chapters_dir.glob("*.json"))
        if not old_files:
            return 0
        trash_dir = _Path(work_path) / ".novel" / "trash" / time.strftime("%Y%m%d_%H%M%S")
        trash_dir.mkdir(parents=True, exist_ok=True)
        for f in old_files:
            shutil.move(str(f), str(trash_dir / f.name))
        return len(old_files)

    @staticmethod
    def _delete_chapter_number(user_message: str) -> int:
        """Return the requested chapter number for explicit delete requests."""
        target = GoalDecomposeMixin._final_user_instruction(user_message) or user_message
        delete_words = ["删除", "移除", "删掉", "去掉", "清理", "清除"]
        if not any(word in target for word in delete_words):
            return 0
        if "章" not in target and "chapter" not in target.lower():
            return 0
        return parse_chapter_number(target)

    @staticmethod
    def _delete_chapter_task_description(chapter_no: int) -> str:
        return f"删除第{chapter_no}章"

    def _execute_delete_chapter(self, task: LoopTask, context: Dict) -> Dict:
        chapter_no = parse_chapter_number(task.description)
        if chapter_no <= 0:
            chapter_no = self._delete_chapter_number(task.description)
        if chapter_no <= 0:
            return {
                "success": False,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": {},
                "error": "无法识别要删除的章节编号",
            }

        work_path = context.get("work_path") or context.get("project_path")
        if not work_path:
            return {
                "success": False,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": {"deleted_chapter_order": chapter_no},
                "error": "缺少 work_path，无法持久化删除章节",
            }

        candidates = self._chapter_delete_candidates(str(work_path), chapter_no, context)
        public_candidates = [self._public_delete_candidate(item) for item in candidates]
        if not candidates:
            return {
                "success": False,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": {"deleted_chapter_order": chapter_no, "candidates": []},
                "error": f"没有找到第{chapter_no}章对应的章节文件",
            }

        selected, selection_reason = self._select_delete_candidates(candidates)
        if not selected:
            return {
                "success": False,
                "task_intent": task.intent,
                "task_description": task.description,
                "output": {
                    "deleted_chapter_order": chapter_no,
                    "needs_confirmation": True,
                    "candidates": public_candidates,
                    "selection_reason": selection_reason,
                },
                "error": f"存在多个第{chapter_no}章候选，无法确定哪一个是多余的",
            }

        import shutil
        import time
        from pathlib import Path as _Path

        trash_dir = _Path(str(work_path)) / ".novel" / "trash" / time.strftime("%Y%m%d_%H%M%S")
        trash_dir.mkdir(parents=True, exist_ok=True)

        deleted_files: List[str] = []
        for item in selected:
            src = _Path(item["path"])
            dst = trash_dir / src.name
            if dst.exists():
                dst = trash_dir / f"{src.stem}_{uuid.uuid4().hex[:6]}{src.suffix}"
            shutil.move(str(src), str(dst))
            deleted_files.append(str(dst))

        remaining_chapters = self._remove_deleted_chapters_from_context(context, chapter_no, selected)
        return {
            "success": True,
            "task_intent": task.intent,
            "task_description": task.description,
            "output": {
                "deleted_chapter_order": chapter_no,
                "deleted_files": deleted_files,
                "trash_dir": str(trash_dir),
                "selection_reason": selection_reason,
                "candidates": public_candidates,
                "chapters": remaining_chapters,
            },
            "error": "",
            "metadata": {"safe_delete": True, "needs_confirmation": False},
        }

    def _chapter_delete_candidates(self, work_path: str, chapter_no: int, context: Dict) -> List[Dict[str, Any]]:
        from pathlib import Path as _Path

        chapters_dir = _Path(work_path) / "chapters"
        if not chapters_dir.exists():
            return []
        outline_title = self._outline_title_for_chapter(context, chapter_no)
        candidates: List[Dict[str, Any]] = []
        for file_path in sorted(chapters_dir.glob("*.json")):
            try:
                with open(file_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except Exception:
                data = {}
            order = chapter_order_from_data(data, 0) or parse_chapter_number(file_path.name)
            if order != chapter_no:
                continue
            title = str(data.get("title") or data.get("chapter_title") or "")
            content = str(data.get("content") or data.get("raw_response") or "")
            marker_text = f"{file_path.name} {title}".lower()
            score = 0
            reasons: List[str] = []
            if any(word in marker_text for word in ["多余", "重复", "副本", "copy", "duplicate", "extra", "placeholder"]):
                score += 4
                reasons.append("文件名或标题带有重复/多余标记")
            if any(word in title for word in ["占位", "未命名", "空白"]):
                score += 3
                reasons.append("标题疑似占位")
            if len(content.strip()) < 80:
                score += 3
                reasons.append("正文为空或过短")
            if outline_title and title and outline_title not in title and title not in outline_title:
                score += 1
                reasons.append(f"标题与第{chapter_no}章大纲标题不一致")
            candidates.append({
                "path": str(file_path),
                "file_name": file_path.name,
                "id": data.get("id") or data.get("chapter_id") or "",
                "order": order,
                "title": title,
                "content_length": len(content.strip()),
                "score": score,
                "reasons": reasons or ["章节编号匹配"],
            })
        return candidates

    def _select_delete_candidates(self, candidates: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], str]:
        if len(candidates) == 1:
            return [candidates[0]], "只有一个章节编号候选，按用户指定章节删除"

        ranked = sorted(candidates, key=lambda item: int(item.get("score") or 0), reverse=True)
        top = ranked[0]
        second_score = int(ranked[1].get("score") or 0) if len(ranked) > 1 else 0
        top_score = int(top.get("score") or 0)
        if top_score >= 3 and top_score >= second_score + 2:
            return [top], "根据候选评分识别出唯一高置信多余章节"
        return [], "多个候选缺少唯一高置信多余标记，需用户确认"

    def _public_delete_candidate(self, item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "file_name": item.get("file_name"),
            "id": item.get("id"),
            "order": item.get("order"),
            "title": item.get("title"),
            "content_length": item.get("content_length"),
            "score": item.get("score"),
            "reasons": item.get("reasons"),
        }

    def _outline_title_for_chapter(self, context: Dict, chapter_no: int) -> str:
        outline = context.get("outline")
        data = None
        if isinstance(outline, str):
            try:
                data = json.loads(outline)
            except (json.JSONDecodeError, TypeError):
                data = None
        elif isinstance(outline, dict):
            data = outline
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return ""
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            order = chapter_order_from_data(item, idx + 1)
            if order == chapter_no:
                return str(item.get("title") or "")
        return ""

    def _remove_deleted_chapters_from_context(
        self,
        context: Dict,
        chapter_no: int,
        deleted_candidates: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        chapters = context.get("chapters")
        if not isinstance(chapters, list):
            return []

        deleted_ids = {str(item.get("id")) for item in deleted_candidates if item.get("id")}
        deleted_names = {str(item.get("file_name")) for item in deleted_candidates if item.get("file_name")}
        remove_remaining = len(deleted_candidates)
        remaining: List[Dict[str, Any]] = []
        for idx, chapter in enumerate(chapters):
            if not isinstance(chapter, dict):
                remaining.append(chapter)
                continue
            order = chapter_order_from_data(chapter, idx + 1)
            chapter_id = str(chapter.get("id") or chapter.get("chapter_id") or "")
            file_name = str(chapter.get("file_name") or chapter.get("filename") or chapter.get("_file") or "")
            has_context_ref = bool(chapter_id or file_name)
            matched = order == chapter_no and (
                (deleted_ids and chapter_id in deleted_ids)
                or (deleted_names and file_name in deleted_names)
                or (not has_context_ref and remove_remaining > 0)
            )
            if matched and remove_remaining > 0:
                remove_remaining -= 1
                continue
            remaining.append(chapter)
        context["chapters"] = remaining
        context["chapter_count"] = len(remaining)
        return remaining

    @staticmethod
    def _explicit_write_requested(user_message: str) -> bool:
        if GoalDecomposeMixin._delete_chapter_number(user_message) > 0:
            return False
        final_instruction = GoalDecomposeMixin._final_user_instruction(user_message)
        structure_only_patterns = [
            r'生成.*世界观',
            r'重新生成.*世界观',
            r'补全.*世界观',
            r'生成.*角色',
            r'生成.*大纲',
            r'生成.*时间线',
        ]
        if final_instruction and any(re.search(pattern, final_instruction) for pattern in structure_only_patterns):
            return False

        patterns = [
            r'写第[一二三四五六七八九十百千\d]+章',
            r'第[一二三四五六七八九十百千\d]+章',
            r'写.*章',
            r'续写',
            r'继续写',
            r'正文',
            r'章节',
        ]
        target = final_instruction or user_message
        return any(re.search(pattern, target) for pattern in patterns)

    @staticmethod
    def _explicit_chapter_range(user_message: str) -> Optional[tuple[int, int]]:
        target = GoalDecomposeMixin._final_user_instruction(user_message) or user_message
        token = r"[一二两三四五六七八九十百千零〇\d]+"
        sep = r"(?:到|至|~|～|-|—|--)"
        patterns = [
            rf"第\s*({token})\s*章?\s*{sep}\s*第?\s*({token})\s*章",
            rf"({token})\s*{sep}\s*({token})\s*章",
        ]
        for pattern in patterns:
            match = re.search(pattern, target)
            if not match:
                continue
            start = parse_chapter_number(f"第{match.group(1)}章")
            end = parse_chapter_number(f"第{match.group(2)}章")
            if start > 0 and end > 0:
                return (start, end) if start <= end else (end, start)
        return None

    @staticmethod
    def _requested_structure_intents(user_message: str) -> List[str]:
        decision = decide_intent(user_message)
        if decision.confidence >= 0.8 and decision.primary_intent in {
            "update_canon",
            "generate_worldview",
            "generate_roles",
            "generate_timeline",
            "generate_outline",
        }:
            return decision.all_intents or [decision.primary_intent]

        final_instruction = GoalDecomposeMixin._final_user_instruction(user_message)
        if final_instruction:
            direct_checks = [
                ("update_canon", [r'(补充|完善|更新|写入|加入|保存).*隐藏.*世界观', r'(补充|完善|更新|写入|加入|保存).*隐藏.*设定', r'(补充|完善|更新|写入|加入|保存).*真相', r'Canon\s*OS', r'canon']),
                ("generate_worldview", [r'生成.*世界观', r'重新生成.*世界观', r'补全.*世界观']),
                ("generate_roles", [r'生成.*角色', r'生成.*人物', r'补全.*角色']),
                ("generate_timeline", [r'生成.*时间线', r'补全.*时间线']),
                ("generate_outline", [r'生成.*大纲', r'补全.*大纲']),
            ]
            direct = [
                intent for intent, patterns in direct_checks
                if any(re.search(pattern, final_instruction) for pattern in patterns)
            ]
            if direct:
                return direct

        checks = [
            ("update_canon", ["隐藏世界观", "隐藏的世界观", "隐藏设定", "隐藏的设定", "隐藏真相", "终极真相", "Canon OS", "canon"]),
            ("generate_worldview", ["世界观", "世界设定", "世界背景", "世界格局", "阵营", "修炼体系", "魔法体系"]),
            ("generate_roles", ["角色", "人物", "主角", "配角"]),
            ("generate_timeline", ["时间线", "年代", "纪元"]),
            ("generate_outline", ["大纲", "outline", "章节划分"]),
        ]
        intents = []
        for intent, keywords in checks:
            if any(keyword in user_message for keyword in keywords):
                intents.append(intent)
        return intents

    def _build_context_summary(self, context: Dict) -> str:
        """Build a concise context summary for prompts."""
        parts = [
            f"标题：{context.get('novel_title', '未命名')}",
            f"类型：{context.get('novel_genre', '其他')}",
        ]
        for key, label in [("worldview","世界观"),("roles","角色"),("timeline","时间线"),("outline","大纲")]:
            val = context.get(key, "")
            has_content = _context_has_content(val)
            parts.append(f"{label}：{'已有' if has_content else '无'}{' (' + str(len(str(val))) + '字)' if has_content else ''}")
        recent = context.get("recent_chapters", [])
        ch_count = len(recent)
        parts.append(f"已写章节：{ch_count}章")
        # Group chapters by volume for volume-aware goal analysis
        if recent:
            vol_map: Dict[str, int] = {}
            for ch in recent:
                if isinstance(ch, dict):
                    vol = ch.get("volume", "未分卷") or "未分卷"
                    vol_map[vol] = vol_map.get(vol, 0) + 1
            if vol_map:
                vol_parts = [f"{v}({c}章)" for v, c in sorted(vol_map.items())]
                parts.append(f"章卷分布：{', '.join(vol_parts)}")
        return "\n".join(f"- {p}" for p in parts)

    # #9: Improved fallback with richer keyword matching
    def _fallback_goal_analysis(self, user_message: str, context: Dict) -> GoalAnalysis:
        """Improved keyword-based goal analysis."""
        missing = self._fallback_missing_elements(context)

        delete_chapter_no = self._delete_chapter_number(user_message)
        if delete_chapter_no > 0:
            subtask = self._delete_chapter_task_description(delete_chapter_no)
            return GoalAnalysis(
                primary_goal=subtask,
                goal_type="manage_chapters",
                subtasks_needed=[subtask],
                estimated_chapters=0,
                priority_order=[subtask],
                success_criteria="指定章节已移入回收目录，可恢复",
                notes="删除章节请求不会触发章节写作或前置结构生成",
                target_chapter_start=delete_chapter_no,
                target_chapter_end=delete_chapter_no,
            )

        goal_type, primary, subtasks = self._fallback_classify_goal(user_message, context, missing)

        explicit_range = self._explicit_chapter_range(user_message)
        est_chapters = self._fallback_estimate_chapters(goal_type, explicit_range, context)

        # Detect target volume from user message (e.g., "重新生成第一卷")
        target_vol = ""
        vol_match = re.search(r'第[一二三四五六七八九十\d]+卷', user_message)
        if vol_match:
            target_vol = vol_match.group(0)

        return GoalAnalysis(
            primary_goal=primary,
            goal_type=goal_type,
            subtasks_needed=subtasks,
            estimated_chapters=est_chapters,
            priority_order=list(subtasks),
            success_criteria="所有子任务完成",
            target_volume=target_vol,
            target_chapter_start=explicit_range[0] if explicit_range else 0,
            target_chapter_end=explicit_range[1] if explicit_range else 0,
        )

    @staticmethod
    def _fallback_missing_elements(context: Dict) -> List[str]:
        """Detect missing structural elements, in canonical generation order."""
        missing = []
        if not _context_has_content(context.get("worldview")): missing.append("生成世界观")
        if not _context_has_content(context.get("roles")): missing.append("生成角色设定")
        if not _context_has_content(context.get("timeline")): missing.append("生成时间线")
        if not _context_has_content(context.get("outline")): missing.append("生成故事大纲")
        return missing

    @staticmethod
    def _fallback_classify_goal(
        user_message: str, context: Dict, missing: List[str]
    ) -> "tuple[str, str, List[str]]":
        """Rich keyword matching with priority → (goal_type, primary_goal, subtasks).

        Structure-only requests should not be upgraded into chapter writing just
        because they mention 小说内容.
        """
        msg = user_message.lower()
        if any(kw in msg for kw in ["世界观","世界设定","世界背景","修炼体系","魔法体系","阵营"]):
            goal_type = "create_world"
            primary = "创建世界观设定"
            subtasks = ["生成世界观"] + [s for s in missing if "世界观" not in s]

        elif any(kw in msg for kw in ["角色","人物","主角","配角"]):
            goal_type = "create_world"
            primary = "创建角色设定"
            subtasks = ["生成角色设定"] + [s for s in missing if "角色" not in s]

        elif any(kw in msg for kw in ["时间线","时间","年代","纪元"]):
            goal_type = "create_world"
            primary = "创建时间线"
            subtasks = ["生成时间线"]

        elif any(kw in msg for kw in ["大纲","outline","章节划分"]):
            goal_type = "create_world"
            primary = "创建故事大纲"
            subtasks = ["生成大纲"] + (["拆分大纲"] if _context_has_content(context.get("outline")) else [])

        elif any(kw in msg for kw in ["创建","新建","开始","初始化"]):
            goal_type = "create_world"
            primary = "从零开始创建小说"
            subtasks = missing or ["生成世界观", "生成角色设定", "生成大纲"]

        elif any(kw in msg for kw in ["卷","章","写","继续","续写","下一章","再写","章节","正文"]):
            goal_type = "write_chapters"
            primary = "写新章节"
            subtasks = ["写新章节", "检查一致性", "更新角色状态"]
            if missing:
                subtasks = missing + subtasks

        elif any(kw in msg for kw in ["重新生成大纲和时间线", "重新生成大纲", "重新生成时间线"]):
            # Regenerate outline and/or timeline only (no chapter writing)
            goal_type = "regenerate_structure"
            primary = f"重新生成: {user_message}"
            subtasks = []
            if any(kw in msg for kw in ["大纲", "outline"]):
                subtasks.append("生成大纲")
            if any(kw in msg for kw in ["时间线", "timeline"]):
                subtasks.append("生成时间线")
            if not subtasks:
                subtasks = ["生成大纲", "生成时间线"]

        elif any(kw in msg for kw in ["重新","重写","重生成","重新生成"]):
            # Regeneration: user wants to recreate existing content
            goal_type = "write_chapters"
            primary = f"重新生成: {user_message}"
            subtasks = []
            if _context_has_content(context.get("timeline")): subtasks.append("生成时间线")
            if _context_has_content(context.get("outline")): subtasks.append("生成大纲")
            subtasks.append("写新章节")
            subtasks.append("检查一致性")
            if not subtasks or len(subtasks) <= 2:
                subtasks = ["生成时间线", "生成大纲", "拆分大纲", "写新章节", "检查一致性"]

        elif any(kw in msg for kw in ["修改","改写","润色","调整","改"]):
            goal_type = "revise_content"
            primary = f"修改内容: {user_message}"
            subtasks = ["改写文本", "检查一致性"]

        elif any(kw in msg for kw in ["检查","一致","矛盾","bug","问题"]):
            goal_type = "query_info"
            primary = f"检查问题: {user_message}"
            subtasks = ["检查一致性"]

        elif any(kw in msg for kw in ["总结","摘要","概括","前情"]):
            goal_type = "query_info"
            primary = f"总结分析: {user_message}"
            subtasks = ["总结章节"]

        else:
            goal_type = "mixed"
            primary = user_message
            subtasks = [user_message]
        return goal_type, primary, subtasks

    @staticmethod
    def _fallback_estimate_chapters(goal_type: str, explicit_range: Any, context: Dict) -> int:
        """Estimate chapter count for write_chapters goals (explicit range → outline items → regex)."""
        if goal_type != "write_chapters":
            return 0
        est_chapters = (
            explicit_range[1] - explicit_range[0] + 1
            if explicit_range else 1
        )
        outline = context.get("outline", "")
        if outline and isinstance(outline, str) and not explicit_range:
            # Try JSON parse first (items array from structured outline)
            try:
                outline_data = json.loads(outline)
                items = outline_data.get("items", [])
                if items:
                    est_chapters = len(items)
            except (json.JSONDecodeError, TypeError):
                pass
            # Fallback to regex (supports both Chinese and Arabic numerals)
            if est_chapters <= 1:
                ch_matches = re.findall(r'第[一二三四五六七八九十百千\d]+章', str(outline))
                if ch_matches:
                    est_chapters = len(ch_matches)
        return est_chapters

    # ================================================================
    # Phase 2: Task Decomposition
    # ================================================================

    # ---- v8 P1: 规划器调度（模型先行 / 规则先行可切换）----------------
    #
    # 背景：下面 _decompose_tasks_rules 是六级回退，模型排在最后一级。最模糊的
    # 输入落在最后，是「意图识别不如 Claude Code」的结构性原因。这里把顺序做成
    # 可切换的，默认仍是 rules 以保行为不变，shadow 模式用于取证对比。

    def _planner_mode(self, context: Dict) -> str:
        """读取规划器模式：context 优先，其次 model_config，默认 rules。"""
        from .llm_planner import normalize_mode

        ctx_mode = (context or {}).get("planner_mode")
        if ctx_mode:
            return normalize_mode(ctx_mode)
        cfg = getattr(self.orch, "model_config", None) or {}
        if isinstance(cfg, dict) and cfg.get("planner_mode"):
            return normalize_mode(cfg.get("planner_mode"))
        return "rules"

    async def _decompose_tasks(self, goal: GoalAnalysis, user_message: str, context: Dict) -> List[LoopTask]:
        """任务分解入口，按 planner_mode 决定谁先说话。

        rules  —— 六级回退（v7.9 行为，默认）
        llm    —— 模型看能力目录直接规划；失败或输出非法时回落六级回退
        shadow —— 仍返回六级回退的结果，同时算一遍模型计划并记录差异
        """
        mode = self._planner_mode(context)
        if mode == "rules":
            return await self._decompose_tasks_rules(goal, user_message, context)

        from .llm_planner import plan_tasks

        decision = await plan_tasks(self._call_llm_async, user_message, context, goal)

        if mode == "llm":
            if decision.ok:
                _logger.info(f"LLM plan accepted ({len(decision.tasks)} tasks)")
                return decision.tasks
            _logger.info(f"LLM plan unusable ({decision.error}); falling back to rule chain")

        rules_tasks = await self._decompose_tasks_rules(goal, user_message, context)
        if mode == "shadow":
            self._record_planner_shadow(decision, rules_tasks, context)
        return rules_tasks

    def _record_planner_shadow(self, decision: Any, rules_tasks: List[LoopTask], context: Dict) -> None:
        """影子模式：记录模型计划与规则结果的差异，不改执行路径。

        取舍：这里只写 context 与日志，不落盘——避免给生成主链路加 IO。
        需要离线对比时由调用方把 context["planner_shadow"] 带出去即可。
        """
        try:
            llm_intents = [t.intent for t in decision.tasks]
            rules_intents = [t.intent for t in rules_tasks]
            record = {
                "llm_ok": decision.ok,
                "llm_error": decision.error,
                "llm_intents": llm_intents,
                "rules_intents": rules_intents,
                "same": llm_intents == rules_intents,
                "rejected": list(decision.rejected),
            }
            context["planner_shadow"] = record
            _logger.info(
                f"planner_shadow same={record['same']} "
                f"llm={llm_intents} rules={rules_intents} error={decision.error}"
            )
        except Exception as exc:  # noqa: BLE001 - 取证失败不能影响主链路
            _logger.debug(f"planner shadow record failed (non-fatal): {exc}")

    async def _decompose_tasks_rules(self, goal: GoalAnalysis, user_message: str, context: Dict) -> List[LoopTask]:
        """六级回退的任务分解（v7.9 原链，逻辑未改动，仅改名以让出入口名）。"""
        packet = context.get("decision_packet") or {}
        if isinstance(packet, dict) and packet.get("requires_planning"):
            semantic_tasks = await self._plan_semantic_packet(packet, user_message, context)
            if semantic_tasks:
                return semantic_tasks
        packet_tasks = self._tasks_from_decision_packet(packet, user_message)
        if packet_tasks:
            for t in packet_tasks:
                _logger.debug(f"  task [{t.intent}] {t.description} (p={t.priority})")
            return packet_tasks

        decision_tasks = self._tasks_from_intent_decision(context.get("intent_decision") or {}, user_message)
        if decision_tasks:
            for t in decision_tasks:
                _logger.debug(f"  task [{t.intent}] {t.description} (p={t.priority})")
            return decision_tasks

        if goal.goal_type == "manage_chapters":
            return self._fallback_decompose(goal, context, user_message)

        requested_structure = self._requested_structure_intents(user_message)
        if requested_structure and not self._explicit_write_requested(user_message):
            return self._decompose_structure_only(requested_structure)

        system, user, is_regen = self._decompose_llm_prompts(goal, user_message, context)
        if self._llm_fn:
            try:
                data = self._extract_json(await self._call_llm_async(system, user))
                if isinstance(data, list) and data:
                    tasks = self._decompose_parse_llm_tasks(data)
                    self._decompose_expand_llm_writes(tasks, goal, context, is_regen)
                    for t in tasks:
                        _logger.debug(f"  task [{t.intent}] {t.description} (p={t.priority})")
                    return tasks
            except Exception as e:
                _logger.error(f"LLM decompose failed: {e}")

        return self._fallback_decompose(goal, context, user_message)

    @staticmethod
    def _decompose_llm_prompts(goal: GoalAnalysis, user_message: str, context: Dict) -> "tuple[str, str, bool]":
        """Build the (system, user) decomposition prompts; also returns the regeneration flag."""
        subtask_list = "\n".join(f"- {s}" for s in goal.subtasks_needed)

        system = """你是小说创作任务分解专家。将用户目标拆解为具体执行任务序列。

每个任务需指定：
- intent: generate_worldview / generate_roles / generate_timeline / generate_outline / split_outline / write_chapter / check_consistency / rewrite_text
- description: 中文描述
- priority: 数字越小越先执行
- dependencies: 前置任务描述列表（可为空）

**正确写作流程依赖（必须严格遵守）：**
1. generate_outline 依赖角色和世界观（必须先有角色设定和世界观才能生成大纲）
2. generate_outline 必须在 generate_timeline 之前
3. generate_timeline 必须依赖 generate_outline（dependencies 中写明）
4. write_chapter 必须依赖 generate_outline 和 generate_timeline 都完成
5. check_consistency 必须在所有 write_chapter 之后
6. 任务数3-8个，不过度拆分
7. 标注依赖关系
8. **若用户要求"重新生成大纲""重新生成时间线"等，必须添加对应的 generate_outline / generate_timeline 任务，即使当前状态显示已有。若用户只是说"写第X章"（未提"重新"），则已有结构不需重复生成。**"""

        # Detect if user explicitly requested regeneration of existing content
        regen_keywords = ["重新生成", "重新", "重写", "重做", "重构", "重新创作"]
        is_regen = any(kw in user_message or kw in goal.primary_goal for kw in regen_keywords)
        regen_hint = ""
        if is_regen:
            regen_parts = []
            if any(kw in user_message or kw in goal.primary_goal for kw in ["大纲"]):
                regen_parts.append("大纲必须重新生成（添加 generate_outline 任务）")
            if any(kw in user_message or kw in goal.primary_goal for kw in ["时间线"]):
                regen_parts.append("时间线必须重新生成（添加 generate_timeline 任务）")
            if any(kw in user_message or kw in goal.primary_goal for kw in ["角色"]):
                regen_parts.append("角色必须重新生成（添加 generate_roles 任务）")
            if any(kw in user_message or kw in goal.primary_goal for kw in ["世界观", "世界设定"]):
                regen_parts.append("世界观必须重新生成（添加 generate_worldview 任务）")
            if regen_parts:
                regen_hint = "\n**重新生成指令（优先级最高，覆盖常规规则）：**\n" + "\n".join(f"- {p}" for p in regen_parts)

        user = f"""用户目标：{goal.primary_goal}
目标类型：{goal.goal_type}
子任务需求：{subtask_list}
成功标准：{goal.success_criteria}
当前状态：世界观{'有' if _context_has_content(context.get('worldview')) else '无'}，角色{'有' if _context_has_content(context.get('roles')) else '无'}，大纲{'有' if _context_has_content(context.get('outline')) else '无'}，时间线{'有' if _context_has_content(context.get('timeline')) else '无'}，已写{len(context.get('recent_chapters',[]))}章
{regen_hint}
**常规规则：若用户没有要求重新生成，大纲/时间线存在时只创建 write_chapter + check_consistency 任务。**
**注意：大纲→时间线→章节是不可逆的写作流程，请严格按此顺序排列任务并标注依赖。**

返回JSON数组：[{{"intent":"...","description":"...","priority":1,"dependencies":[]}}]"""
        return system, user, is_regen

    @staticmethod
    def _decompose_parse_llm_tasks(data: List[Dict[str, Any]]) -> List[LoopTask]:
        """Build LoopTasks from the LLM array, sort by priority, drop dangling dependencies."""
        tasks = []
        for item in data:
            tasks.append(LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent=item.get("intent", "write_chapter"),
                description=item.get("description", ""),
                priority=item.get("priority", 0),
                dependencies=item.get("dependencies", []),
            ))
        tasks.sort(key=lambda t: t.priority)
        # Validate dependencies: remove refs to non-existent tasks (e.g., data deps like "大纲")
        task_descs = [t.description for t in tasks]
        task_intents = [t.intent for t in tasks]
        for t in tasks:
            valid_deps = []
            for dep in t.dependencies:
                if dep in task_intents or any(dep in desc for desc in task_descs):
                    valid_deps.append(dep)
                else:
                    _logger.info(f"Removing invalid dep '{dep}' from task '{t.description}'")
            t.dependencies = valid_deps
        return tasks

    def _decompose_expand_llm_writes(
        self, tasks: List[LoopTask], goal: GoalAnalysis, context: Dict, is_regen: bool
    ) -> None:
        """Post-process: expand grouped write_chapter tasks into per-chapter tasks (in place)."""
        write_tasks = [t for t in tasks if t.intent == "write_chapter"]
        if not (goal.estimated_chapters > 1 and 0 < len(write_tasks) < goal.estimated_chapters):
            return
        _logger.info(f"Expanding {len(write_tasks)} write tasks -> {goal.estimated_chapters} per-chapter tasks")
        # Remove all grouped write tasks
        for wt in write_tasks:
            tasks.remove(wt)
        # Compute upstream dependencies: write_chapter must wait for
        # generate_outline, generate_timeline, split_outline if present
        upstream_deps = []
        for intent in ("generate_outline", "generate_timeline", "split_outline"):
            if any(t.intent == intent for t in tasks):
                upstream_deps.append(intent)
        # Also inherit deps from the original write task
        upstream_deps.extend(write_tasks[0].dependencies)
        _logger.info(f"write_chapter tasks will depend on: {upstream_deps}")
        # Create per-chapter tasks
        new_writes = []
        for chapter_no in self._target_chapter_numbers_for_goal(
            goal,
            context,
            include_existing=is_regen,
        ):
            new_writes.append(LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent="write_chapter",
                description=f"写第{chapter_no}章（共{goal.estimated_chapters}章）",
                priority=write_tasks[0].priority,
                dependencies=list(upstream_deps),
            ))
        # Insert at beginning (before check_consistency etc.)
        tasks[:0] = new_writes
        # Re-sort by priority
        tasks.sort(key=lambda t: t.priority)

    async def _plan_semantic_packet(
        self,
        packet: Dict[str, Any],
        user_message: str,
        context: Dict[str, Any],
    ) -> List[LoopTask]:
        """Turn an open semantic goal into registered executable capabilities."""
        del context
        contract = packet.get("execution_contract") or {
            "target_assets": list(packet.get("target_assets") or []),
            "constraints": list(packet.get("constraints") or []),
            "forbidden_actions": list(packet.get("forbidden_actions") or []),
            "risk_level": str(packet.get("risk_level") or "low"),
        }
        if self._llm_fn or self._async_llm_fn:
            system = (
                "你是小说创作任务规划器。把开放目标拆成已注册、可执行的最小任务。"
                "不得扩大资产范围，不得降低风险，不得违反 forbidden_actions。只返回 JSON 数组。"
            )
            user = (
                f"用户目标：{user_message}\n"
                f"语义帧：{json.dumps(packet.get('semantic_frame') or packet, ensure_ascii=False, default=str)}\n"
                f"执行契约：{json.dumps(contract, ensure_ascii=False, default=str)}\n"
                "任务字段：intent, description, priority, dependencies。"
            )
            try:
                data = self._extract_json(await self._call_llm_async(system, user))
                tasks = self._semantic_tasks_from_data(data, contract)
                if tasks:
                    return tasks
            except Exception as exc:
                _logger.warning(f"Semantic planning failed, using asset fallback: {exc}")

        return self._semantic_asset_fallback(packet, user_message, contract)

    def _semantic_tasks_from_data(
        self,
        data: Any,
        contract: Dict[str, Any],
    ) -> List[LoopTask]:
        if not isinstance(data, list):
            return []
        tasks: List[LoopTask] = []
        raw_dependencies: Dict[str, List[str]] = {}
        for index, item in enumerate(data):
            if not isinstance(item, dict):
                continue
            intent = str(item.get("intent") or "").strip()
            capability = get_capability(intent)
            if not capability or intent in {"chat", "creative_edit"}:
                continue
            try:
                priority = int(item.get("priority") or index + 1)
            except (TypeError, ValueError):
                priority = index + 1
            task = LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent=intent,
                description=str(item.get("description") or intent),
                priority=priority,
            )
            if self._task_contract_violation(task, contract):
                _logger.warning(f"Skipping contract-violating semantic task: {intent}")
                continue
            dependencies = item.get("dependencies") or []
            raw_dependencies[task.id] = [str(dep) for dep in dependencies if str(dep).strip()]
            tasks.append(task)

        tasks.sort(key=lambda task: task.priority)
        intent_ids = {task.intent: task.id for task in tasks}
        for task in tasks:
            task.dependencies = list(dict.fromkeys(
                intent_ids[dep]
                for dep in raw_dependencies.get(task.id, [])
                if dep in intent_ids and intent_ids[dep] != task.id
            ))
        return tasks

    def _semantic_asset_fallback(
        self,
        packet: Dict[str, Any],
        user_message: str,
        contract: Dict[str, Any],
    ) -> List[LoopTask]:
        fallback_by_asset = {
            "characters": "modify_roles",
            "chapter": "rewrite_text",
            "outline": "generate_outline",
            "timeline": "generate_timeline",
            "canon_os": "update_canon",
            "public_worldview": "generate_worldview",
        }
        assets = list(packet.get("target_assets") or [])
        intent = next((fallback_by_asset[item] for item in assets if item in fallback_by_asset), "")
        if not intent:
            return []
        task = LoopTask(
            id=f"task_{uuid.uuid4().hex[:8]}",
            intent=intent,
            description=user_message,
            priority=1,
            max_retries=0,
        )
        return [] if self._task_contract_violation(task, contract) else [task]

    def _tasks_from_decision_packet(self, packet: Dict[str, Any], user_message: str) -> List[LoopTask]:
        if not isinstance(packet, dict) or packet.get("requires_clarification"):
            return []
        primary = str(packet.get("primary_intent") or "").strip()
        if not primary or primary == "chat":
            return []
        if "readonly_analysis" in (packet.get("constraints") or []) or "no_modify_assets" in (packet.get("forbidden_actions") or []):
            if primary in {"check_consistency", "analyze_chapter", "summarize_chapter"}:
                return [LoopTask(
                    id=f"task_{uuid.uuid4().hex[:8]}",
                    intent=primary,
                    description=self._description_for_intent(primary),
                    priority=1,
                )]
            return []
        execution_steps = packet.get("execution_steps")
        if isinstance(execution_steps, list) and execution_steps:
            step_tasks = self._tasks_from_intent_decision(
                {"steps": execution_steps},
                user_message,
            )
            if step_tasks:
                return step_tasks
        if primary in {
            "update_canon",
            "generate_worldview",
            "generate_roles",
            "generate_outline",
            "generate_timeline",
            "split_outline",
            "check_consistency",
            "summarize_chapter",
            "analyze_chapter",
            "rewrite_text",
        }:
            return [LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent=primary,
                description=self._description_for_intent(primary) or user_message,
                priority=1,
            )]
        return []

    def _tasks_from_intent_decision(self, decision: Dict[str, Any], user_message: str) -> List[LoopTask]:
        steps = decision.get("steps") if isinstance(decision, dict) else None
        if not isinstance(steps, list) or not steps:
            return []

        tasks: List[LoopTask] = []
        intent_to_id: Dict[str, str] = {}
        for index, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                continue
            intent = str(step.get("intent") or "")
            if not intent:
                continue
            task_id = f"task_{uuid.uuid4().hex[:8]}"
            depends_on = [
                intent_to_id[dep] for dep in step.get("depends_on", [])
                if dep in intent_to_id
            ]
            description = str(step.get("description") or self._description_for_intent(intent) or user_message)
            tasks.append(LoopTask(
                id=task_id,
                intent=intent,
                description=description,
                priority=index,
                dependencies=depends_on,
            ))
            intent_to_id[intent] = task_id
        return tasks

    def _description_for_intent(self, intent: str) -> str:
        return {
            "update_canon": "补充隐藏世界观",
            "generate_worldview": "生成世界观",
            "generate_roles": "生成角色设定",
            "generate_outline": "生成故事大纲",
            "generate_timeline": "生成时间线",
            "write_chapter": "写章节",
            "delete_chapter": "删除章节",
            "check_consistency": "检查一致性",
        }.get(intent, intent)

    def _decompose_structure_only(self, intents: List[str]) -> List[LoopTask]:
        """Create only the structure tasks explicitly requested by the user."""
        description_map = {
            "update_canon": "补充隐藏世界观",
            "generate_worldview": "生成世界观",
            "generate_roles": "生成角色设定",
            "generate_timeline": "生成时间线",
            "generate_outline": "生成故事大纲",
            "split_outline": "拆分大纲",
        }
        tasks: List[LoopTask] = []
        seen = set()
        for priority, intent in enumerate(intents, start=1):
            if intent in seen:
                continue
            seen.add(intent)
            dependencies: List[str] = []
            if intent == "generate_timeline" and "generate_outline" in seen:
                dependencies.append("generate_outline")
            tasks.append(LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent=intent,
                description=description_map.get(intent, intent),
                priority=priority,
                dependencies=dependencies,
            ))
        for t in tasks:
            _logger.debug(f"  task [{t.intent}] {t.description} (p={t.priority})")
        return tasks

    def _target_chapter_numbers(
        self,
        context: Dict,
        target_count: int,
        include_existing: bool = False,
    ) -> List[int]:
        """Return chapter numbers to write, preferring real order gaps."""
        target_count = int(target_count or 0)
        if target_count <= 0:
            return []
        all_numbers = list(range(1, target_count + 1))
        if include_existing:
            return all_numbers
        written = self._written_chapter_orders(context)
        if not written:
            return all_numbers
        return [number for number in all_numbers if number not in written]

    def _target_chapter_numbers_for_goal(
        self,
        goal: GoalAnalysis,
        context: Dict,
        include_existing: bool = False,
    ) -> List[int]:
        if goal.target_chapter_start > 0 and goal.target_chapter_end >= goal.target_chapter_start:
            return list(range(goal.target_chapter_start, goal.target_chapter_end + 1))
        return self._target_chapter_numbers(context, goal.estimated_chapters, include_existing=include_existing)

    def _written_chapter_orders(self, context: Dict) -> set:
        """Read actual chapter order numbers from current context."""
        chapters = context.get("chapters")
        if isinstance(chapters, list) and chapters:
            return {
                order for idx, chapter in enumerate(chapters)
                if (order := chapter_order_from_data(chapter, idx + 1)) > 0
            }

        # recent_chapters may be a full chapter list in tests or a small UI cache.
        # Only use it when chapters is absent, so it cannot hide real gaps.
        recent = context.get("recent_chapters")
        if isinstance(recent, list):
            return {
                order for idx, chapter in enumerate(recent)
                if (order := chapter_order_from_data(chapter, idx + 1)) > 0
            }
        return set()

    def _fallback_decompose(self, goal: GoalAnalysis, context: Dict, user_message: str = "") -> List[LoopTask]:
        """Improved fallback task decomposition with correct writing flow."""
        tasks, next_priority, is_regenerate = self._fallback_tasks_from_subtasks(goal, context, user_message)
        self._fallback_expand_grouped_writes(tasks, goal, context, is_regenerate)
        self._fallback_prepend_prerequisites(tasks, context, user_message)
        # Re-index priorities after insertions
        for i, t in enumerate(tasks):
            t.priority = i
        self._fallback_enforce_dependency_chain(tasks, next_priority)
        return tasks

    @staticmethod
    def _fallback_tasks_from_subtasks(
        goal: GoalAnalysis, context: Dict, user_message: str
    ) -> "tuple[List[LoopTask], int, bool]":
        """Map each subtask to an intent by keyword; skip assets that already exist."""
        tasks: List[LoopTask] = []
        priority = 1
        # Check if the original user message requests regeneration
        is_regenerate = any(kw in (user_message + goal.primary_goal) for kw in ["重新", "重写", "重新生成"])
        for subtask in goal.subtasks_needed:
            intent = "delete_chapter" if goal.goal_type == "manage_chapters" else "write_chapter"
            for kw, mapped in _FALLBACK_INTENT_KEYWORDS:
                if kw in subtask:
                    intent = mapped
                    break
            # Skip already-existing content unless user explicitly requests regeneration of this item
            existing_key = _FALLBACK_SKIP_MAP.get(intent)
            if existing_key and _context_has_content(context.get(existing_key)) and goal.goal_type != "create_world" and not is_regenerate:
                continue
            tasks.append(LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent=intent,
                description=subtask,
                priority=priority,
            ))
            priority += 1
        return tasks, priority, is_regenerate

    def _fallback_expand_grouped_writes(
        self, tasks: List[LoopTask], goal: GoalAnalysis, context: Dict, is_regenerate: bool
    ) -> None:
        """Expand grouped write_chapter tasks into per-chapter tasks (in place)."""
        write_tasks = [t for t in tasks if t.intent == "write_chapter"]
        if not (goal.estimated_chapters > 1 and 0 < len(write_tasks) < goal.estimated_chapters):
            return
        for wt in write_tasks:
            tasks.remove(wt)
        new_writes = []
        for chapter_no in self._target_chapter_numbers_for_goal(
            goal,
            context,
            include_existing=is_regenerate,
        ):
            new_writes.append(LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent="write_chapter",
                description=f"写第{chapter_no}章（共{goal.estimated_chapters}章）",
                priority=write_tasks[0].priority,
            ))
        tasks[:0] = new_writes
        tasks.sort(key=lambda t: t.priority)

    @staticmethod
    def _fallback_prepend_prerequisites(tasks: List[LoopTask], context: Dict, user_message: str) -> None:
        """Auto-prepend missing prerequisites based on the dependency chain (in place)."""
        has_outline = any(t.intent == "generate_outline" for t in tasks)
        has_timeline = any(t.intent == "generate_timeline" for t in tasks)
        has_write = any(t.intent == "write_chapter" for t in tasks)
        has_roles = any(t.intent == "generate_roles" for t in tasks) or _context_has_content(context.get("roles"))
        has_worldview = any(t.intent == "generate_worldview" for t in tasks) or _context_has_content(context.get("worldview"))

        # If outline is needed but roles/worldview missing, prepend them
        if has_outline:
            if not has_roles:
                tasks.insert(0, LoopTask(
                    id=f"task_{uuid.uuid4().hex[:8]}",
                    intent="generate_roles",
                    description="生成角色设定（大纲的前置依赖）",
                    priority=0,
                ))
            if not has_worldview:
                tasks.insert(0, LoopTask(
                    id=f"task_{uuid.uuid4().hex[:8]}",
                    intent="generate_worldview",
                    description="生成世界观设定（大纲的前置依赖）",
                    priority=0,
                ))

        # If write is needed but outline/timeline missing, prepend them
        # Skip auto-prepend for regeneration: 重新生成卷/章节 ≠ 首次创建结构
        is_volume_regeneration = any(kw in user_message for kw in ["重新", "重写", "重新生成"]) and any(kw in user_message for kw in ["卷", "章"])
        if has_write and not is_volume_regeneration:
            if not has_outline and not _context_has_content(context.get("outline")):
                tasks.insert(0, LoopTask(
                    id=f"task_{uuid.uuid4().hex[:8]}",
                    intent="generate_outline",
                    description="生成大纲（章节的前置依赖）",
                    priority=max(0, min((t.priority for t in tasks), default=0) - 1),
                ))
                has_outline = True
            if not has_timeline and not _context_has_content(context.get("timeline")):
                tasks.insert(0, LoopTask(
                    id=f"task_{uuid.uuid4().hex[:8]}",
                    intent="generate_timeline",
                    description="生成时间线（章节的前置依赖）",
                    priority=max(0, min((t.priority for t in tasks), default=0) - 1),
                ))

    @staticmethod
    def _fallback_enforce_dependency_chain(tasks: List[LoopTask], check_priority: int) -> None:
        """Enforce roles+worldview → outline → timeline → write → check; auto-add the check task."""
        world_tasks = [t for t in tasks if t.intent in ("generate_worldview", "generate_roles")]
        outline_tasks = [t for t in tasks if t.intent == "generate_outline"]
        timeline_tasks = [t for t in tasks if t.intent == "generate_timeline"]
        write_tasks = [t for t in tasks if t.intent == "write_chapter"]
        check_tasks = [t for t in tasks if t.intent == "check_consistency"]

        world_ids = [t.id for t in world_tasks]
        outline_ids = [t.id for t in outline_tasks]
        timeline_ids = [t.id for t in timeline_tasks]

        # Outline depends on worldview + roles
        for t in outline_tasks:
            if world_ids:
                t.dependencies = world_ids[:]
                t.priority = max(t.priority, max((x.priority for x in world_tasks), default=0) + 1)

        # Timeline depends on outline
        for t in timeline_tasks:
            if outline_ids:
                t.dependencies = outline_ids[:]
                t.priority = max(t.priority, max((x.priority for x in outline_tasks), default=0) + 1)

        # Write depends on outline + timeline
        all_deps = outline_ids + timeline_ids
        for t in write_tasks:
            if all_deps:
                t.dependencies = list(set(all_deps))
                t.priority = max(t.priority, max((x.priority for x in outline_tasks + timeline_tasks), default=0) + 1)

        # Check depends on all writes
        for t in check_tasks:
            write_ids = [wt.id for wt in write_tasks]
            if write_ids:
                t.dependencies = write_ids[:]
                t.priority = max(t.priority, max((x.priority for x in write_tasks), default=0) + 1)

        # Auto-add consistency check after writing
        if write_tasks and not check_tasks:
            write_ids = [t.id for t in write_tasks]
            tasks.append(LoopTask(
                id=f"task_{uuid.uuid4().hex[:8]}",
                intent="check_consistency",
                description="检查新写内容的角色、世界观、时间线一致性",
                priority=check_priority,
                dependencies=write_ids,
            ))

    # ================================================================
    # Phase 3: Execution
    # ================================================================
