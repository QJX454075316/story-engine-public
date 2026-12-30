"""Resource pressure model for the optional World OS runtime."""

from typing import Dict


class EconomyEngine:
    def __init__(self, resources: Dict[str, int] | None = None):
        self.resources: Dict[str, int] = dict(resources or {})

    def consume(self, resource: str, amount: int) -> int:
        name = str(resource or "").strip()
        if not name:
            return 0
        current = int(self.resources.get(name, 100))
        self.resources[name] = max(current - int(amount or 0), 0)
        return self.resources[name]

    def produce(self, resource: str, amount: int) -> int:
        name = str(resource or "").strip()
        if not name:
            return 0
        current = int(self.resources.get(name, 0))
        self.resources[name] = current + int(amount or 0)
        return self.resources[name]

    def build_context(self) -> str:
        if not self.resources:
            return ""
        lines = ["【资源状态】"]
        for name, value in self.resources.items():
            lines.append(f"- {name}: {value}")
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"resources": dict(self.resources)}

    @classmethod
    def from_dict(cls, data: dict) -> "EconomyEngine":
        resources = data.get("resources") if isinstance(data, dict) else {}
        return cls(resources if isinstance(resources, dict) else {})
