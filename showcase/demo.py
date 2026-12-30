"""Offline demonstrations using existing Story Engine code, not a replacement engine."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from python_langgraph.context_os import ContextLayer, ContextPacket
from python_langgraph.intent.goal_runner import GoalPlanner
from python_langgraph.intent.intent_decision import decide_intent
from python_langgraph.llm.policies.circuit_breaker import CircuitBreaker
from python_langgraph.memory.memory_router import MemoryRouter
from python_langgraph.task.smart_loop import SmartLoop
from python_langgraph.task.smart_loop_types import LoopTask
from .benchmark import recovery_benchmark


class ObservedLoop(SmartLoop):
    """Stub only the domain action; the original batch executor is exercised."""
    def __init__(self):
        super().__init__()
        self.active = self.peak = 0
        self.trace = []

    async def _execute_single_task(self, task, context):
        self.active += 1
        self.peak = max(self.peak, self.active)
        self.trace.append({"event": "start", "intent": task.intent, "active": self.active})
        try:
            await asyncio.sleep(0.003)  # simulated domain latency, not a performance benchmark
            return {"success": True, "output": {}, "task_intent": task.intent}
        finally:
            self.active -= 1
            self.trace.append({"event": "finish", "intent": task.intent, "active": self.active})


async def scheduling_demo():
    loop = ObservedLoop()
    tasks = [LoopTask("world", "generate_worldview", "build world"),
             LoopTask("roles", "generate_roles", "build characters"),
             LoopTask("time", "generate_timeview", "build time rules"),
             LoopTask("unknown", "unknown_demo_intent", "unknown task")]
    batches = loop._group_parallel_batches(tasks)
    ctx = {}
    for batch in batches:
        results = await loop._execute_batch(batch, ctx)
        assert all(r["success"] for r in results)
    actual = [[t.intent for t in b] for b in batches]
    assert actual == [["generate_worldview", "generate_roles"], ["generate_timeview"], ["unknown_demo_intent"]]
    assert loop.peak == 2
    return {"scope": "actual resource batcher and asyncio batch execution; stubbed domain actions",
            "batches": actual, "peak_active": loop.peak, "trace": loop.trace}


def goal_demo():
    decision = decide_intent("写第一章")
    plan = GoalPlanner().build_plan("写第一章",
             {"intent": "write_chapter", "intents": ["write_chapter"]},
             {"novel_title": "Beacon", "novel_genre": "科幻", "chapters": []})
    steps = [step.intent for step in plan.steps]
    assert steps == ["generate_worldview", "generate_roles", "generate_outline", "generate_timeline", "write_chapter"]
    return {"scope": "deterministic goal planner on empty synthetic work", "rule_intent": decision.primary_intent,
            "steps": steps, "missing_prerequisites": plan.missing_prerequisites}


def context_demo():
    packet = ContextPacket(stage="chapter_writing", token_budget=40, layers=[
        ContextLayer(name="system_prompt", content="系统提示", priority=0, stable=True, discardable=False),
        ContextLayer(name="working_set", content="当前任务"*40, priority=1, discardable=False),
        ContextLayer(name="recent_tool_results", content="工具输出"*200, priority=5),
    ])
    trimmed = packet.trim_to_budget()
    assert "system_prompt" in [x.name for x in trimmed.layers]
    assert trimmed.estimated_tokens <= packet.token_budget
    return {"scope": "actual heuristic token estimator, not provider token counts",
            "before": packet.estimated_tokens, "after": trimmed.estimated_tokens,
            "budget": packet.token_budget, "excluded": trimmed.excluded_layers,
            "truncated": trimmed.truncated_layers,
            "memory_route": MemoryRouter().route("伏笔角色", 7)}


def policy_demo():
    breaker = CircuitBreaker(threshold=2, cooldown_s=60)
    breaker.record_failure("mock-provider")
    first = breaker.allow("mock-provider")
    breaker.record_failure("mock-provider")
    second = breaker.allow("mock-provider")
    breaker.record_success("mock-provider")
    reset = breaker.allow("mock-provider")
    assert first and not second and reset
    return {"scope": "actual policy class; simulated provider failures",
            "allow_after_one_failure": first, "allow_after_two_failures": second, "allow_after_reset": reset}


def make_sample(root: Path):
    """Synthetic story written into a fresh temporary directory."""
    root.mkdir(parents=True, exist_ok=True)
    (root/"chapters").mkdir(exist_ok=True)
    (root/".novel").mkdir(exist_ok=True)
    def write(path, data):
        (root/path).write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    write(Path("chapters/001.json"), {"order":1, "title":"灯塔来信",
          "content":"4月14日，米拉在18:30抵达灯塔，收到两万元维修预算。"})
    write(Path("characters.json"), {"mira":{"name":"米拉","traits":["冷静"]}})
    write(Path("worldviews.json"), {"world_name":"雾岛","taboos":[]})
    write(Path(".novel/facts.json"), {"version":1,
          "story_clock":{"chapter":1,"date":"4月14日"},
          "money":[],"dates":[],"times":[]})


def mcp_demo():
    with tempfile.TemporaryDirectory(prefix="story-mcp-") as tmp:
        root = Path(tmp)/"beacon"
        make_sample(root)
        messages = [
            {"jsonrpc":"2.0","id":1,"method":"initialize","params":{}},
            {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}},
            {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_chapters","arguments":{}}},
            {"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"sync_facts","arguments":{"mode":"scan"}}},
            {"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"get_chapter","arguments":{"work_path":str(root.parent)}}},
            {"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"sync_facts","arguments":{"mode":"write"}}},
        ]
        process = subprocess.run([sys.executable,"-m","showcase.mcp","--workspace",str(root)],
            input="".join(json.dumps(m)+"\n" for m in messages), capture_output=True,
            text=True, encoding="utf-8", timeout=15, check=True)
        responses = {x["id"]: x for x in map(json.loads, process.stdout.splitlines())}
        tools = [t["name"] for t in responses[2]["result"]["tools"]]
        def payload(i):
            return json.loads(responses[i]["result"]["content"][0]["text"])
        assert len(tools)==7 and not responses[3]["result"].get("isError")
        scanned = payload(4)
        assert scanned["written"] is False
        assert responses[5]["result"]["isError"] and responses[6]["result"]["isError"]
        return {"scope":"actual MCP stdio subprocess, synthetic workspace, no model",
                "tools":tools, "candidate_counts":scanned["candidate_counts"],
                "outside_workspace_rejected":True,"write_by_default_rejected":True}


async def run_demo():
    return {"title":"Story Engine Core Showcase", "mode":"offline / synthetic",
            "goal_planning":goal_demo(), "scheduling":await scheduling_demo(),
            "context":context_demo(), "policy":policy_demo(),
            "checkpoint":await recovery_benchmark(), "mcp":mcp_demo()}
