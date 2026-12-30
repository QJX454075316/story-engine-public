"""F8: 角色库孤儿 GC（归档不物理删除）。

test11 根因6：自动创建的角色落库后从不反哺 prompt，74 角色 58 孤儿。
"从未在任何章节正文出现"的自动角色（带 tier/role_tag/first_chapter/
origin 标记，区别于人工/初始生成的完整主创卡）归档为 archived_orphan。

审读用的"正文出现检测"逻辑（名字是否出现在全书正文）在此复用。
默认 dry_run 只报告不写盘。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

# 自动角色标记字段：人工主创卡（characters.json 初始生成）没有这些字段
_AUTO_MARKERS = ("tier", "role_tag", "first_chapter", "origin")


def _is_auto_character(char: Dict[str, Any]) -> bool:
    if str(char.get("id") or "").startswith("npc_"):
        return True
    return any(char.get(marker) for marker in _AUTO_MARKERS)


def scan_orphans(
    characters: Dict[str, Any],
    chapters: List[Dict[str, Any]],
    current_chapter: int = 0,
    min_age_chapters: int = 5,
) -> Dict[str, Any]:
    """扫描孤儿角色。返回 {"orphans", "auto_orphans", "total"}。

    auto_orphans 额外满足：自动角色标记 + 创建后已过 min_age_chapters
    （无创建章号信息时视为够老）。
    """
    all_text = "".join(
        str(ch.get("content") or "")
        for ch in (chapters or [])
        if isinstance(ch, dict)
    )
    orphans: List[Dict[str, Any]] = []
    auto_orphans: List[Dict[str, Any]] = []
    for key, char in (characters or {}).items():
        if not isinstance(char, dict):
            continue
        name = str(char.get("name") or "").strip()
        if not name or name in all_text:
            continue
        if str(char.get("status") or "").startswith("archived"):
            continue
        entry = {
            "key": key,
            "name": name,
            "identity": char.get("identity") or char.get("role_tag") or "",
            "auto": _is_auto_character(char),
        }
        orphans.append(entry)
        if not entry["auto"]:
            continue
        try:
            first_chapter = int(char.get("first_chapter") or 0)
        except (TypeError, ValueError):
            first_chapter = 0
        if (
            first_chapter > 0
            and current_chapter > 0
            and current_chapter - first_chapter < min_age_chapters
        ):
            continue
        auto_orphans.append(entry)
    return {
        "total": len(characters or {}),
        "orphans": orphans,
        "auto_orphans": auto_orphans,
    }


def archive_orphans(
    work_path: str,
    dry_run: bool = True,
    min_age_chapters: int = 5,
) -> Dict[str, Any]:
    """对作品目录跑孤儿 GC；dry_run=True 只报告，False 时归档写盘。"""
    work = Path(str(work_path)).expanduser().resolve()
    characters_path = work / "characters.json"
    try:
        characters = json.loads(characters_path.read_text(encoding="utf-8"))
    except Exception:
        characters = {}
    if not isinstance(characters, dict):
        characters = {}

    chapters: List[Dict[str, Any]] = []
    chapters_dir = work / "chapters"
    current_chapter = 0
    if chapters_dir.exists():
        for file_path in chapters_dir.glob("*.json"):
            try:
                data = json.loads(file_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(data, dict):
                chapters.append(data)
                try:
                    current_chapter = max(current_chapter, int(data.get("order") or 0))
                except (TypeError, ValueError):
                    pass

    report = scan_orphans(
        characters, chapters,
        current_chapter=current_chapter,
        min_age_chapters=min_age_chapters,
    )
    report["dry_run"] = dry_run
    report["archived_count"] = 0
    if dry_run or not report["auto_orphans"]:
        return report

    from datetime import datetime

    for entry in report["auto_orphans"]:
        char = characters.get(entry["key"])
        if isinstance(char, dict):
            char["status"] = "archived_orphan"
            char["archived_at"] = datetime.now().isoformat(timespec="seconds")
            report["archived_count"] += 1

    tmp_path = characters_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(characters, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp_path.replace(characters_path)
    return report
