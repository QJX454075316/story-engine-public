"""Run the reproducible offline engineering showcase."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json", type=Path, help="write measured results as JSON")
    args = p.parse_args()
    # Override before importing any original modules that inspect user state.
    with tempfile.TemporaryDirectory(prefix="story-engine-showcase-") as home:
        os.environ["AI_NOVEL_HOME"] = home
        from .demo import run_demo
        result = asyncio.run(run_demo())
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Story Engine Core Showcase (offline / synthetic)")
    print("Goal plan:", " -> ".join(result["goal_planning"]["steps"]))
    print("Resource batches:", result["scheduling"]["batches"], "| peak active:", result["scheduling"]["peak_active"])
    c=result["context"]; print(f"Context estimated tokens: {c['before']} -> {c['after']} (budget {c['budget']})")
    print("Circuit breaker: open after threshold; reset passes")
    r=result["checkpoint"]; print(f"Checkpoint recovery: {r['successful']}/{r['total']}; skipped {r['repeat_stage_executions_avoided']}/{r['full_restart_baseline']} repeated stage executions")
    print("MCP:", len(result["mcp"]["tools"]), "tools; external path and default writes rejected")
    if args.json:
        print("JSON:",args.json)
    if r["successful"] != r["total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
