"""
VolumePlanner — V4.0 多卷规划.
Plans multi-volume novel arcs: theme, conflict, revelation per volume.
"""

from typing import Dict, List
from dataclasses import dataclass


@dataclass
class Volume:
    id: str; title: str; order: int = 1
    start_chapter: int = 1; end_chapter: int = 80
    theme: str = ""; major_conflict: str = ""
    major_reveal: str = ""; arc_focus: str = ""
    status: str = "planned"
    def to_dict(self) -> dict: return self.__dict__
    @classmethod
    def from_dict(cls, d: dict): return cls(**{k:v for k,v in d.items() if k in cls.__dataclass_fields__})


class VolumePlanner:
    def __init__(self): self._volumes: Dict[str, Volume] = {}

    def create_volume(self, vid: str, title: str, order: int, start: int, end: int, **kw) -> Volume:
        v = Volume(id=vid, title=title, order=order, start_chapter=start, end_chapter=end, **kw)
        self._volumes[vid] = v; return v

    def get_current(self, ch: int) -> Volume:
        for v in sorted(self._volumes.values(), key=lambda x: x.order):
            if v.start_chapter <= ch <= v.end_chapter: return v
        return Volume(id="default", title="未规划")

    def build_context(self, ch: int) -> str:
        v = self.get_current(ch)
        lines = [f"【当前卷: {v.title}】"]
        if v.theme: lines.append(f"主题: {v.theme}")
        if v.major_conflict: lines.append(f"核心冲突: {v.major_conflict}")
        if v.major_reveal: lines.append(f"卷终揭晓: {v.major_reveal}")
        pct = (ch - v.start_chapter + 1) / max(1, v.end_chapter - v.start_chapter + 1)
        lines.append(f"卷进度: {pct:.0%} (第{v.start_chapter}-{v.end_chapter}章)")
        return "\n".join(lines)

    def to_dict(self) -> dict: return {vid: v.to_dict() for vid, v in self._volumes.items()}
    @classmethod
    def from_dict(cls, d: dict) -> "VolumePlanner":
        p = cls()
        for vid, vd in d.items(): p._volumes[vid] = Volume.from_dict(vd)
        return p
