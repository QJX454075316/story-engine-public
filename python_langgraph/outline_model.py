"""Outline data model — volume-first, chapter-second.

Canonical read/write entry point for ``outline.json``. Understands both the
new nested schema (``volumes -> chapters``) and the legacy flat schema
(``items``), migrating the latter on load. Chapter order is a book-global
integer; volume index is an integer key. Normalisation guarantees clean
integer keys on save regardless of how messy the incoming (LLM) data is.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .core.logger import get_logger as _get_logger

_logger = _get_logger("outline_model")

SCHEMA_VERSION = 2

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}

_CHAPTER_PREFIX_RE = re.compile(r"^\s*第\s*[0-9零一二两三四五六七八九十百千]+\s*章\s*")
_CHAPTER_ARABIC_RE = re.compile(r"第\s*(\d+)\s*章")
_CHAPTER_CN_RE = re.compile(r"第\s*([零一二两三四五六七八九十百千]+)\s*章")
_VOLUME_ARABIC_RE = re.compile(r"第\s*(\d+)\s*卷")
_VOLUME_CN_RE = re.compile(r"第\s*([零一二两三四五六七八九十百千]+)\s*卷")
_VOLUME_PREFIX_RE = re.compile(r"^\s*第\s*[0-9零一二两三四五六七八九十百千]+\s*卷\s*[：:]*\s*")


def _cn_to_int(text: str) -> int:
    """中文数字（二十一/一百零五）转 int，失败返回 0。支持到万。"""
    text = (text or "").strip()
    if not text:
        return 0
    total = 0
    num = 0
    for ch in text:
        if ch in _CN_DIGITS:
            num = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            total += (num or 1) * _CN_UNITS[ch]
            num = 0
        elif ch == "万":
            total = (total + num) * 10000
            num = 0
        else:
            return 0
    return total + num


def _safe_int(value: Any) -> int:
    try:
        if value in (None, ""):
            return 0
        if isinstance(value, (int, float)):
            return int(value)
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        m = re.search(r"\d+", text)
        return int(m.group(0)) if m else 0
    except Exception:
        return 0


def parse_chapter_order(item: Dict[str, Any]) -> int:
    """从一条大纲 item 推断全书章号（整数）；无法推断返回 0。"""
    for key in ("order", "chapter", "chapter_id", "index"):
        parsed = _safe_int(item.get(key))
        if parsed > 0:
            return parsed
    title = str(item.get("title") or item.get("name") or "")
    m = _CHAPTER_ARABIC_RE.search(title)
    if m:
        return int(m.group(1))
    m = _CHAPTER_CN_RE.search(title)
    if m:
        return _cn_to_int(m.group(1))
    return 0


def parse_volume_index(text: Any) -> int:
    """从卷文本/字段推断卷号（整数）；无法推断返回 0。"""
    if isinstance(text, (int, float)):
        return int(text)
    s = str(text or "")
    m = _VOLUME_ARABIC_RE.search(s)
    if m:
        return int(m.group(1))
    m = _VOLUME_CN_RE.search(s)
    if m:
        return _cn_to_int(m.group(1))
    return 0


def flatten_outline_items(data: Any) -> List[Dict[str, Any]]:
    """从任意大纲结构抽出章节 dict 列表（不做归一化）。

    认三种形态：v2 嵌套（``volumes[].chapters``，跨卷按出现顺序展开）、旧扁平
    （``items``/``chapters``）、裸 list。供只读消费者按位置/章号取用，保留原始
    item dict 内容。无法识别返回空列表。
    """
    if isinstance(data, list):
        return [it for it in data if isinstance(it, dict)]
    if isinstance(data, dict):
        vols = data.get("volumes")
        if isinstance(vols, list) and vols:
            flat: List[Dict[str, Any]] = []
            for v in vols:
                if isinstance(v, dict):
                    flat.extend(c for c in (v.get("chapters") or []) if isinstance(c, dict))
            return flat
        items = data.get("items") or data.get("chapters") or []
        return [it for it in items if isinstance(it, dict)] if isinstance(items, list) else []
    return []


def _strip_chapter_prefix(title: str) -> str:
    return _CHAPTER_PREFIX_RE.sub("", str(title or "")).strip()


def _volume_title_from_text(text: str) -> str:
    return _VOLUME_PREFIX_RE.sub("", str(text or "")).strip()


@dataclass
class OutlineChapter:
    order: int
    title: str = ""
    summary: str = ""
    key_events: List[Any] = field(default_factory=list)
    characters_involved: List[Any] = field(default_factory=list)
    public_goal: str = ""
    allowed_reveal: List[Any] = field(default_factory=list)
    forbidden_reveal: List[Any] = field(default_factory=list)
    hook: str = ""

    @classmethod
    def from_dict(cls, data: Dict[str, Any], fallback_order: int = 0) -> "OutlineChapter":
        order = parse_chapter_order(data) or fallback_order
        return cls(
            order=order,
            title=_strip_chapter_prefix(data.get("title") or data.get("name") or ""),
            summary=str(data.get("summary") or ""),
            key_events=list(data.get("key_events") or []),
            characters_involved=list(data.get("characters_involved") or []),
            public_goal=str(data.get("public_goal") or ""),
            allowed_reveal=list(data.get("allowed_reveal") or []),
            forbidden_reveal=list(data.get("forbidden_reveal") or []),
            hook=str(data.get("hook") or ""),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "order": self.order,
            "title": self.title,
            "summary": self.summary,
            "key_events": self.key_events,
            "characters_involved": self.characters_involved,
            "public_goal": self.public_goal,
            "allowed_reveal": self.allowed_reveal,
            "forbidden_reveal": self.forbidden_reveal,
            "hook": self.hook,
        }


@dataclass
class OutlineVolume:
    index: int
    title: str = ""
    summary: str = ""
    chapters: List[OutlineChapter] = field(default_factory=list)

    def chapter_range(self) -> List[int]:
        orders = [c.order for c in self.chapters if c.order > 0]
        return [min(orders), max(orders)] if orders else [0, 0]

    def to_dict(self) -> Dict[str, Any]:
        chapters = sorted(self.chapters, key=lambda c: c.order)
        orders = [c.order for c in chapters if c.order > 0]
        return {
            "index": self.index,
            "title": self.title,
            "summary": self.summary,
            "chapter_range": [min(orders), max(orders)] if orders else [0, 0],
            "chapters": [c.to_dict() for c in chapters],
        }


@dataclass
class OutlineDoc:
    schema_version: int = SCHEMA_VERSION
    arc_overview: str = ""
    volumes: List[OutlineVolume] = field(default_factory=list)
    total_chapters_hint: int = 0

    # ---- construction ----
    @classmethod
    def from_raw(cls, data: Union[Dict[str, Any], List[Any], None]) -> "OutlineDoc":
        if isinstance(data, list):
            data = {"items": data}
        if not isinstance(data, dict):
            return cls()
        if isinstance(data.get("volumes"), list) and data["volumes"]:
            return cls._from_nested(data)
        return cls._from_flat(data)

    @classmethod
    def _from_nested(cls, data: Dict[str, Any]) -> "OutlineDoc":
        volumes: List[OutlineVolume] = []
        for v in data.get("volumes") or []:
            if not isinstance(v, dict):
                continue
            idx = _safe_int(v.get("index")) or (len(volumes) + 1)
            chapters = [OutlineChapter.from_dict(c, fallback_order=i + 1)
                        for i, c in enumerate(v.get("chapters") or []) if isinstance(c, dict)]
            volumes.append(OutlineVolume(
                index=idx,
                title=str(v.get("title") or ""),
                summary=str(v.get("summary") or ""),
                chapters=chapters,
            ))
        doc = cls(
            arc_overview=str(data.get("arc_overview") or ""),
            volumes=volumes,
            total_chapters_hint=_safe_int(data.get("total_chapters")),
        )
        doc._normalize()
        return doc

    @classmethod
    def _from_flat(cls, data: Dict[str, Any]) -> "OutlineDoc":
        items = data.get("items") or data.get("chapters") or []
        vol_map: Dict[int, OutlineVolume] = {}
        vol_titles: Dict[int, str] = {}
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                continue
            ch = OutlineChapter.from_dict(it, fallback_order=i + 1)
            vtext = it.get("volume")
            vidx = parse_volume_index(vtext) or 1
            vol_titles.setdefault(vidx, _volume_title_from_text(vtext) if vtext else "")
            vol = vol_map.setdefault(vidx, OutlineVolume(index=vidx, title=vol_titles[vidx]))
            # 卷级元数据：同卷各章重复携带，取首个非空（test12 三卷 title/
            # summary 全空——扁平 schema 此前根本没有承载它们的字段）
            if not vol.title:
                vol.title = str(it.get("volume_title") or "").strip()
            if not vol.summary:
                vol.summary = str(it.get("volume_summary") or "").strip()
            vol.chapters.append(ch)
        doc = cls(
            arc_overview=str(data.get("arc_overview") or ""),
            volumes=[vol_map[k] for k in sorted(vol_map)],
            total_chapters_hint=_safe_int(data.get("total_chapters")),
        )
        doc._normalize()
        return doc

    @classmethod
    def load(cls, path: Union[str, Path]) -> "OutlineDoc":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            _logger.error(f"outline load failed: {e}")
            return cls()
        return cls.from_raw(data)

    # ---- normalisation ----
    def _normalize(self) -> None:
        """去重（按 order 后者覆盖）、补章号兜底、排序。"""
        counter = 0
        for vol in self.volumes:
            deduped: Dict[int, OutlineChapter] = {}
            for ch in vol.chapters:
                counter += 1
                if ch.order <= 0:
                    ch.order = counter
                    _logger.warning(f"outline chapter missing order, fallback to {counter}: {ch.title!r}")
                else:
                    counter = max(counter, ch.order)
                deduped[ch.order] = ch  # 后者覆盖
            vol.chapters = [deduped[k] for k in sorted(deduped)]
        self.volumes.sort(key=lambda v: v.index)

    # ---- views ----
    def iter_chapters(self) -> List[OutlineChapter]:
        chapters = [c for v in self.volumes for c in v.chapters]
        return sorted(chapters, key=lambda c: c.order)

    def find_chapter(self, order: int) -> Optional[OutlineChapter]:
        target = int(order or 0)
        for c in self.iter_chapters():
            if c.order == target:
                return c
        return None

    def total_chapters(self) -> int:
        chapters = self.iter_chapters()
        by_count = len(chapters)
        by_max = max([c.order for c in chapters] or [0])
        return max(by_count, by_max, self.total_chapters_hint)

    def _volume_for_order(self, order: int) -> Optional[OutlineVolume]:
        for v in self.volumes:
            lo, hi = v.chapter_range()
            if lo <= order <= hi:
                return v
        return None

    # ---- mutation ----
    def merge_chapters(self, incoming: List[OutlineChapter], volume_index: Optional[int] = None) -> None:
        """把 incoming 章节合并进来。

        volume_index 给定时按章号合并进目标卷：incoming 覆盖同章号的旧章，
        本次未返回的旧章保留（不删）。_normalize 按 order 去重、后者覆盖，
        故 incoming 追加在后即可胜出。否则按 order 合并覆盖到各自所属卷；
        新 order 归入其区间所属卷，无归属则并入首卷。
        """
        incoming = [c for c in incoming if isinstance(c, OutlineChapter)]
        if volume_index is not None:
            target = self._get_or_create_volume(volume_index)
            target.chapters = list(target.chapters) + list(incoming)
            self._normalize()
            return
        for ch in incoming:
            vol = None
            for v in self.volumes:
                if any(c.order == ch.order for c in v.chapters):
                    vol = v
                    break
            if vol is None:
                vol = self._volume_for_order(ch.order) or (
                    self.volumes[0] if self.volumes else self._get_or_create_volume(1))
            vol.chapters = [c for c in vol.chapters if c.order != ch.order] + [ch]
        self._normalize()

    def _get_or_create_volume(self, index: int) -> OutlineVolume:
        for v in self.volumes:
            if v.index == index:
                return v
        vol = OutlineVolume(index=index)
        self.volumes.append(vol)
        self.volumes.sort(key=lambda v: v.index)
        for vol in self.volumes:
            if not str(vol.title or "").strip():
                vol.title = f"第{vol.index}卷"
            if not str(vol.summary or "").strip() and vol.chapters:
                first = str(vol.chapters[0].summary or "").strip()
                last = str(vol.chapters[-1].summary or "").strip()
                head = re.split(r"[。！？]", first)[0] if first else ""
                tail = re.split(r"[。！？]", last)[0] if last else ""
                parts = [p for p in (head, tail) if p]
                if parts:
                    vol.summary = "；".join(parts)[:120] + "。（自动汇总）"
        return vol

    def replace_all(self, other: Union["OutlineDoc", List[OutlineVolume]]) -> None:
        if isinstance(other, OutlineDoc):
            self.volumes = other.volumes
            self.arc_overview = other.arc_overview or self.arc_overview
        else:
            self.volumes = list(other)
        self._normalize()

    # ---- serialisation ----
    def to_dict(self) -> Dict[str, Any]:
        self._normalize()
        return {
            "schema_version": SCHEMA_VERSION,
            "arc_overview": self.arc_overview,
            "volumes": [self._volume_view(v) for v in self.volumes],
            "total_chapters": self.total_chapters(),
            # 旧扁平 schema 的只读镜像：由 volumes 派生，保证 order/标题与
            # v2 一致（test12 实测 items 是 LLM 原始副本——标题带「第一章」
            # 前缀且没有 order，与 volumes 分叉）
            "items": self.flat_items(),
        }

    @staticmethod
    def _volume_view(vol: "OutlineVolume") -> Dict[str, Any]:
        """落盘视图：卷名/卷简介缺失时补兜底值（test12 三卷全空）。

        只作用于输出，不改内存态——merge 依赖"空标题不覆盖已有卷名"。
        """
        data = vol.to_dict()
        if not str(data.get("title") or "").strip():
            data["title"] = f"第{vol.index}卷"
        if not str(data.get("summary") or "").strip() and vol.chapters:
            first = str(vol.chapters[0].summary or "").strip()
            last = str(vol.chapters[-1].summary or "").strip()
            head = re.split(r"[。！？]", first)[0] if first else ""
            tail = re.split(r"[。！？]", last)[0] if last else ""
            parts = [p for p in (head, tail) if p]
            if parts:
                data["summary"] = "；".join(parts)[:120] + "。（自动汇总）"
        return data

    def flat_items(self) -> List[Dict[str, Any]]:
        """volumes → 扁平章节列表（带卷名，供旧消费者只读）。"""
        items = []
        for vol in self.volumes:
            for ch in sorted(vol.chapters, key=lambda c: c.order):
                item = ch.to_dict()
                item["volume"] = str(vol.title or "").strip() or f"第{vol.index}卷"
                items.append(item)
        return items

    def save(self, path: Union[str, Path]) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            try:
                bak = p.with_suffix(p.suffix + ".bak")
                bak.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
            except Exception as e:
                _logger.error(f"outline backup failed: {e}")
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
