"""
Autonomous Scheduler — background scheduling engine for autonomous story progression.
Runs in a daemon thread with its own asyncio event loop, checking conditions
and triggering narrative runtime loop ticks.
"""

import asyncio
import json
import threading
import uuid
from typing import Dict, List, Optional, Callable, Any
from dataclasses import dataclass, field
from datetime import datetime
from .core.logger import get_logger as _get_logger
_logger = _get_logger("autonomous_scheduler")



# ============================================================
# Dataclass
# ============================================================

@dataclass
class ScheduledTask:
    """A scheduled task with condition-based triggering."""
    id: str = ""
    work_id: str = ""
    task_type: str = "loop_tick"  # loop_tick, check_conflicts, consolidate_memory, reflect_all, check_goal_progress
    interval_seconds: int = 300
    condition: Optional[dict] = None   # e.g. {"type": "tension_below", "value": 30}
    last_run: Optional[str] = None
    next_run: Optional[str] = None
    enabled: bool = True
    created_at: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id, "work_id": self.work_id, "task_type": self.task_type,
            "interval_seconds": self.interval_seconds, "condition": self.condition,
            "last_run": self.last_run, "next_run": self.next_run,
            "enabled": self.enabled, "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ScheduledTask":
        return cls(
            id=d.get("id", ""), work_id=d.get("work_id", ""),
            task_type=d.get("task_type", "loop_tick"),
            interval_seconds=d.get("interval_seconds", 300),
            condition=d.get("condition"),
            last_run=d.get("last_run"), next_run=d.get("next_run"),
            enabled=d.get("enabled", True), created_at=d.get("created_at", ""),
        )


# ============================================================
# Condition evaluator
# ============================================================

def evaluate_condition(condition: Optional[dict], story_state,
                       work_id: str = "", orchestrator=None) -> bool:
    """Evaluate a condition dict against current story state."""
    if condition is None:
        return True

    cond_type = condition.get("type", "always")

    if cond_type == "always":
        return True

    elif cond_type == "tension_below":
        value = condition.get("value", 30)
        return getattr(story_state, "tension", 50) < value

    elif cond_type == "tension_above":
        value = condition.get("value", 70)
        return getattr(story_state, "tension", 50) > value

    elif cond_type == "chapter_count_below":
        value = condition.get("value", 10)
        return getattr(story_state, "chapter_count", 0) < value

    elif cond_type == "and":
        subs = condition.get("conditions", [])
        return all(evaluate_condition(c, story_state, work_id, orchestrator) for c in subs)

    elif cond_type == "or":
        subs = condition.get("conditions", [])
        return any(evaluate_condition(c, story_state, work_id, orchestrator) for c in subs)

    return True


# ============================================================
# AutonomousScheduler
# ============================================================

