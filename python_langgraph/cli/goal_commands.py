"""Goal / context CLI command handlers for CliApp (mixin).

Interactive goal lifecycle (preview/plan/status/resume/confirm/cancel/history/
explain/constraints/verify) and context preview/snapshot commands. Split out of
cli/app.py (v7.3 P9) as a mixin; all methods use self, behavior is unchanged.
"""

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Dict


class GoalCommandsMixin:
    """Goal/context REPL commands, mixed into CliApp."""

    def preview_goal_plan(self, arg: str = ""):
        """Preview the GoalRunner plan without calling LLM."""
        if not self.has_work():
            print("未打开作品")
            return
        message = str(arg or "").strip()
        if not message:
            print("用法：/plan <目标>")
            return
        from ..agent_os import (
            AmbiguityGate,
            GoalInterpreter,
            ProjectStateSnapshot,
            build_goal_plan_preview,
        )

        context = self._build_context()
        goal_request = GoalInterpreter().interpret(message, context)
        gate = AmbiguityGate().decide(goal_request, ProjectStateSnapshot.from_context(context))
        plan = build_goal_plan_preview(message, context)
        print("GoalPlan 预览")
        print(f"目标：{plan.primary_goal}")
        print(f"目标类型：{goal_request.goal_type}")
        if goal_request.target_assets:
            print("目标资产：" + "、".join(goal_request.target_assets))
        if goal_request.operations:
            print("操作：" + "、".join(goal_request.operations))
        print(f"风险：{gate.risk_level}")
        if goal_request.constraints:
            print("约束：" + "、".join(goal_request.constraints))
        if goal_request.forbidden_actions:
            print("禁止：" + "、".join(goal_request.forbidden_actions))
        if gate.action != "execute":
            print(f"风险动作：{gate.action}")
            print(f"风险说明：{gate.message}")
        print(f"步骤：{len(plan.steps)}")
        for index, step in enumerate(plan.steps, start=1):
            deps = f" <- {', '.join(step.depends_on)}" if step.depends_on else ""
            source = f" [{step.source}]" if step.source else ""
            print(f"{index}. {step.intent}{source}{deps}")
        if plan.missing_prerequisites:
            print("缺失前置：" + "、".join(plan.missing_prerequisites))

    def manage_context(self, arg: str = ""):
        """Manage Context OS inspection commands."""
        parts = str(arg or "").split(maxsplit=1)
        action = parts[0].lower() if parts else "preview"
        rest = parts[1] if len(parts) > 1 else ""
        if action in ("help", "-h", "--help"):
            print("""
Context 命令：
  /context preview <目标>  预览本次任务会注入哪些上下文层，不调用 LLM
  /context export <目标>   导出本次 Context OS 快照，不调用 LLM
""")
            return
        if action in ("preview", "show", ""):
            self.preview_context(rest)
            return
        if action in ("export", "dump"):
            self.preview_context(rest, export_snapshot=True)
            return
        self.preview_context(arg)

    def preview_context(self, arg: str = "", export_snapshot: bool = False):
        """Preview Context OS packet layers without calling LLM."""
        if not self.has_work():
            print("未打开作品")
            return
        message = str(arg or "").strip()
        if not message:
            print("用法：/context preview <目标>")
            return
        stage, packet, metadata = self._build_context_preview_packet(message)
        _, _, metadata = packet.to_prompt_parts()

        print("Context OS 预览")
        print(f"stage: {metadata.get('stage')}")
        print(f"estimated_total: {metadata.get('total_estimated_tokens')} / {metadata.get('token_budget')} tokens")
        cache_hint = metadata.get("cache_hint") or {}
        if cache_hint.get("stable_prefix_key"):
            print(
                "stable_cache: "
                f"{str(cache_hint.get('stable_prefix_key'))[:12]} "
                f"({cache_hint.get('stable_estimated_tokens', 0)} tokens)"
            )
        for layer in metadata.get("layers") or []:
            print(
                f"- {layer.get('name')}: {layer.get('estimated_tokens')} tokens "
                f"(priority={layer.get('priority')}, source={layer.get('source', '')})"
            )
        if metadata.get("excluded_layers"):
            print("excluded: " + "、".join(str(item) for item in metadata.get("excluded_layers")))
        if metadata.get("truncated_layers"):
            print("truncated: " + "、".join(str(item) for item in metadata.get("truncated_layers")))
        if export_snapshot:
            path = self._export_context_snapshot(message, packet, metadata)
            print(f"已导出 Context OS 快照：{path}")

    def _build_context_preview_packet(self, message: str):
        from ..agent_os import GoalInterpreter, build_goal_plan_preview
        from ..context_os import ContextAssembler

        context = self._build_context()
        goal_request = GoalInterpreter().interpret(message, context)
        goal_plan = build_goal_plan_preview(message, context)
        context.update({
            "context_os_enabled": True,
            "goal_request": goal_request.to_dict(),
            "goal_plan": goal_plan.to_dict(),
            "goal_constraints": list(goal_request.constraints),
        })
        if goal_plan.steps:
            context["current_goal_step"] = goal_plan.steps[0].to_dict()
        stage = self._context_stage_from_goal(message, goal_request.to_dict(), goal_plan.to_dict())
        packet = ContextAssembler().build(stage, message, context, self.model_config)
        _, _, metadata = packet.to_prompt_parts()
        return stage, packet, metadata

    def _export_context_snapshot(self, message: str, packet, metadata: Dict[str, Any]) -> str:
        path = Path(self.work_path) / ".novel" / "context_os" / "last_preview.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0",
            "message": message,
            "metadata": metadata,
            "packet": packet.to_dict(),
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(path)

    def _context_stage_from_goal(self, message: str, goal_request: Dict[str, Any], goal_plan: Dict[str, Any]) -> str:
        text = str(message or "")
        assets = set(goal_request.get("target_assets") or [])
        primary = str(goal_plan.get("primary_goal") or "")
        if "canon_os" in assets or "hidden_truth" in assets or "隐藏" in text or primary == "update_canon":
            return "update_canon"
        if "worldview" in primary or "世界观" in text:
            return "worldview_generation"
        if primary == "write_chapter" or "chapter" in assets or any(key in text for key in ("写", "正文", "章节")):
            return "chapter_writing"
        return "planning"

    def manage_goal(self, arg: str = ""):
        """Manage GoalRunner checkpoints."""
        parts = str(arg or "").split(maxsplit=1)
        action = parts[0].lower() if parts else "status"
        rest = parts[1] if len(parts) > 1 else ""
        if action in ("help", "-h", "--help"):
            print("""
Goal 命令：
  /goal status       查看最近目标链路
  /goal resume       从最近失败/中断的目标链路继续
  /goal confirm      确认并执行高风险目标链路
  /goal cancel       取消最近目标链路
  /goal history      查看目标链路历史
  /goal explain      解释最近目标链路为什么这样拆分
  /goal constraints  查看最近目标链路约束
  /goal verify       查看最近目标验证结果
  /goal plan <目标>  预览目标链路，不调用 LLM
""")
            return
        if action in ("status", ""):
            self.show_goal_status()
            return
        if action in ("resume", "retry", "rerun"):
            self.resume_goal_run()
            return
        if action in ("confirm", "approve"):
            self.confirm_goal_run()
            return
        if action in ("cancel", "abort"):
            self.cancel_goal_run()
            return
        if action in ("history", "list"):
            self.show_goal_history()
            return
        if action == "explain":
            self.explain_goal_run()
            return
        if action in ("constraints", "constraint"):
            self.show_goal_constraints()
            return
        if action in ("verify", "verification"):
            self.verify_goal_run()
            return
        if action == "plan":
            self.preview_goal_plan(rest)
            return
        print("未知 /goal 操作：支持 status/resume/confirm/cancel/history/explain/constraints/verify/plan")

    def show_goal_status(self):
        """Show latest GoalRunner checkpoint."""
        if not self.has_work():
            print("未打开作品")
            return
        from ..agent_os import load_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标链路记录")
            return
        print("最近目标链路")
        print(f"状态：{checkpoint.get('status', '')}")
        if checkpoint.get("user_message"):
            print(f"目标：{checkpoint.get('user_message')}")
        steps = ((checkpoint.get("goal_plan") or {}).get("steps") or [])
        if steps:
            names = [str(step.get("intent", "")).strip() for step in steps if isinstance(step, dict)]
            if names:
                print("步骤：" + " → ".join(names))
        goal_request = checkpoint.get("goal_request") or {}
        if isinstance(goal_request, dict) and goal_request:
            if goal_request.get("goal_type"):
                print(f"目标类型：{goal_request.get('goal_type')}")
            assets = goal_request.get("target_assets") or []
            if assets:
                print("目标资产：" + "、".join(str(item) for item in assets))
            constraints = goal_request.get("constraints") or []
            if constraints:
                print("约束：" + "、".join(str(item) for item in constraints))
            forbidden = goal_request.get("forbidden_actions") or []
            if forbidden:
                print("禁止：" + "、".join(str(item) for item in forbidden))
            if goal_request.get("risk_level"):
                print(f"风险：{goal_request.get('risk_level')}")
        gate = checkpoint.get("goal_gate") or {}
        if isinstance(gate, dict) and gate:
            if gate.get("action"):
                print(f"风险动作：{gate.get('action')}")
            if gate.get("message"):
                print(f"风险说明：{gate.get('message')}")
        completed = checkpoint.get("completed_steps") or []
        skipped = checkpoint.get("skipped_steps") or []
        if completed:
            print("已完成：" + "、".join(str(item) for item in completed))
        if skipped:
            print("已跳过：" + "、".join(str(item) for item in skipped))
        if checkpoint.get("failed_step"):
            print(f"失败步骤：{checkpoint.get('failed_step')}")
        if checkpoint.get("last_error"):
            print(f"错误：{checkpoint.get('last_error')}")
        if checkpoint.get("_file"):
            print(f"文件：{checkpoint.get('_file')}")

    def resume_goal_run(self):
        """Resume latest failed/stale GoalRunner checkpoint."""
        if not self.has_work():
            print("未打开作品")
            return
        if not self.orchestrator:
            print("写作引擎未初始化，无法恢复")
            return
        from ..agent_os import load_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标链路记录可恢复")
            return
        if checkpoint.get("status") == "completed":
            print("最近目标链路已完成，无需恢复")
            return
        message = str(checkpoint.get("user_message") or "").strip()
        if not message:
            print("checkpoint 缺少目标文本，无法恢复")
            return
        print("正在恢复目标链路")
        print(f"目标：{message}")
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        result = self._run_agent_with_usage(loop, message, {
            "resume_goal_run": True,
            "resume_goal_checkpoint_path": checkpoint.get("_file", ""),
        })
        if result.success:
            output = result.output or {}
            content = output.get("raw_response") or output.get("content") or ""
            if content:
                print("-" * 60)
                print(content)
                print("-" * 60)
            self._print_metadata(result.metadata or {})
            self._refresh_work()
        else:
            print(f"恢复失败：{result.error or '未知错误'}")

    def confirm_goal_run(self):
        """Confirm and run the latest high-risk GoalRunner checkpoint."""
        if not self.has_work():
            print("未打开作品")
            return
        if not self.orchestrator:
            print("写作引擎未初始化，无法确认执行")
            return
        from ..agent_os import load_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标链路记录可确认")
            return
        status = checkpoint.get("status")
        # needs_clarification 也可由用户显式确认放行：确认即视为已澄清，
        # 否则低置信度链路只能重新输入而没有恢复出口。
        if status not in ("needs_confirmation", "needs_clarification"):
            print("最近目标链路不需要确认")
            return
        message = str(checkpoint.get("user_message") or "").strip()
        if not message:
            print("checkpoint 缺少目标文本，无法确认执行")
            return
        print("正在确认执行目标链路")
        print(f"目标：{message}")
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        result = self._run_agent_with_usage(loop, message, {
            "goal_confirmed": True,
            "goal_clarified": True,
            "resume_goal_checkpoint_path": checkpoint.get("_file", ""),
        })
        if result.success:
            output = result.output or {}
            content = output.get("raw_response") or output.get("content") or ""
            if content:
                print("-" * 60)
                print(content)
                print("-" * 60)
            self._print_metadata(result.metadata or {})
            self._refresh_work()
        else:
            print(f"确认执行失败：{result.error or '未知错误'}")

    def cancel_goal_run(self):
        """Cancel the latest GoalRunner checkpoint."""
        if not self.has_work():
            print("未打开作品")
            return
        from ..agent_os import ConversationMemory, load_goal_checkpoint, save_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标链路记录可取消")
            return
        payload = {k: v for k, v in checkpoint.items() if not str(k).startswith("_")}
        payload["status"] = "canceled"
        payload["last_error"] = "用户取消目标链路"
        save_goal_checkpoint(self.work_path, payload)
        memory = ConversationMemory.load(self.work_path)
        if memory.active_goal:
            memory.last_status = "canceled"
            memory.save()
        print("已取消目标链路")

    def show_goal_history(self):
        """Show GoalRunner checkpoint history."""
        if not self.has_work():
            print("未打开作品")
            return
        from ..agent_os import list_goal_checkpoints

        checkpoints = list_goal_checkpoints(self.work_path)
        if not checkpoints:
            print("暂无目标链路历史")
            return
        print("目标链路历史")
        for index, item in enumerate(checkpoints, start=1):
            label = Path(str(item.get("_file", ""))).name if item.get("_file") else "checkpoint"
            print(
                f"{index}. {item.get('status', '')} "
                f"{item.get('updated_at', '')} "
                f"{item.get('user_message', '')} "
                f"({label})"
            )

    def explain_goal_run(self):
        """Explain latest GoalRunner plan."""
        if not self.has_work():
            print("未打开作品")
            return
        from ..agent_os import load_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标链路记录可解释")
            return
        print("目标链路解释")
        plan = checkpoint.get("goal_plan") or {}
        if plan.get("rationale"):
            print(f"依据：{plan.get('rationale')}")
        gate = checkpoint.get("goal_gate") or {}
        if gate.get("message"):
            print(f"风险说明：{gate.get('message')}")
        reasons = gate.get("reasons") or []
        if reasons:
            print("风险原因：" + "、".join(str(item) for item in reasons))
        steps = plan.get("steps") or []
        for index, step in enumerate(steps, start=1):
            if not isinstance(step, dict):
                continue
            reason = f" — {step.get('reason')}" if step.get("reason") else ""
            deps = f" <- {', '.join(step.get('depends_on') or [])}" if step.get("depends_on") else ""
            print(f"{index}. {step.get('intent', '')}{deps}{reason}")

    def show_goal_constraints(self):
        """Show latest GoalRunner constraints and success criteria."""
        if not self.has_work():
            print("未打开作品")
            return
        from ..agent_os import load_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标链路约束")
            return
        request = checkpoint.get("goal_request") or {}
        print("目标约束")
        constraints = request.get("constraints") or []
        forbidden = request.get("forbidden_actions") or []
        success = request.get("success_criteria") or []
        print("约束：" + ("、".join(str(item) for item in constraints) if constraints else "无"))
        print("禁止：" + ("、".join(str(item) for item in forbidden) if forbidden else "无"))
        print("完成标准：" + ("、".join(str(item) for item in success) if success else "无"))

    def verify_goal_run(self):
        """Show latest GoalRunner verification result."""
        if not self.has_work():
            print("未打开作品")
            return
        from ..agent_os import load_goal_checkpoint

        checkpoint = load_goal_checkpoint(self.work_path)
        if not checkpoint:
            print("暂无目标验证结果")
            return
        verification = checkpoint.get("goal_verification") or {}
        if not verification:
            print("暂无目标验证结果")
            return
        print("目标验证")
        print(f"状态：{verification.get('status', '')}")
        for issue in verification.get("issues") or []:
            if isinstance(issue, dict):
                print(f"[{issue.get('code', '')}] {issue.get('message', '')}")
