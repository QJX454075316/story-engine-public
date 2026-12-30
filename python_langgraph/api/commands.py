"""Transport-neutral command registry for backend API surfaces."""

from dataclasses import dataclass
from typing import Iterable, List, Tuple


@dataclass(frozen=True)
class CommandSpec:
    method: str
    endpoint: str

    @property
    def display(self) -> str:
        return f"{self.method.upper()} {self.endpoint}"


class CommandRegistry:
    def __init__(self, specs: Iterable[Tuple[str, str]]):
        self._specs = tuple(CommandSpec(method.upper(), endpoint) for method, endpoint in specs)

    def supported_specs(self, prefix: str = "") -> List[str]:
        return [
            spec.display for spec in self._specs
            if not prefix or spec.endpoint.startswith(prefix)
        ]

    def supported_legacy_specs(self) -> List[str]:
        return [
            spec.display for spec in self._specs
            if not spec.endpoint.startswith("/api/v2/")
        ]

    def supported_v2_specs(self) -> List[str]:
        return self.supported_specs(prefix="/api/v2/")


_LEGACY_SPECS = [
    ("GET", "/api/status"),
    ("POST", "/api/agent-os/status"),
    ("POST", "/api/agent-os/resume"),
    ("POST", "/api/agent-os/confirm"),
    ("POST", "/api/agent-os/cancel"),
    ("GET", "/api/memory/list"),
    ("GET", "/api/memory/stats"),
    ("GET", "/api/memory/search"),
    ("GET", "/api/critic/list"),
    ("GET", "/api/foreshadow/list"),
    ("POST", "/api/memory/add"),
    ("POST", "/api/memory/delete"),
    ("POST", "/api/character/memory/add"),
    ("POST", "/api/character/memory/search"),
    ("POST", "/api/storage/sync-repair"),
]

_V2_SPECS = [
    ("POST", "/api/v2/status"),
    ("POST", "/api/v2/loop/tick"),
    ("POST", "/api/v2/loop/state"),
    ("POST", "/api/v2/world/entities"),
    ("POST", "/api/v2/world/events"),
    ("POST", "/api/v2/world/migrate"),
    ("POST", "/api/v2/memory/query"),
    ("POST", "/api/v2/memory/consolidate"),
    ("POST", "/api/v2/memory/reflect"),
    ("POST", "/api/v2/plot/plan"),
    ("POST", "/api/v2/plot/tree"),
    ("POST", "/api/v2/plot/next-beat"),
    ("POST", "/api/v2/context/build"),
    ("POST", "/api/v2/characters/list"),
    ("POST", "/api/v2/characters/delete"),
    ("POST", "/api/v2/characters/promote"),
    ("POST", "/api/v2/characters/update-tier"),
    ("POST", "/api/v2/goals/list"),
    ("POST", "/api/v2/conflicts/list"),
    ("POST", "/api/v2/publish/login"),
    ("POST", "/api/v2/publish/probe"),
    ("POST", "/api/v2/publish/enqueue"),
    ("POST", "/api/v2/publish/dequeue"),
    ("POST", "/api/v2/publish/schedule"),
    ("POST", "/api/v2/publish/list"),
    ("POST", "/api/v2/publish/dry-run"),
    ("POST", "/api/v2/publish/tick"),
    ("POST", "/api/v2/publish/env-check"),
    ("POST", "/api/v2/publish/env-install"),
    ("POST", "/api/v2/publish/env-status"),
]

_REGISTRY = CommandRegistry([*_LEGACY_SPECS, *_V2_SPECS])


def get_command_registry() -> CommandRegistry:
    return _REGISTRY
