"""Reproducible fault injection against the original ChapterPipelineExecutor."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

from python_langgraph.chapter_pipeline import ChapterPipelineExecutor, ChapterPipelineContext
from python_langgraph.chapter_pipeline.models import (
    ChapterPreparationResult, ChapterPlanningResult, ChapterContextResult,
    ChapterWritingResult, ChapterPostProcessResult,
)

STAGES = (
    ("preparation", "preparation", lambda: ChapterPreparationResult(
        chapter_id=7, chapter_outline="restore the beacon", timeline_hint="", story_state=None,
        working_memory="synthetic", memory_context="synthetic", generation_mode="fast")),
    ("planning", "planning", lambda: ChapterPlanningResult(
        character_names=["Mira"], chapter_goal="restore the beacon")),
    ("context", "context_result", lambda: ChapterContextResult(
        optimized_context=SimpleNamespace(to_prompt_string=lambda: "synthetic context",
            work_id="demo", novel_title="Beacon", novel_genre="science fiction",
            current_chapter_title="The signal", behavior_constraints="", tension_target=50,
            budget=8000, total_estimated_tokens=100), user_request="synthetic demo")),
    ("writing", "writing", lambda: ChapterWritingResult(
        chapter_output=SimpleNamespace(title="The signal", content="Mira restored the beacon.",
            summary="Beacon restored.", word_count=4, tension_change=1, characters_involved=["Mira"]))),
    ("postprocess", "postprocess", lambda: ChapterPostProcessResult(
        success=True, output={"stage": "chapter_postprocess"})),
)


class ArtifactSink:
    """Fake domain orchestrator; production checkpoint IO remains real."""
    def __init__(self):
        self.saved_artifacts = []

    def _save_engine_artifact(self, artifact_type, data, chapter_id=None, summary=""):
        self.saved_artifacts.append({"artifact_type": artifact_type, "data": data,
                                     "chapter_id": chapter_id, "summary": summary})


class SyntheticStage:
    def __init__(self, name, attr, factory, calls, error=None):
        self.name, self.attr, self.factory, self.calls, self.error = name, attr, factory, calls, error

    async def run(self, ctx):
        self.calls.append(self.name)
        if self.error:
            raise self.error("injected synthetic failure")
        result = self.factory()
        setattr(ctx, self.attr, result)
        return result


def make_executor(calls, fail_idx=None, error=None):
    executor = ChapterPipelineExecutor(ArtifactSink())
    for i, (name, attr, factory) in enumerate(STAGES):
        setattr(executor, name, SyntheticStage(name, attr, factory, calls,
                error if i == fail_idx else None))
    return executor


def context(tmp, resume=False):
    return ChapterPipelineContext(work_id="demo", user_message="write chapter 7",
        model_config={}, raw_context={"work_path": str(tmp), "chapter_id": "7",
        **({"resume_from_checkpoint": True} if resume else {})})


async def recovery_benchmark():
    cases = []
    for i, (stage, _, _) in enumerate(STAGES):
        for error in (RuntimeError, TimeoutError, ConnectionError):
            row = {"stage": stage, "exception": error.__name__, "success": False}
            with tempfile.TemporaryDirectory(prefix="story-checkpoint-") as tmp:
                before, after = [], []
                try:
                    try:
                        await make_executor(before, i, error).execute(context(tmp))
                    except error:
                        pass
                    else:
                        raise AssertionError("injected failure not raised")
                    ck = Path(tmp) / ".novel/pipeline_checkpoints/chapter_007.json"
                    failed = json.loads(ck.read_text())
                    assert failed["status"] == "failed"
                    assert len(failed["completed_stages"]) == i
                    result = await make_executor(after).execute(context(tmp, True))
                    assert result["success"]
                    assert json.loads(ck.read_text())["status"] == "completed"
                    assert after == [s[0] for s in STAGES[i:]], after
                    assert before == [s[0] for s in STAGES[:i+1]], before
                    row.update(success=True, before=before, resumed=after,
                               skipped=i, reexecuted=len(after))
                except Exception as exc:
                    row["failure"] = f"{type(exc).__name__}: {exc}"
            cases.append(row)
    total = len(cases)
    passed = sum(c["success"] for c in cases)
    avoided = sum(c.get("skipped", 0) for c in cases)
    baseline = len(STAGES)*total
    return {"scope": "mocked domain stages, real executor/checkpoint IO; no LLM/network",
            "cases": cases, "total": total, "successful": passed,
            "repeat_stage_executions_avoided": avoided, "full_restart_baseline": baseline,
            "avoided_fraction": round(avoided / baseline, 4)}
