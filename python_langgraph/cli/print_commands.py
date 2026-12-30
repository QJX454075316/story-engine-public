"""Print/format helper methods for CliApp (extracted as a mixin).

These are presentation-only static helpers (banner, metadata summary,
LLM usage report, duration formatting). They carry no state and are
resolved on CliApp via MRO.
"""

from typing import Any, Dict


class PrintHelpersMixin:
    """Terminal print/format helpers for CliApp."""

    @staticmethod
    def _usage_totals_for_print(usage: Dict[str, Any]) -> Dict[str, Any]:
        if "total" not in (usage or {}):
            return usage or {}
        total = dict((usage or {}).get("total") or {})
        total["providers"] = (usage or {}).get("providers") or {}
        total["models"] = (usage or {}).get("models") or {}
        return total

    @staticmethod
    def _print_metadata(meta: Dict):
        tasks_done = meta.get("tasks_completed", meta.get("completed_tasks", 0))
        tasks_total = meta.get("tasks_total", meta.get("total_tasks", 0))
        if tasks_total > 0:
            print(f"任务：{tasks_done}/{tasks_total}")

        goal_total = meta.get("goal_steps_total", 0)
        if goal_total:
            goal_done = meta.get("goal_steps_completed", 0)
            print(f"目标链路：{goal_done}/{goal_total}")
            steps = (((meta.get("goal_plan") or {}).get("steps")) or [])
            step_names = [str(step.get("intent", "")).strip() for step in steps if isinstance(step, dict)]
            if step_names:
                print("目标步骤：" + " → ".join(step_names))
            skipped_steps = [str(item).strip() for item in (meta.get("goal_skipped_steps") or []) if str(item).strip()]
            if skipped_steps:
                print("已跳过：" + "、".join(skipped_steps))

        stage_count = meta.get("pipeline_stage_count", 0)
        if stage_count:
            chapter_id = meta.get("chapter_id")
            suffix = f"（第{chapter_id}章）" if chapter_id else ""
            print(f"章节链路：{stage_count} 个阶段{suffix}")
            total_ms = meta.get("pipeline_total_duration_ms")
            slowest = meta.get("pipeline_slowest_stage")
            if total_ms is not None and slowest:
                print(f"链路耗时：{PrintHelpersMixin._format_duration_ms(total_ms)}，最慢阶段：{slowest}")
            issue_count = meta.get("pipeline_issue_count", 0)
            if issue_count:
                print(f"链路告警：{issue_count} 个")
                for issue in (meta.get("pipeline_issues") or [])[:3]:
                    code = issue.get("code", "unknown")
                    severity = issue.get("severity", "warning")
                    message = str(issue.get("message", "")).strip()
                    suffix = f"：{message}" if message else ""
                    print(f"  - [{severity}] {code}{suffix}")
                if issue_count > 3:
                    print(f"  - 还有 {issue_count - 3} 个告警未显示")
        generation_mode = meta.get("generation_mode")
        if generation_mode:
            reasons = meta.get("generation_mode_reason") or []
            reason_text = f"（{'; '.join(reasons[:3])}）" if reasons else ""
            print(f"生成模式：{generation_mode}{reason_text}")
        budget = meta.get("budget") or {}
        if budget.get("budget_enabled"):
            remaining = budget.get("remaining_tokens")
            per_chapter = budget.get("per_remaining_chapter_budget")
            print(
                "预算："
                f"{budget.get('used_tokens', 0)}/{budget.get('total_budget', 0)} tokens 已用，"
                f"剩余 {remaining}，压力 {budget.get('pressure')}"
            )
            if per_chapter is not None:
                print(f"剩余单章均摊：{per_chapter} tokens，当前预计：{budget.get('estimated_tokens')} tokens")

    @staticmethod
    def _format_duration_ms(value) -> str:
        try:
            ms = float(value or 0)
        except (TypeError, ValueError):
            return "0ms"
        if ms >= 1000:
            return f"{ms / 1000:.2f}s"
        return f"{ms:.0f}ms"

    @staticmethod
    def _print_llm_usage(totals: Dict, title: str = "LLM 用量"):
        totals = totals or {}
        print(
            f"{title}："
            f"{totals.get('call_count', 0)} 次调用，"
            f"{totals.get('total_tokens', 0)} tokens，"
            f"耗时 {PrintHelpersMixin._format_duration_ms(totals.get('total_duration_ms', 0))}"
        )
        if totals.get("input_tokens") or totals.get("output_tokens"):
            print(
                f"输入 {totals.get('input_tokens', 0)} / "
                f"输出 {totals.get('output_tokens', 0)} tokens"
            )
        if totals.get("cached_input_tokens"):
            print(f"缓存命中 {totals.get('cached_input_tokens', 0)} input tokens")
        providers = totals.get("providers") or {}
        if providers:
            top = sorted(
                providers.items(),
                key=lambda item: item[1].get("total_tokens", 0),
                reverse=True,
            )[:3]
            for provider, item in top:
                cached = item.get("cached_input_tokens", 0)
                cached_part = f"缓存 {cached}，" if cached else ""
                print(
                    f"  - {provider}: {item.get('call_count', 0)} 次，"
                    f"{item.get('total_tokens', 0)} tokens，{cached_part}"
                    f"{PrintHelpersMixin._format_duration_ms(item.get('total_duration_ms', 0))}"
                )

    @staticmethod
    def _print_banner():
        print(r"""
╔══════════════════════════════════════════════╗
║        Story Engine CLI v1.0                 ║
╚══════════════════════════════════════════════╝""")
