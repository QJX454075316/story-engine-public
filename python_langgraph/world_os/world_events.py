"""World event log for the optional World OS runtime."""

from dataclasses import dataclass
from typing import List


@dataclass
class WorldEventRecord:
    event_type: str
    chapter: int
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "event_type": self.event_type,
            "chapter": self.chapter,
            "detail": self.detail,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "WorldEventRecord":
        return cls(
            event_type=str(data.get("event_type") or data.get("type") or ""),
            chapter=int(data.get("chapter") or 0),
            detail=str(data.get("detail") or ""),
        )


class WorldEvents:
    def __init__(self, records: List[WorldEventRecord] | None = None):
        self.records: List[WorldEventRecord] = records or []

    def trigger(self, event_type: str, chapter: int, detail: str = "") -> WorldEventRecord:
        record = WorldEventRecord(
            event_type=str(event_type or ""),
            chapter=int(chapter or 0),
            detail=str(detail or ""),
        )
        self.records.append(record)
        return record

    def build_context(self) -> str:
        if not self.records:
            return ""
        lines = ["【世界事件】"]
        for record in self.records[-8:]:
            detail = f": {record.detail}" if record.detail else ""
            lines.append(f"- 第{record.chapter}章 {record.event_type}{detail}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"records": [record.to_dict() for record in self.records]}

    @classmethod
    def from_dict(cls, data: dict) -> "WorldEvents":
        records = data.get("records") if isinstance(data, dict) else []
        parsed = [
            WorldEventRecord.from_dict(item)
            for item in records
            if isinstance(item, dict)
        ]
        return cls(parsed)
