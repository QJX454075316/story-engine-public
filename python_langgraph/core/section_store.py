"""Section-to-file persistence service（v7.8 P3：从 SectionPersistenceMixin 迁出）。

职责：把 V1 管线各任务的产出（roles / worldview / timeline / outline /
chapters）解析后写入工作区 JSON 文件并同步到 WorldStateDB。

约定：
- 持有 orchestrator 引用，仅访问 orch.work_id / orch.world_state_db /
  orch._emit_progress_soon（惰性组件经 P2 注册表解析）。
- 章节文件索引 helper 与 repositories/chapter_repository.ChapterRepository
  的实现逐行一致，这里直接复用该类方法，避免第三份拷贝。
- "chapters" 分支是 V1 管线的遗留持久化路径（非原子写、无 work_write_lock、
  volume 固定"第一卷"），与 ChapterRepository.save_generated_chapter（原子写
  + 写锁，chapter_pipeline 使用）行为有差异——合并前需先对齐语义，当前保持原样。
"""

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.chapter_number import parse_chapter_number  # noqa: F401  (兼容旧引用)
from ..core.json_utils import loads_with_repair
from ..core.logger import get_logger as _get_logger
from ..repositories.chapter_repository import ChapterRepository

_logger = _get_logger("orchestrator")


def _loads_lenient(text: str) -> Any:
    """json.loads with unescaped-quote repair; raises ValueError when unparseable.

    LLM 产出的 JSON 字符串值里偶发未转义英文引号；直接 json.loads 会把
    整段结果打成 {"raw": ...} 兜底，下游丢失结构。
    """
    value = loads_with_repair(text)
    if value is None:
        raise ValueError("JSON unparseable after quote repair")
    return value