class AutonomousScheduler:
    """
    Background scheduler that runs in a daemon thread with its own asyncio event loop.
    Checks conditions and triggers narrative operations.
    """

    def __init__(self, orchestrator=None, db=None):
        """
        Args:
            orchestrator: AgentOrchestrator instance (for accessing runtime_loop, memory, etc.)
            db: WorldStateDB instance (for persisting results)
        """
        self.orchestrator = orchestrator
        self.db = db
        self._tasks: Dict[str, ScheduledTask] = {}
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._running = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    # ================================================================
    # Task management
    # ================================================================

    def add_task(self, task: ScheduledTask) -> str:
        if not task.id:
            task.id = f"sched_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
        if not task.created_at:
            task.created_at = datetime.now().isoformat()
        self._tasks[task.id] = task
        return task.id

    def remove_task(self, task_id: str) -> bool:
        if task_id in self._tasks:
            del self._tasks[task_id]
            return True
        return False

    def get_task(self, task_id: str) -> Optional[ScheduledTask]:
        return self._tasks.get(task_id)

    def list_tasks(self, work_id: Optional[str] = None) -> List[dict]:
        tasks = list(self._tasks.values())
        if work_id:
            tasks = [t for t in tasks if t.work_id == work_id]
        return [t.to_dict() for t in tasks]

    def add_default_tasks(self, work_id: str) -> List[str]:
        """Create sensible default tasks for a work."""
        ids = []

        # Tick when tension is low
        tid = self.add_task(ScheduledTask(
            work_id=work_id, task_type="loop_tick",
            interval_seconds=300,
            condition={"type": "tension_below", "value": 20},
        ))
        ids.append(tid)

        # Check conflicts periodically
        tid = self.add_task(ScheduledTask(
            work_id=work_id, task_type="check_conflicts",
            interval_seconds=600,
            condition={"type": "always"},
        ))
        ids.append(tid)

        # Consolidate memory periodically
        tid = self.add_task(ScheduledTask(
            work_id=work_id, task_type="consolidate_memory",
            interval_seconds=900,
            condition={"type": "always"},
        ))
        ids.append(tid)

        # Reflect on characters periodically
        tid = self.add_task(ScheduledTask(
            work_id=work_id, task_type="reflect_all",
            interval_seconds=1800,
            condition={"type": "always"},
        ))
        ids.append(tid)

        # Check goal progress
        tid = self.add_task(ScheduledTask(
            work_id=work_id, task_type="check_goal_progress",
            interval_seconds=600,
            condition={"type": "always"},
        ))
        ids.append(tid)

        # Run the publish queue（hook 未接线时 _execute_publish_chapter 静默跳过；
        # 时间表 enabled=False 时 tick 直接 idle，所以常驻登记是安全的）
        tid = self.add_task(ScheduledTask(
            work_id=work_id, task_type="publish_chapter",
            interval_seconds=300,
            condition={"type": "always"},
        ))
        ids.append(tid)

        return ids

    # ================================================================
    # Start / Stop
    # ================================================================

    def start(self) -> bool:
        if self._running:
            return False
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="autonomous-scheduler")
        self._thread.start()
        _logger.info("Started")
        return True

    def stop(self) -> bool:
        if not self._running:
            return False
        self._stop_event.set()
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        _logger.info("Stopped")
        return True

    def is_running(self) -> bool:
        return self._running

    def get_status(self) -> dict:
        return {
            "running": self._running,
            "task_count": len(self._tasks),
            "tasks": self.list_tasks(),
        }

    # ================================================================
    # Main scheduler loop (runs in background thread)
    # ================================================================

    def _run_loop(self) -> None:
        """Background thread entry point. Creates its own asyncio event loop."""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._scheduler_loop())
        except Exception as e:
            _logger.error(f"Loop error: {e}")
        finally:
            self._loop.close()
            self._loop = None

    async def _scheduler_loop(self) -> None:
        """Iterate tasks, check conditions, execute if due."""
        while not self._stop_event.is_set():
            now = datetime.now()

            for task in list(self._tasks.values()):
                if not task.enabled:
                    continue
                # Check if it's time
                if task.next_run:
                    try:
                        next_time = datetime.fromisoformat(task.next_run)
                        if now < next_time:
                            continue
                    except (ValueError, TypeError):
                        pass

                # Check condition
                try:
                    story_state = None
                    if self.orchestrator:
                        try:
                            story_state = self.orchestrator.story_state
                        except Exception:
                            pass

                    if evaluate_condition(task.condition, story_state, task.work_id, self.orchestrator):
                        await self._execute_task(task)
                except Exception as e:
                    _logger.error(f"Task {task.id} error: {e}")

                # Schedule next run
                task.last_run = now.isoformat()
                task.next_run = datetime.fromtimestamp(
                    now.timestamp() + task.interval_seconds
                ).isoformat()

            # Sleep between cycles
            for _ in range(50):  # 5 seconds with 0.1s checks for stop signal
                if self._stop_event.is_set():
                    break
                await asyncio.sleep(0.1)

    # ================================================================
    # Task execution
    # ================================================================

    async def _execute_task(self, task: ScheduledTask) -> None:
        if not self.orchestrator:
            return

        orch = self.orchestrator

        if task.task_type == "loop_tick":
            await self._execute_loop_tick(task)

        elif task.task_type == "check_conflicts":
            await self._execute_check_conflicts(task)

        elif task.task_type == "consolidate_memory":
            await self._execute_consolidate_memory(task)

        elif task.task_type == "reflect_all":
            await self._execute_reflect_all(task)

        elif task.task_type == "check_goal_progress":
            await self._execute_check_goal_progress(task)

        elif task.task_type == "publish_chapter":
            await self._execute_publish_chapter(task)

    async def _execute_publish_chapter(self, task: ScheduledTask) -> None:
        """跑一轮发布调度（publishing/scheduler_hook.PublishSchedulerHook）。

        hook 由 M6 接线挂到 orchestrator.publish_hook；未挂载时静默跳过。
        tick 内部是 sync Playwright，不能在本 asyncio 线程直接调用，
        必须丢到 executor 线程。
        """
        hook = getattr(self.orchestrator, "publish_hook", None)
        if hook is None:
            _logger.info("publish_chapter: no publish_hook attached, skip")
            return
        try:
            result = await asyncio.get_event_loop().run_in_executor(
                None, hook.tick, task.work_id)
            if self.db:
                self.db.log_scheduler_event(
                    task.work_id, "publish_chapter", "completed",
                    str((result or {}).get("action", ""))[:200])
        except Exception as e:
            _logger.error(f"publish_chapter failed: {e}")
            if self.db:
                try:
                    self.db.log_scheduler_event(
                        task.work_id, "publish_chapter", "failed", str(e)[:200])
                except Exception:
                    pass

    async def _execute_loop_tick(self, task: ScheduledTask) -> None:
        try:
            loop = self.orchestrator.runtime_loop
            result = await loop.tick(auto_mode=True)
            ok = result.get("success", False)
            _logger.info(f"loop_tick completed: {ok}")

            # Persist to scheduler_log
            if self.db:
                try:
                    self.db.log_scheduler_event(
                        task.work_id, "loop_tick",
                        "completed" if ok else "failed",
                        str(result.get("content", ""))[:200] if ok else str(result.get("error", ""))[:200],
                    )
                except Exception as e:
                    _logger.error(f"log_scheduler_event error: {e}")

            # Persist generated content to SQLite
            if ok and self.orchestrator:
                try:
                    content = result.get("content", "")
                    summary = result.get("summary", "")
                    if content and hasattr(self.orchestrator, 'work_id'):
                        orch = self.orchestrator
                        db = orch.world_state_db
                        chapter_count = db.get_chapter_count(orch.work_id)
                        # upsert：order 由 chapter_count + 1 推出，删过章就会重算
                        # 出已占用的槽位，纯 INSERT 会留下重复行。
                        db.upsert_chapter_record(
                            work_id=orch.work_id,
                            title=f"自动生成第{chapter_count + 1}章",
                            summary=summary,
                            content_preview=content[:500] if content else "",
                            word_count=len(content) if content else 0,
                            chapter_order=chapter_count + 1,
                        )
                        _logger.info(f"Auto-generated chapter persisted as #{chapter_count + 1}")
                except Exception as e:
                    _logger.error(f"persist chapter error: {e}")
        except Exception as e:
            _logger.error(f"loop_tick failed: {e}")

    async def _execute_check_conflicts(self, task: ScheduledTask) -> None:
        try:
            cm = self.orchestrator.conflict_manager
            escalated = cm.check_escalation_triggers(task.work_id, self.orchestrator.story_state)
            if escalated:
                _logger.info(f"Auto-escalated {len(escalated)} conflicts")
                if self.db:
                    self.db.log_scheduler_event(task.work_id, "check_conflicts", "completed",
                        f"Escalated {len(escalated)} conflicts")
            new_conflicts = cm.detect_and_create_conflicts(task.work_id)
            if new_conflicts:
                _logger.info(f"Auto-created {len(new_conflicts)} new conflicts")
                if self.db:
                    self.db.log_scheduler_event(task.work_id, "check_conflicts", "completed",
                        f"Created {len(new_conflicts)} new conflicts")
        except Exception as e:
            _logger.error(f"check_conflicts failed: {e}")
            if self.db:
                try:
                    self.db.log_scheduler_event(task.work_id, "check_conflicts", "failed", str(e)[:200])
                except:
                    pass

    async def _execute_consolidate_memory(self, task: ScheduledTask) -> None:
        try:
            mm = self.orchestrator.memory_manager
            stats = mm.consolidate()
            epi = stats.get("episodic_stored", 0)
            sem = stats.get("semantic_stored", 0)
            if epi > 0 or sem > 0:
                _logger.info(f"Memory consolidated: episodic={epi}, semantic={sem}")
                if self.db:
                    self.db.log_scheduler_event(task.work_id, "consolidate_memory", "completed",
                        f"Episodic: {epi}, Semantic: {sem}")
        except Exception as e:
            _logger.error(f"consolidate_memory failed: {e}")

    async def _execute_reflect_all(self, task: ScheduledTask) -> None:
        try:
            mm = self.orchestrator.memory_manager
            chars = []
            try:
                ss = self.orchestrator.story_state
                if hasattr(ss, 'character_states'):
                    chars = list(ss.character_states.keys())[:5]
            except Exception:
                pass
            if chars:
                reflections = mm.reflect_all(chars)
                _logger.info(f"Generated {len(reflections)} reflections")
                if self.db:
                    self.db.log_scheduler_event(task.work_id, "reflect_all", "completed",
                        f"{len(reflections)} reflections for {len(chars)} characters")
        except Exception as e:
            _logger.error(f"reflect_all failed: {e}")

    async def _execute_check_goal_progress(self, task: ScheduledTask) -> None:
        try:
            gm = self.orchestrator.goal_manager
            all_goals = gm.get_all_work_goals(task.work_id)
            stalled = [g for g in all_goals
                       if g.status == "active" and g.progress < 0.3
                       and g.updated_at and
                       (datetime.now() - datetime.fromisoformat(g.updated_at)).total_seconds() > 3600]
            if stalled:
                _logger.info(f"{len(stalled)} stalled goals detected")
                if self.db:
                    self.db.log_scheduler_event(task.work_id, "check_goal_progress", "completed",
                        f"{len(stalled)} stalled goals, {len(all_goals)} total active")
        except Exception as e:
            _logger.error(f"check_goal_progress failed: {e}")
