"""Generation mode definitions for cost/quality tradeoffs."""

from copy import deepcopy
from typing import Any, Dict


DEFAULT_GENERATION_MODE = "balanced"


GENERATION_MODES: Dict[str, Dict[str, Any]] = {
    "fast": {
        "scene_planning": False,
        "planning_bundle": False,
        "scene_director": False,
        "dialogue_plan": False,
        "narrative_simulation": False,
        "writer_refinement": "length_only",
        "event_extraction": False,
        "postprocess_bundle": False,
        "fact_extraction": False,
        "critic_eval": "rule",
        "postprocess_async": False,
        "artifact_persist": True,
    },
    "fast_scene": {
        "scene_planning": True,
        "planning_bundle": False,
        "scene_director": False,
        "dialogue_plan": False,
        "narrative_simulation": False,
        "writer_refinement": "length_only",
        "event_extraction": False,
        "postprocess_bundle": False,
        "fact_extraction": False,
        "critic_eval": "rule",
        "postprocess_async": False,
        "artifact_persist": True,
    },
    "balanced": {
        "scene_planning": True,
        "planning_bundle": False,
        "scene_director": False,
        "dialogue_plan": False,
        "narrative_simulation": False,
        "writer_refinement": "on_low_score",
        "event_extraction": True,
        "postprocess_bundle": False,
        "fact_extraction": False,
        "critic_eval": "rule",
        "postprocess_async": False,
        "artifact_persist": True,
    },
    "premium_legacy": {
        "scene_planning": True,
        "planning_bundle": False,
        "scene_director": True,
        "dialogue_plan": True,
        "narrative_simulation": True,
        "writer_refinement": True,
        "event_extraction": True,
        "postprocess_bundle": False,
        "fact_extraction": True,
        "critic_eval": "llm",
        "postprocess_async": False,
        "artifact_persist": True,
    },
    "premium_v2": {
        "scene_planning": True,
        "planning_bundle": True,
        "scene_director": False,
        "dialogue_plan": False,
        "narrative_simulation": False,
        "writer_refinement": True,
        "event_extraction": False,
        "postprocess_bundle": True,
        "fact_extraction": False,
        "critic_eval": "bundle",
        "postprocess_async": False,
        "artifact_persist": True,
    },
    "premium": {
        "scene_planning": True,
        "planning_bundle": True,
        "scene_director": False,
        "dialogue_plan": False,
        "narrative_simulation": False,
        "writer_refinement": True,
        "event_extraction": False,
        "postprocess_bundle": True,
        "fact_extraction": False,
        "critic_eval": "bundle",
        "postprocess_async": False,
        "artifact_persist": True,
    },
}


def get_generation_mode(mode: str) -> Dict[str, Any]:
    """Return a defensive copy of a known generation mode config."""
    key = (mode or DEFAULT_GENERATION_MODE).strip().lower()
    if key not in GENERATION_MODES:
        key = DEFAULT_GENERATION_MODE
    config = deepcopy(GENERATION_MODES[key])
    config["name"] = key
    return config
