"""
AutoLearning / TrajectoryRecorder — v6.5: 记录 Agent 全链路行为数据

9-field trajectory recording:
  UserInput → Intent → Genre → Goal → TaskPlan → Workflow → Execution → CriticScore → UserFeedback
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Any
from datetime import datetime
import json, os, time


@dataclass
class IntentRecord:
    timestamp: str = ""
    user_input: str = ""
    detected_domain: str = ""
    detected_action: str = ""
    detected_confidence: float = 0.0
    llm_success: bool = True
    model_used: str = ""


@dataclass
class ExecutionRecord:
    """v6.5: Full trajectory record with 9 fields"""
    record_id: str = ""
    user_input: str = ""                                   # Field 1
    intent_record: Optional[IntentRecord] = None            # Field 2
    genre_result: Optional[Dict] = None                     # Field 3
    goal_result: Optional[Dict] = None                      # Field 4
    task_plan: Optional[Dict] = None                        # Field 5
    workflow: Optional[Dict] = None                         # Field 6
    tasks_executed: List[str] = field(default_factory=list) # Field 7
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    total_duration_ms: int = 0
    critic_score: Optional[float] = None                    # Field 8
    critic_feedback: str = ""
    user_satisfaction: Optional[float] = None               # Field 9
    user_feedback_text: str = ""
    error: str = ""


class IntentDataset:

    def __init__(self, storage_path: str, filename: str = "trajectory.jsonl"):
        self._path = os.path.join(storage_path, filename)
        os.makedirs(os.path.dirname(self._path), exist_ok=True)

    def append(self, record: ExecutionRecord) -> None:
        with open(self._path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record), default=str, ensure_ascii=False) + "\n")

    def query(self, limit: int = 100) -> List[Dict]:
        results = []
        if not os.path.exists(self._path):
            return results
        with open(self._path, "r", encoding="utf-8") as f:
            for line in f:
                results.append(json.loads(line.strip()))
                if len(results) >= limit:
                    break
        return results

    def export_training_set(self, output_path: str) -> int:
        records = self.query(limit=100000)
        if not records:
            return 0
        with open(output_path, "w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return len(records)

    def get_statistics(self) -> Dict[str, Any]:
        records = self.query(limit=10000)
        if not records:
            return {"total": 0}
        actions = {}
        scores = []
        for r in records:
            ir = r.get("intent_record", {})
            a = ir.get("detected_action", "unknown")
            actions[a] = actions.get(a, 0) + 1
            cs = r.get("critic_score")
            if cs is not None:
                scores.append(cs)
        return {
            "total": len(records),
            "action_distribution": actions,
            "avg_critic_score": sum(scores) / len(scores) if scores else 0,
        }


class TrajectoryRecorder:
    """v6.5: Full-link trajectory recorder with 9-field recording."""

    def __init__(self, storage_path: str):
        self.dataset = IntentDataset(storage_path, "trajectory.jsonl")
        self._current: Optional[ExecutionRecord] = None
        self._start_time: float = 0.0

    def start_trace(self, user_input: str, intent_result: Any) -> str:
        rid = f"trace_{int(time.time() * 1000)}"
        self._start_time = time.time()
        self._current = ExecutionRecord(
            record_id=rid, user_input=user_input,
            intent_record=IntentRecord(
                timestamp=datetime.now().isoformat(), user_input=user_input,
                detected_domain=str(getattr(intent_result, 'domain', '')),
                detected_action=getattr(intent_result, 'action', ''),
                detected_confidence=getattr(intent_result, 'confidence', 0.0),
            ),
        )
        return rid

    def record_intent(self, intent_result: Any) -> None:
        if self._current:
            self._current.intent_record = IntentRecord(
                timestamp=datetime.now().isoformat(), user_input=self._current.user_input,
                detected_domain=str(getattr(intent_result, 'domain', '')),
                detected_action=getattr(intent_result, 'action', ''),
                detected_confidence=getattr(intent_result, 'confidence', 0.0),
            )

    def record_genre(self, genre_result: Any) -> None:
        if self._current and genre_result:
            self._current.genre_result = {
                "primary_genre": str(getattr(genre_result, 'primary_genre', '')),
                "secondary_genres": [str(s) for s in getattr(genre_result, 'secondary_genres', [])],
                "confidence": getattr(genre_result, 'confidence', 0.0),
            }

    def record_goal(self, goal_result: Any) -> None:
        if self._current and goal_result:
            self._current.goal_result = {
                "goal_type": getattr(goal_result, 'goal_type', ''),
                "genre_hint": getattr(goal_result, 'genre_hint', ''),
                "estimated_volume": getattr(goal_result, 'estimated_volume', ''),
                "estimated_chapters": getattr(goal_result, 'estimated_chapters', 0),
                "subtasks": getattr(goal_result, 'subtasks', []),
            }

    def record_task_plan(self, task_plan: Any) -> None:
        if self._current and task_plan:
            self._current.task_plan = {
                "intent": getattr(task_plan, 'intent', ''),
                "task_count": len(getattr(task_plan, 'tasks', [])),
            }

    def record_workflow(self, workflow: Any) -> None:
        if self._current and workflow:
            n = len(getattr(workflow, 'nodes', []))
            l = len(getattr(workflow, 'layers', []))
            self._current.workflow = {"nodes": n, "layers": l}

    def record_task(self, task_name: str, success: bool) -> None:
        if self._current:
            self._current.tasks_executed.append(task_name)
            if success:
                self._current.tasks_succeeded += 1
            else:
                self._current.tasks_failed += 1

    def record_critic(self, score: float, feedback: str = "") -> None:
        if self._current:
            self._current.critic_score = score
            self._current.critic_feedback = feedback

    def record_user_feedback(self, satisfaction: float, text: str = "") -> None:
        if self._current:
            self._current.user_satisfaction = satisfaction
            self._current.user_feedback_text = text

    def finish_trace(self, error: str = "") -> None:
        if self._current:
            self._current.total_duration_ms = int((time.time() - self._start_time) * 1000)
            self._current.error = error
            self.dataset.append(self._current)
            self._current = None

    def get_statistics(self) -> Dict[str, Any]:
        return self.dataset.get_statistics()


# Backward-compatible alias
AutoLearner = TrajectoryRecorder
