"""Run the public offline suite with temporary home and blocked network access."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch


def network_denied(*args, **kwargs):
    raise RuntimeError("network disabled in offline showcase tests")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--json",type=Path,help="write test totals")
    args=p.parse_args()
    groups=[("core", "python_langgraph/tests", "."), ("mcp", "connector/tests", None), ("public_integration","tests",".")]
    results={}
    with tempfile.TemporaryDirectory(prefix="story-engine-verify-") as home:
        with patch.dict(os.environ, {"AI_NOVEL_HOME":home, "HOME":home, "USERPROFILE":home,
                                     "STORY_ENGINE_MCP_LOG":"0"}):
            with patch.object(socket.socket,"connect",network_denied), patch.object(socket.socket,"connect_ex",network_denied), patch.object(socket,"create_connection",network_denied):
                for label,start,top in groups:
                    # Fresh loader prevents discovery root leakage between suites.
                    loader=unittest.TestLoader()
                    suite=loader.discover(start,pattern="test_*.py",top_level_dir=top)
                    result=unittest.TextTestRunner(verbosity=1).run(suite)
                    results[label]={"run":result.testsRun,"failures":len(result.failures),
                           "errors":len(result.errors),"skipped":len(result.skipped),
                           "passed":result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped)}
    total={k:sum(r[k] for r in results.values()) for k in ("run","passed","failures","errors","skipped")}
    data={"scope":"selected local tests; network connects blocked in test runner; child MCP uses local stdio", "groups":results,"total":total}
    print(json.dumps(data,indent=2))
    if args.json:
        args.json.parent.mkdir(parents=True,exist_ok=True)
        args.json.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
    if total["failures"] or total["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