class SectionStore:
    """Section → workspace 文件 + WorldStateDB 持久化。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def get_section_for_task(self, task_name: str) -> Optional[str]:
        """获取任务对应的区域名称"""
        task_to_section = {
            # 英文任务名
            "generate_worldview": "worldview",
            "generate_roles": "roles",
            "generate_timeline": "timeline",
            "generate_outline": "outline",
            "split_outline": "outline",
            "modify_roles": "roles",
            "write_chapter": "chapters",
            # 中文任务名（LLM 规划可能返回中文）
            "生成世界观": "worldview",
            "完善世界观": "worldview",
            "生成角色": "roles",
            "完善角色设定": "roles",
            "生成时间线": "timeline",
            "生成大纲": "outline",
            "生成完整故事大纲": "outline",
            "拆分大纲": "outline",
            "拆分大纲为章节": "outline",
            "撰写第一章正文": "chapters",
            "写章节": "chapters",
            "写第一章": "chapters",
        }
        return task_to_section.get(task_name)

    # 大纲区域中属于「增量拆章」的任务：这些总是把新内容按章号合并进旧大纲。
    OUTLINE_MERGE_TASKS = {"split_outline", "拆分大纲", "拆分大纲为章节"}

    # 卷级重生成信号：原文出现「第X卷 / 本卷 / 这卷 / 上下卷 / volume N」时，
    # 视为只重生成某一卷 → 按章号合并覆盖，保留其它卷；否则整本重生成 → 覆盖。
    VOLUME_SCOPE_RE = re.compile(
        r"第\s*[0-9一二两三四五六七八九十百千]+\s*卷"
        r"|[本这上中下]\s*卷"
        r"|卷\s*[0-9一二两三四五六七八九十]+"
        r"|volume\s*\d+",
        re.IGNORECASE,
    )

    @classmethod
    def is_volume_scoped_request(cls, user_text: Optional[str]) -> bool:
        """判断用户请求是否只针对某一卷（卷级重生成）。"""
        if not user_text:
            return False
        return bool(cls.VOLUME_SCOPE_RE.search(str(user_text)))

    def save_section_to_file(
        self,
        work_path: str,
        section_name: str,
        content: str,
        extra_data: Optional[Dict[str, Any]] = None,
        task_name: Optional[str] = None,
        user_text: Optional[str] = None,
    ) -> None:
        """保存区域内容到文件，同时写入 SQLite

        Args:
            work_path: 作品文件夹路径
            section_name: 区域名称
            content: 内容字符串
            extra_data: 额外数据（如章节的 summary）
            task_name: 触发本次保存的任务名。拆分大纲类任务总是合并。
            user_text: 用户原始请求。大纲区域据此区分「整本重生成」(覆盖) 与
                「卷级重生成」(按章号合并，保留其它卷)。默认视为整本 → 覆盖。
        """
        work_dir = Path(work_path)
        extra_data = extra_data or {}

        # 尝试从 markdown 代码块中提取 JSON
        def extract_json(content: str) -> str:
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', content)
            if json_match:
                return json_match.group(1).strip()
            json_match = re.search(r'```\s*([\s\S]*?)\s*```', content)
            if json_match:
                return json_match.group(1).strip()
            return content.strip()

        clean_content = extract_json(content)
        db = self.orch.world_state_db  # SQLite primary storage

        if section_name == "roles":
            file_path = work_dir / "characters.json"
            data = {}
            characters_list = []
            try:
                if clean_content.startswith("["):
                    characters_list = _loads_lenient(clean_content)
                    for char in characters_list:
                        char_id = char.get("id") or f"char_{uuid.uuid4().hex[:8]}"
                        data[char_id] = char
                elif clean_content.startswith("{"):
                    data = _loads_lenient(clean_content)
                    characters_list = list(data.values()) if data else []
                else:
                    data = {"raw": clean_content}
            except Exception as e:
                _logger.error(f"Failed to parse roles JSON: {e}")
                data = {"raw": clean_content}
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            # SQLite: persist each character profile
            for char in characters_list:
                char_name = char.get("name") or char.get("id", "unknown")
                try:
                    db.save_character_profile(self.orch.work_id, char_name, char)
                except Exception as e:
                    _logger.error(f"DB save character error: {e}")
            _logger.info(f"Saved roles to {file_path} + SQLite")

        elif section_name == "worldview":
            file_path = work_dir / "worldviews.json"
            worldview_data = {}
            try:
                if clean_content.startswith("{"):
                    worldview_data = _loads_lenient(clean_content)
                    wv_id = worldview_data.get("id") or f"worldview_{uuid.uuid4().hex[:8]}"
                    data = {wv_id: worldview_data}
                elif clean_content.startswith("["):
                    worldview_list = _loads_lenient(clean_content)
                    data = {}
                    for wv in worldview_list:
                        wv_id = wv.get("id") or f"worldview_{uuid.uuid4().hex[:8]}"
                        data[wv_id] = wv
                        if not worldview_data:
                            worldview_data = wv
                else:
                    data = {"raw": clean_content}
                    worldview_data = {"raw": clean_content}
            except Exception as e:
                _logger.error(f"Failed to parse worldview JSON: {e}")
                data = {"raw": clean_content}
                worldview_data = {"raw": clean_content}
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            # SQLite: persist worldview
            try:
                db.save_worldview(self.orch.work_id, worldview_data)
            except Exception as e:
                _logger.error(f"DB save worldview error: {e}")
            _logger.info(f"Saved worldview to {file_path} + SQLite")

        elif section_name == "timeline":
            file_path = work_dir / "timelines.json"
            timeline_data = {}
            try:
                if clean_content.startswith("{"):
                    timeline_data = _loads_lenient(clean_content)
                    tl_id = timeline_data.get("id") or f"timeline_{uuid.uuid4().hex[:8]}"
                    data = {tl_id: timeline_data}
                elif clean_content.startswith("["):
                    timeline_list = _loads_lenient(clean_content)
                    data = {}
                    for tl in timeline_list:
                        tl_id = tl.get("id") or f"timeline_{uuid.uuid4().hex[:8]}"
                        data[tl_id] = tl
                        if not timeline_data:
                            timeline_data = tl
                else:
                    data = {"raw": clean_content}
                    timeline_data = {"raw": clean_content}
            except Exception as e:
                _logger.error(f"Failed to parse timeline JSON: {e}")
                data = {"raw": clean_content}
                timeline_data = {"raw": clean_content}
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            # SQLite: persist timeline
            try:
                db.save_timeline(self.orch.work_id, timeline_data)
            except Exception as e:
                _logger.error(f"DB save timeline error: {e}")
            _logger.info(f"Saved timeline to {file_path} + SQLite")

        elif section_name == "outline":
            from ..outline_model import OutlineDoc, parse_volume_index

            file_path = work_dir / "outline.json"
            # 解析 LLM 产出为原始结构：裸 list / {items} / {volumes}
            incoming_raw: Optional[Any] = None
            try:
                if clean_content.startswith("["):
                    incoming_raw = {"items": _loads_lenient(clean_content)}
                elif clean_content.startswith("{"):
                    incoming_raw = _loads_lenient(clean_content)
            except Exception as e:
                _logger.error(f"Failed to parse outline JSON: {e}")
                incoming_raw = None

            if not isinstance(incoming_raw, dict):
                # 非结构化产出：保底写 raw，不进 OutlineDoc（保持旧兜底行为）
                outline_data = {"raw": clean_content}
                with open(file_path, "w", encoding="utf-8") as f:
                    json.dump(outline_data, f, ensure_ascii=False, indent=2)
            else:
                incoming_doc = OutlineDoc.from_raw(incoming_raw)
                # 拆分大纲，或卷级重生成（原文点名某一卷）→ 合并进旧大纲；
                # 整本重生成 → 直接覆盖。
                is_split = task_name in self.OUTLINE_MERGE_TASKS
                is_volume = self.is_volume_scoped_request(user_text)
                if is_split or is_volume:
                    doc = OutlineDoc.load(file_path)
                    # 卷级：区间替换目标卷；拆章/无法定位卷号：按章号合并覆盖
                    vol_idx = parse_volume_index(user_text) if is_volume else 0
                    doc.merge_chapters(
                        incoming_doc.iter_chapters(),
                        volume_index=vol_idx or None,
                    )
                    if incoming_doc.arc_overview:
                        doc.arc_overview = incoming_doc.arc_overview
                    if incoming_doc.total_chapters_hint:
                        doc.total_chapters_hint = incoming_doc.total_chapters_hint
                else:
                    doc = incoming_doc
                doc.save(file_path)
                outline_data = doc.to_dict()
                # spec §2：大纲落盘 → 收编结构化字段中的未注册角色（非致命）
                try:
                    from ..character.outline_enroll import enroll_outline_characters
                    enrolled = enroll_outline_characters(str(work_dir), self.orch.work_id, db, doc)
                    if enrolled["enrolled"]:
                        emit_soon = getattr(self.orch, "_emit_progress_soon", None)
                        if callable(emit_soon):
                            emit_soon({
                                "type": "character_update", "action": "outline_enrolled",
                                "names": enrolled["enrolled"],
                                "message": f"大纲新增角色已收编：{'、'.join(enrolled['enrolled'])}",
                            })
                except Exception as e:
                    _logger.warning(f"大纲角色收编失败（非致命）: {e}")
            # SQLite: persist outline
            try:
                db.save_outline(self.orch.work_id, outline_data)
            except Exception as e:
                _logger.error(f"DB save outline error: {e}")
            _logger.info(f"Saved outline to {file_path} + SQLite")

        elif section_name == "chapters":
            chapters_dir = work_dir / "chapters"
            chapters_dir.mkdir(parents=True, exist_ok=True)

            existing_chapters = ChapterRepository._load_chapter_file_index(chapters_dir)
            requested_order = ChapterRepository._parse_chapter_order(
                extra_data.get("chapter_id") or extra_data.get("chapter_order") or extra_data.get("order")
            )
            chapter_order = requested_order or ChapterRepository._next_available_chapter_order(existing_chapters)
            existing = next(
                (item for item in existing_chapters if item.get("order") == chapter_order),
                None,
            )
            chapter_id = (
                (existing.get("data") or {}).get("id")
                if existing else ""
            ) or f"chapter_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}"
            existing_data = (existing.get("data") or {}) if existing else {}
            chapter_title = extra_data.get("chapter_title") or existing_data.get("title") or ""
            chapter_title = chapter_title or f"第{chapter_order}章"
            chapter_content = clean_content

            try:
                if clean_content.startswith("{"):
                    ch_data = _loads_lenient(clean_content)
                    chapter_title = ch_data.get("title", chapter_title)
                    chapter_content = ch_data.get("content", clean_content)
                elif clean_content.startswith("["):
                    ch_list = _loads_lenient(clean_content)
                    if ch_list:
                        ch_data = ch_list[0] if isinstance(ch_list[0], dict) else {"content": str(ch_list[0])}
                        chapter_title = ch_data.get("title", chapter_title)
                        chapter_content = ch_data.get("content", clean_content)
            except Exception as e:
                _logger.error(f"Failed to parse chapter JSON: {e}")

            if requested_order and ChapterRepository._parse_chapter_order(chapter_title) not in (0, chapter_order):
                chapter_title = ChapterRepository._normalize_chapter_title_order(chapter_title, chapter_order)

            try:
                from ..core.storage import chapter_content_with_title
                chapter_content = chapter_content_with_title(chapter_title, chapter_content)
            except Exception:
                if chapter_title and chapter_content:
                    first_line = str(chapter_content).lstrip().splitlines()[0].strip().lstrip("#").strip()
                    if first_line != chapter_title:
                        chapter_content = f"{chapter_title}\n\n{chapter_content}"

            chapter_file = existing.get("path") if existing else chapters_dir / f"{chapter_id}.json"
            chapter_summary = extra_data.get("summary", "")
            if not chapter_summary:
                if clean_content.startswith("{"):
                    try:
                        ch_data = _loads_lenient(clean_content)
                        chapter_summary = ch_data.get("summary", "")
                    except:
                        pass
            chapter_data = {
                "id": chapter_id,
                "title": chapter_title,
                "content": chapter_content,
                "summary": chapter_summary,
                "volume": "第一卷",
                "order": chapter_order,
                "outline_item_index": extra_data.get("_outline_item_index", -1),
                "timeline_event_ids": extra_data.get("_timeline_event_ids", []),
                "createdAt": datetime.now().isoformat(),
                "updatedAt": datetime.now().isoformat(),
            }
            if existing:
                chapter_data["createdAt"] = (existing.get("data") or {}).get("createdAt") or chapter_data["createdAt"]
            with open(chapter_file, "w", encoding="utf-8") as f:
                json.dump(chapter_data, f, ensure_ascii=False, indent=2)
            # SQLite: record chapter
            try:
                db.upsert_chapter_record(
                    work_id=self.orch.work_id,
                    title=chapter_title,
                    summary=chapter_summary,
                    content_preview=chapter_content[:500] if chapter_content else "",
                    word_count=len(chapter_content) if chapter_content else 0,
                    chapter_order=chapter_order,
                )
            except Exception as e:
                _logger.error(f"DB record chapter error: {e}")
            _logger.info(f"Saved chapter to {chapter_file} + SQLite")
