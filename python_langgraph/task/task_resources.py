"""Resource-aware scheduling for SmartLoop (v7.4 P4).

Instead of hard-coding which intent pairs may run in parallel, each intent
declares the abstract resources it reads and writes. The batcher then only
parallelizes tasks whose read/write sets do not conflict.

Resource names are namespaced strings, e.g. ``workspace:characters``,
``db:chapter_records``, ``memory:*``. They are abstract labels, not real file
paths — the goal is only to detect potential contention between tasks.

Conservative default: an intent with no declared resources is treated as
*unknown* and is never batched in parallel (serialized), so adding a new intent
without a mapping can never introduce a data race.
"""

from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass(frozen=True)
class ResourceProfile:
    """The resources an intent (or task) reads and writes."""

    reads: frozenset = field(default_factory=frozenset)
    writes: frozenset = field(default_factory=frozenset)
    parallel_safe: bool = False
    known: bool = False

    def conflicts_with(self, other: "ResourceProfile") -> bool:
        """Two profiles conflict when they cannot safely run concurrently.

        Conflict rules:
          - either side is unknown / not parallel-safe -> conflict (serialize)
          - write/write overlap -> conflict
          - read/write or write/read overlap -> conflict
        Pure read/read overlap does NOT conflict.
        """
        if not (self.known and other.known):
            return True
        if not (self.parallel_safe and other.parallel_safe):
            return True
        if self.writes & other.writes:
            return True
        if self.writes & other.reads:
            return True
        if self.reads & other.writes:
            return True
        return False

    def conflict_reason(self, other: "ResourceProfile") -> str:
        """Human-readable explanation of why two profiles conflict (or don't)."""
        if not self.known or not other.known:
            return "unknown_resources"
        if not self.parallel_safe or not other.parallel_safe:
            return "not_parallel_safe"
        ww = self.writes & other.writes
        if ww:
            return f"write_write:{','.join(sorted(ww))}"
        wr = self.writes & other.reads
        if wr:
            return f"write_read:{','.join(sorted(wr))}"
        rw = self.reads & other.writes
        if rw:
            return f"read_write:{','.join(sorted(rw))}"
        return "independent"


def _profile(reads=(), writes=(), parallel_safe=True) -> ResourceProfile:
    return ResourceProfile(
        reads=frozenset(reads),
        writes=frozenset(writes),
        parallel_safe=parallel_safe,
        known=True,
    )


# Core intent -> resource mapping. See v7.4 design doc section 8 (P4).
INTENT_RESOURCES: Dict[str, ResourceProfile] = {
    "generate_roles": _profile(
        writes={"workspace:characters", "db:character_profiles"},
    ),
    "modify_roles": _profile(
        reads={"workspace:characters"},
        writes={"workspace:characters", "db:character_profiles"},
    ),
    "generate_worldview": _profile(
        writes={"workspace:worldviews", "db:worldview"},
    ),
    "generate_timeview": _profile(
        writes={"workspace:worldviews", "db:worldview"},
    ),
    "generate_timeline": _profile(
        writes={"workspace:timelines", "db:timeline"},
    ),
    "generate_outline": _profile(
        reads={"workspace:worldviews", "workspace:characters"},
        writes={"workspace:outline"},
    ),
    "split_outline": _profile(
        reads={"workspace:outline"},
        writes={"workspace:outline"},
    ),
    "generate_plot": _profile(
        reads={"workspace:outline", "workspace:characters"},
        writes={"workspace:plot", "db:plot"},
    ),
    # Chapter writing touches the most shared state (reads world docs, writes
    # chapters + db + memory). Kept non-parallel-safe: two chapter writes must
    # never overlap, and it must not race the world docs it depends on.
    "write_chapter": _profile(
        reads={
            "workspace:worldviews",
            "workspace:characters",
            "workspace:timelines",
            "workspace:outline",
        },
        writes={"workspace:chapters", "db:chapter_records", "memory:*"},
        parallel_safe=False,
    ),
    "rewrite_text": _profile(
        reads={"workspace:chapters"},
        writes={"workspace:chapters", "db:chapter_records"},
        parallel_safe=False,
    ),
    "summarize_chapter": _profile(
        reads={"workspace:chapters"},
        writes={"memory:*"},
    ),
    # Read-only checks: safe to run alongside independent writers.
    "check_consistency": _profile(
        reads={
            "workspace:characters",
            "workspace:worldviews",
            "workspace:timelines",
            "workspace:chapters",
        },
    ),
    "update_memory": _profile(
        writes={"memory:*"},
    ),
}


def resources_for_intent(intent: Optional[str]) -> ResourceProfile:
    """Return the resource profile for an intent (unknown -> serialized)."""
    if not intent:
        return ResourceProfile()
    return INTENT_RESOURCES.get(intent, ResourceProfile())


def task_profile(task) -> ResourceProfile:
    """Resolve a LoopTask's resource profile.

    Prefers explicit ``reads``/``writes``/``parallel_safe`` declared on the task;
    otherwise falls back to the intent-level mapping.
    """
    reads = getattr(task, "reads", None)
    writes = getattr(task, "writes", None)
    if reads is not None or writes is not None:
        parallel_safe = getattr(task, "parallel_safe", True)
        return ResourceProfile(
            reads=frozenset(reads or ()),
            writes=frozenset(writes or ()),
            parallel_safe=bool(parallel_safe),
            known=True,
        )
    return resources_for_intent(getattr(task, "intent", None))
