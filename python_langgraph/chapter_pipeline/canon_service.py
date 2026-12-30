"""canon pipeline methods for AgentOrchestrator.

Split from pipeline_mixin.py (OPT-03) by domain. Method names and signatures
are unchanged; the aggregator PipelineMethodsMixin combines all domain mixins.
"""

import json
import re
from dataclasses import asdict, is_dataclass
from typing import Dict, List, Optional, Any
from ..character.character_profile import CharacterProfile
from ..core.chapter_number import parse_chapter_number
from ..core.logger import get_logger as _get_logger
from ..outline_guard import ensure_chapter_plan
from ..world.context_builder import CharacterDecision
from ..world.plot_engine import PlotDecision

_logger = _get_logger("orchestrator.pipeline")


class CanonPipelineService:
    """canon domain pipeline methods（v7.8 P5b：原 PipelineCanonMixin 实现）。"""

    def __init__(self, orch: Any):
        self.orch = orch

    def _pipeline_canon_bundle(
        self,
        chapter_id,
        context: Dict[str, Any],
        chapter_outline: str = "",
        character_names: list = None,
    ) -> Dict[str, Any]:
        """Build structured Canon OS planning bundle.

        Canon OS manages narrative facts, holder knowledge, disclosure windows,
        and setup-payoff tasks. It is intentionally a soft constraint here:
        failures should not block chapter generation.
        """
        try:
            from ..world.canon_os import CanonOS

            ch = int(chapter_id) if chapter_id else 1
            work_path = (context or {}).get("work_path") or (context or {}).get("project_path") or ""
            canon = CanonOS.load(work_path)

            outline = (context or {}).get("outline")
            if outline and not canon.nodes:
                if isinstance(outline, str):
                    try:
                        outline = json.loads(outline)
                    except Exception:
                        outline = None
                if outline:
                    canon.ingest_outline(outline)

            outline_item = (context or {}).get("chapter_outline_item")
            if isinstance(outline_item, dict):
                canon.ingest_outline_item(outline_item, ch)

            if chapter_outline and not canon.nodes:
                canon.register_node(
                    title=f"第{ch}章叙事事实",
                    actual_canon=chapter_outline[:240],
                    canon_type="plot_fact",
                    public_surface=chapter_outline[:160],
                    chapter=ch,
                    disclosure_window_start=ch,
                    disclosure_window_end=ch,
                )

            if work_path:
                canon.save(work_path)

            plan = canon.build_plan(ch, pov_characters=character_names or [])
            planner_text = canon.build_planner_context(ch, pov_characters=character_names or [])
            text = canon.build_writer_context(ch, pov_characters=character_names or [])
            artifact = {
                "chapter_id": ch,
                "content": text,
                "writer_context": text,
                "planner_context": planner_text,
                "canon_plan": plan.to_dict(),
                "debt": canon.disclosure_debt(ch),
                "node_count": len(canon.nodes),
                "setup_count": len(canon.setup_tasks),
                "reveal_plan_count": len(canon.reveal_plans),
                "reader_question_count": len(canon.reader_questions),
            }
            if text or planner_text or plan.to_dict().get("debt", {}).get("debt_score"):
                self.orch._save_engine_artifact(
                    "canon_context",
                    artifact,
                    chapter_id=ch,
                    summary="canon os context",
                )
            return artifact
        except Exception as e:
            _logger.warning(f"CanonOS: {e}")
            return {}

    def _pipeline_canon_context(
        self,
        chapter_id,
        context: Dict[str, Any],
        chapter_outline: str = "",
        character_names: list = None,
    ) -> str:
        """Backward-compatible writer-facing Canon OS context."""
        bundle = self.orch._pipeline_canon_bundle(
            chapter_id,
            context,
            chapter_outline=chapter_outline,
            character_names=character_names,
        )
        text = str((bundle or {}).get("writer_context") or (bundle or {}).get("content") or "")

        # 事实账本：把已确立的日期/金额/时刻/物件/承诺摆到写手眼前。
        # 不挂在 canon 之外另开一路，是因为「已发生的事实」本来就属于 canon 的语义；
        # 而且写手只认 canon_context 这一个入口，接在别处它看不见。
        facts_text = self._pipeline_facts_context(context)
        if facts_text:
            text = (text + "\n\n" + facts_text) if text else facts_text
        return text

    @staticmethod
    def _pipeline_facts_context(context: Dict[str, Any]) -> str:
        """从 .novel/facts.json 渲染「照抄清单」。没有账本就返回空串。

        条数收紧到 6：canon_context 有 token 预算，账本是硬事实，优先给最近的。
        """
        from ..core.storage import load_facts
        from ..numeric_drift import summarize_facts

        ctx = context or {}
        facts = ctx.get("facts")
        if not isinstance(facts, dict) or not facts:
            facts = load_facts(ctx.get("work_path") or ctx.get("project_path") or "")
        return "\n".join(summarize_facts(facts, max_items=6))

    def _pipeline_canon_health(
        self,
        context: Dict[str, Any],
        chapter_id,
        phase: str = "planning",
    ) -> dict:
        """Persist a Canon OS health snapshot for the chapter pipeline."""
        from ..world.canon_os import CanonOS

        ctx = context or {}
        ch = self._pipeline_chapter_number(chapter_id)
        work_path = ctx.get("work_path") or ctx.get("project_path") or ""
        canon = CanonOS.load(work_path)
        public_worldview = self._pipeline_public_worldview_for_canon_health(ctx)

        repair = {}
        if self._pipeline_should_repair_canon_mirrors(ctx):
            repair = canon.repair_mirrors()
            if work_path and any(repair.values()):
                canon.save(work_path)

        health = canon.health_report(ch, public_worldview=public_worldview)
        artifact = {
            "chapter_id": ch,
            "phase": phase or "planning",
            "health": health,
            "issue_count": len(health.get("issues") or []),
            "debt_score": (health.get("debt") or {}).get("debt_score", 0),
            "repair": repair,
            "node_count": len(canon.nodes),
            "setup_count": len(canon.setup_tasks),
            "reveal_plan_count": len(canon.reveal_plans),
            "reader_question_count": len(canon.reader_questions),
        }
        self.orch._save_engine_artifact(
            "canon_health",
            artifact,
            chapter_id=ch,
            summary=(
                f"{artifact['phase']} canon health: "
                f"issues={artifact['issue_count']} debt={artifact['debt_score']}"
            ),
        )
        return artifact

    def _pipeline_chapter_number(self, chapter_id) -> int:
        if chapter_id is None or chapter_id == "":
            return 1
        if isinstance(chapter_id, int):
            return max(chapter_id, 1)
        if isinstance(chapter_id, float):
            return max(int(chapter_id), 1)
        text = str(chapter_id).strip()
        if text.isdigit():
            return max(int(text), 1)
        match = re.search(r"\d+", text)
        if match:
            return max(int(match.group(0)), 1)
        return 1

    def _pipeline_public_worldview_for_canon_health(self, context: Dict[str, Any]) -> Any:
        ctx = context or {}
        for key in ("worldviews", "worldview", "public_worldview", "world_rules", "rules"):
            value = ctx.get(key)
            if value:
                if isinstance(value, str):
                    try:
                        return json.loads(value)
                    except Exception:
                        return value
                return value
        return None

    def _pipeline_should_repair_canon_mirrors(self, context: Dict[str, Any]) -> bool:
        ctx = context or {}
        cfg = getattr(self.orch, "model_config", {}) or {}
        canon_cfg = cfg.get("canon_os") if isinstance(cfg, dict) else {}
        return bool(
            ctx.get("canon_auto_repair")
            or ctx.get("canon_repair_mirrors")
            or (isinstance(canon_cfg, dict) and canon_cfg.get("auto_repair_mirrors"))
        )

    def _pipeline_canon_postprocess(
        self,
        context: Dict[str, Any],
        chapter_output,
        chapter_id,
        character_names: list = None,
        canon_plan: Dict[str, Any] = None,
    ) -> dict:
        """Update Canon OS after a chapter and persist validation artifacts."""
        from ..world.canon_os import CanonOS
        from ..world.canon_update_extractor import LLMCanonUpdateExtractor, RuleCanonUpdateExtractor

        ch = self._pipeline_chapter_number(chapter_id)
        work_path = (context or {}).get("work_path") or (context or {}).get("project_path") or ""
        canon = CanonOS.load(work_path)
        content = getattr(chapter_output, "content", "") or ""
        extractor = RuleCanonUpdateExtractor()
        if self._pipeline_use_llm_canon_extractor(context):
            llm_fn = (
                self.orch._stage_llm_fn("canon_update")
                if hasattr(self.orch, "_stage_llm_fn")
                else getattr(self.orch, "_llm_fn", None)
            )
            extractor = LLMCanonUpdateExtractor(llm_fn=llm_fn, baseline=extractor)
        update = extractor.extract(canon, ch, content, character_names or [], canon_plan or {})
        plan_execution = canon.evaluate_plan_execution(canon_plan or {}, update)
        validation = canon.validate_chapter_text(ch, content)
        debt = canon.disclosure_debt(ch)
        health = canon.health_report(
            ch,
            public_worldview=self._pipeline_public_worldview_for_canon_health(context or {}),
        )
        if work_path:
            canon.save(work_path)
        artifact = {
            "chapter_id": ch,
            "update": update,
            "plan_execution": plan_execution,
            "validation": validation,
            "debt": debt,
            "health": health,
            "node_count": len(canon.nodes),
            "setup_count": len(canon.setup_tasks),
            "reveal_plan_count": len(canon.reveal_plans),
            "reader_question_count": len(canon.reader_questions),
            "characters": character_names or [],
        }
        self.orch._save_engine_artifact(
            "canon_postprocess",
            artifact,
            chapter_id=ch,
            summary=(
                f"score={validation.get('score', 0)} "
                f"passed={validation.get('passed', False)} "
                f"health_issues={len(health.get('issues') or [])}"
            ),
        )
        if validation.get("issues"):
            _logger.info(f"CanonOS: {validation.get('score')}/100 {validation.get('issues')[:3]}")
        return artifact

    def _pipeline_use_llm_canon_extractor(self, context: Dict[str, Any] = None) -> bool:
        ctx = context or {}
        cfg = getattr(self.orch, "model_config", {}) or {}
        canon_cfg = cfg.get("canon_os") if isinstance(cfg, dict) else {}
        return bool(
            ctx.get("canon_llm_extractor")
            or ctx.get("enable_llm_canon_extractor")
            or cfg.get("canon_llm_extractor")
            or cfg.get("enable_llm_canon_extractor")
            or (isinstance(canon_cfg, dict) and canon_cfg.get("llm_update_extractor"))
        )
