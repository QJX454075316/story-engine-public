"""
VolumeOS — V5.0 卷级管理引擎.
Manages volume theme, climax, revelation, end-hook for 500+ chapter novels.
"""

from typing import Dict
from dataclasses import dataclass


@dataclass
class VolumeConfig:
    id: str; title: str; order: int = 1
    start_chapter: int = 1; end_chapter: int = 80
    theme: str = ""; major_conflict: str = ""
    climax_event: str = ""; major_reveal: str = ""; end_hook: str = ""
    status: str = "active"
    def to_dict(self) -> dict: return self.__dict__
    @classmethod
    def from_dict(cls, d: dict): return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


class VolumeEngine:
    def __init__(self): self._volumes: Dict[str, VolumeConfig] = {}

    def create(self, vid: str, title: str, start: int, end: int, **kw) -> VolumeConfig:
        v = VolumeConfig(id=vid, title=title, start_chapter=start, end_chapter=end, **kw)
        self._volumes[vid] = v; return v

    def current(self, ch: int) -> VolumeConfig:
        for v in sorted(self._volumes.values(), key=lambda x: x.order):
            if v.start_chapter <= ch <= v.end_chapter: return v
        return VolumeConfig(id="v1", title="未规划")

    def progress(self, ch: int) -> float:
        v = self.current(ch); return (ch - v.start_chapter + 1) / max(1, v.end_chapter - v.start_chapter + 1)

    def is_near_climax(self, ch: int) -> bool: return 0 < self.current(ch).end_chapter - ch <= 10
    def is_near_end(self, ch: int) -> bool: return 0 < self.current(ch).end_chapter - ch <= 3

    def build_context(self, ch: int) -> str:
        v = self.current(ch)
        lines = [f"【当前卷: {v.title} · {self.progress(ch):.0%} · 第{v.start_chapter}-{v.end_chapter}章】"]
        if v.theme: lines.append(f"  主题: {v.theme}")
        if v.major_conflict: lines.append(f"  核心冲突: {v.major_conflict}")
        if self.is_near_climax(ch) and v.climax_event: lines.append(f"  ⚠ 接近高潮: {v.climax_event}")
        if self.is_near_end(ch) and v.end_hook: lines.append(f"  结尾钩子: {v.end_hook}")
        if v.major_reveal: lines.append(f"  卷终揭晓: {v.major_reveal}")
        return "\n".join(lines)

    def to_dict(self) -> dict: return {vid:v.to_dict() for vid,v in self._volumes.items()}
    @classmethod
    def from_dict(cls, d: dict) -> "VolumeEngine":
        e = cls()
        for vid, vd in d.items(): e._volumes[vid] = VolumeConfig.from_dict(vd)
        return e


# V6.0: VolumeBlueprint — 起承转合 structure
class VolumeBlueprint:
    """Auto-assigns chapter goals based on 起承转合 structure."""
    PHASES = [("setup", 0.20, "起"), ("development", 0.40, "承"),
              ("twist", 0.25, "转"), ("resolution", 0.15, "合")]

    def __init__(self, total_chapters: int = 80):
        self.total = total_chapters

    def get_phase(self, chapter: int) -> str:
        progress = (chapter - 1) / max(1, self.total - 1)
        cumulative = 0
        for name, pct, _ in self.PHASES:
            cumulative += pct
            if progress < cumulative: return name
        return "resolution"

    def auto_assign(self, chapter: int) -> dict:
        phase = self.get_phase(chapter)
        goals = {"setup": "建立世界观和角色关系",
                 "development": "推进主线，加深冲突",
                 "twist": "安排转折或揭示",
                 "resolution": "收束剧情，准备卷终"}
        return {"phase": phase, "objective": goals.get(phase, ""),
                "position": f"{chapter}/{self.total}"}

    def build_context(self, chapter: int) -> str:
        a = self.auto_assign(chapter)
        return f"【卷结构】第{a['position']}章 · {a['phase']}阶段 · {a['objective']}"
