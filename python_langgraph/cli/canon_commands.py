"""Canon management CLI command for CliApp (mixin).

The `manage_canon` REPL command (canon extract/list/debt/audit/etc). Split out
of cli/app.py (v7.3 P9) as a mixin; uses self (helpers _safe_int /
_parse_chapter_window stay on CliApp, resolved via MRO). Behavior unchanged.
"""

import json
from pathlib import Path


class CanonCommandsMixin:
    """Canon REPL command, mixed into CliApp."""

    def manage_canon(self, arg: str = ""):
        """Manage Canon OS facts and setup-payoff tasks for the current work."""
        if not self.has_work():
            print("未打开作品")
            return

        from ..world.canon_os import CanonOS

        canon = CanonOS.load(self.work_path)
        parts = arg.split(maxsplit=1) if arg else []
        action = parts[0].lower() if parts else "list"
        rest = parts[1] if len(parts) > 1 else ""

        if action in ("help", "-h", "--help"):
            print("""
Canon OS 命令：
  /canon list
  /canon add <类型> <标题> | <真实设定> | <公开表象> | <揭示起止章> | <禁止提前章>
  /canon setup <canon_id> <类型> <铺设内容> | <埋设章> | <兑现起止章>
  /canon reveal <canon_id> <开始章> <结束章>
  /canon question list
  /canon question add <问题> | <打开章> | <回答起止章> | <canon_id>
  /canon question resolve <question_id> <章节> | <回答摘要>
  /canon plan <章节> [writer|planner]
  /canon health [章节]
  /canon repair
  /canon sync-check           对账 workspace 章节与 SQLite 索引
  /canon sync-repair --chapters  从章节 JSON 修复 SQLite 索引

例：
  /canon add hidden_world 世界本质 | 表面是修仙大陆，真实是灵魂筛选系统 | 灵气衰退被认为是天道周期 | 40-80 | 35
  /canon setup canon_xxx rule_setup 突破失败者会遗忘童年 | 3 | 30-50
""")
            return

        if action in ("list", ""):
            if not canon.nodes:
                print("暂无 Canon 节点")
                return
            for node in sorted(canon.nodes.values(), key=lambda n: (-n.importance, n.id)):
                window = ""
                if node.disclosure_window_start or node.disclosure_window_end:
                    window = f" reveal:{node.disclosure_window_start}-{node.disclosure_window_end}"
                print(
                    f"{node.id} [{node.canon_type}/{node.status}] "
                    f"{node.title}{window} setups:{len(node.setup_task_ids)}"
                )
            debt = canon.disclosure_debt(10**9)
            print(
                f"债务：active={debt['active_nodes']} "
                f"overdue_truth={debt['overdue_nodes']} "
                f"overdue_setup={debt['overdue_setups']} "
                f"overdue_question={debt.get('overdue_reader_questions', 0)} "
                f"score={debt['debt_score']}"
            )
            return

        if action == "health":
            chapter = self._safe_int(rest.strip(), 10**9)
            public_worldview = None
            worldview_path = Path(self.work_path) / "worldviews.json"
            if worldview_path.exists():
                try:
                    public_worldview = json.loads(worldview_path.read_text(encoding="utf-8"))
                except Exception:
                    public_worldview = worldview_path.read_text(encoding="utf-8", errors="ignore")
            report = canon.health_report(chapter, public_worldview=public_worldview)
            summary = report.get("summary") or {}
            debt = report.get("debt") or {}
            print("Canon OS 健康检查")
            print(
                f"节点:{summary.get('nodes', 0)} 铺设:{summary.get('setup_tasks', 0)} "
                f"揭示计划:{summary.get('reveal_plans', 0)} 读者问题:{summary.get('reader_questions', 0)} "
                f"认知:{summary.get('knowledge', 0)}"
            )
            print(
                f"债务: active={debt.get('active_nodes', 0)} "
                f"overdue_truth={debt.get('overdue_nodes', 0)} "
                f"overdue_setup={debt.get('overdue_setups', 0)} "
                f"overdue_question={debt.get('overdue_reader_questions', 0)} "
                f"score={debt.get('debt_score', 0)}"
            )
            issues = report.get("issues") or []
            if not issues:
                print("状态正常")
            else:
                for item in issues[:20]:
                    print(f"- [{item.get('level')}] {item.get('code')}: {item.get('message')}")
                if len(issues) > 20:
                    print(f"- 还有 {len(issues) - 20} 个问题未显示")
            return

        if action in ("sync-check", "sync_check"):
            from ..storage_sync import sync_check, write_manifest, format_report
            report = sync_check(self.work_path)
            print(format_report(report))
            write_manifest(self.work_path, report)
            return

        if action in ("sync-repair", "sync_repair"):
            target = rest.strip().lstrip("-").lower()
            if target and target not in ("chapters", "chapter"):
                print(f"未知修复目标：{rest.strip()}（当前仅支持 --chapters）")
                return
            from ..storage_sync import (
                sync_repair_chapters, sync_check, write_manifest,
            )
            repair = sync_repair_chapters(self.work_path)
            print(
                f"章节索引修复：新增 {repair.created}，更新 {repair.updated}，"
                f"跳过 {repair.skipped}"
            )
            for line in repair.details[:20]:
                print(f"- {line}")
            write_manifest(self.work_path, sync_check(self.work_path))
            return

        if action == "repair":
            result = canon.repair_mirrors()
            canon.save(self.work_path)
            print(
                "已修复 Canon 派生镜像："
                f"linked_setup_tasks={result.get('linked_setup_tasks', 0)} "
                f"reveal_plans_created={result.get('reveal_plans_created', 0)}"
            )
            return

        if action == "plan":
            bits = rest.split()
            chapter = self._safe_int(bits[0] if bits else 1, 1)
            mode = (bits[1].lower() if len(bits) > 1 else "writer")
            if mode == "planner":
                text = canon.build_planner_context(chapter)
            else:
                text = canon.build_writer_context(chapter)
            print(text or "本章暂无 Canon OS 注入内容")
            return

        if action == "question":
            q_parts = rest.split(maxsplit=1) if rest else []
            q_action = q_parts[0].lower() if q_parts else "list"
            q_rest = q_parts[1] if len(q_parts) > 1 else ""
            if q_action in ("list", ""):
                if not canon.reader_questions:
                    print("暂无读者问题")
                    return
                for item in sorted(canon.reader_questions.values(), key=lambda q: (-q.urgency, q.id)):
                    window = ""
                    if item.expected_answer_start or item.expected_answer_end:
                        window = f" answer:{item.expected_answer_start}-{item.expected_answer_end}"
                    print(f"{item.id} [{item.status}/u{item.urgency}] {item.question}{window}")
                return
            if q_action == "add":
                fields = [x.strip() for x in q_rest.split("|")]
                if not fields or not fields[0]:
                    print("用法：/canon question add <问题> | <打开章> | <回答起止章> | <canon_id>")
                    return
                question = fields[0]
                opened = self._safe_int(fields[1] if len(fields) > 1 else 0)
                start, end = self._parse_chapter_window(fields[2] if len(fields) > 2 else "")
                canon_id = fields[3] if len(fields) > 3 else ""
                item = canon.register_reader_question(
                    question=question,
                    opened_chapter=opened,
                    canon_id=canon_id,
                    expected_answer_start=start,
                    expected_answer_end=end,
                )
                canon.save(self.work_path)
                print(f"已新增读者问题：{item.id}")
                return
            if q_action == "resolve":
                head, *fields = [x.strip() for x in q_rest.split("|")]
                bits = head.split(maxsplit=1)
                if len(bits) < 2:
                    print("用法：/canon question resolve <question_id> <章节> | <回答摘要>")
                    return
                question_id = bits[0]
                chapter = self._safe_int(bits[1])
                summary = fields[0] if fields else ""
                if not canon.resolve_reader_question(question_id, chapter, summary):
                    print(f"未找到读者问题：{question_id}")
                    return
                canon.save(self.work_path)
                print(f"已解决读者问题：{question_id}")
                return
            print("未知 question 操作：支持 list/add/resolve")
            return

        if action == "add":
            if "|" not in rest:
                print("用法：/canon add <类型> <标题> | <真实设定> | <公开表象> | <揭示起止章> | <禁止提前章>")
                return
            head, *fields = [x.strip() for x in rest.split("|")]
            head_parts = head.split(maxsplit=1)
            canon_type = head_parts[0] if head_parts else "plot_fact"
            title = head_parts[1] if len(head_parts) > 1 else canon_type
            actual = fields[0] if fields else ""
            public = fields[1] if len(fields) > 1 else ""
            start, end = self._parse_chapter_window(fields[2] if len(fields) > 2 else "")
            forbidden = self._safe_int(fields[3] if len(fields) > 3 else 0)
            node = canon.register_node(
                title=title,
                actual_canon=actual,
                canon_type=canon_type,
                public_surface=public,
                importance=10 if canon_type in ("hidden_world", "world_rule") else 5,
                disclosure_window_start=start,
                disclosure_window_end=end,
                forbidden_before_chapter=forbidden,
            )
            canon.save(self.work_path)
            print(f"已新增 Canon：{node.id} [{node.canon_type}] {node.title}")
            return

        if action == "setup":
            head, *fields = [x.strip() for x in rest.split("|")]
            head_parts = head.split(maxsplit=2)
            if len(head_parts) < 3:
                print("用法：/canon setup <canon_id> <类型> <铺设内容> | <埋设章> | <兑现起止章>")
                return
            canon_id, setup_type, content = head_parts
            if canon_id not in canon.nodes:
                print(f"未找到 Canon：{canon_id}")
                return
            plant = self._safe_int(fields[0] if fields else 0)
            start, end = self._parse_chapter_window(fields[1] if len(fields) > 1 else "")
            task = canon.create_setup_task(
                canon_id,
                content=content,
                setup_type=setup_type,
                plant_chapter=plant,
                payoff_window_start=start,
                payoff_window_end=end,
            )
            canon.save(self.work_path)
            print(f"已新增铺设：{task.id} -> {canon_id}")
            return

        if action == "reveal":
            bits = rest.split()
            if len(bits) < 3:
                print("用法：/canon reveal <canon_id> <开始章> <结束章>")
                return
            canon_id = bits[0]
            node = canon.nodes.get(canon_id)
            if not node:
                print(f"未找到 Canon：{canon_id}")
                return
            node.disclosure_window_start = self._safe_int(bits[1])
            node.disclosure_window_end = self._safe_int(bits[2])
            canon.create_reveal_plan(
                canon_id,
                start_chapter=node.disclosure_window_start,
                end_chapter=node.disclosure_window_end,
                target_progress=100.0,
            )
            canon.save(self.work_path)
            print(f"已设置揭示窗口：{canon_id} 第{node.disclosure_window_start}-{node.disclosure_window_end}章")
            return

        print(f"未知 /canon 操作：{action}，输入 /canon help 查看用法")
