"""Technology progress model for the optional World OS runtime."""

from typing import Dict


class TechnologyEngine:
    def __init__(self, technologies: Dict[str, int] | None = None):
        self.technologies: Dict[str, int] = dict(technologies or {})

    def advance(self, tech: str, amount: int) -> int:
        name = str(tech or "").strip()
        if not name:
            return 0
        current = int(self.technologies.get(name, 0))
        self.technologies[name] = min(current + int(amount or 0), 100)
        return self.technologies[name]

    def build_context(self) -> str:
        if not self.technologies:
            return ""
        lines = ["【技术状态】"]
        for name, progress in self.technologies.items():
            lines.append(f"- {name}: {progress}%")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"technologies": dict(self.technologies)}

    @classmethod
    def from_dict(cls, data: dict) -> "TechnologyEngine":
        technologies = data.get("technologies") if isinstance(data, dict) else {}
        return cls(technologies if isinstance(technologies, dict) else {})
