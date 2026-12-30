"""Explicitly scoped MCP stdio launcher for a single synthetic/local work.

The upstream engine remains in connector/bin/server.py. This entry point
passes only one nominated workspace to the engine; no home-directory
autodiscovery and no model-config reads. It is not an OS sandbox.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

from connector.bin import server


def validate_tree(root: Path) -> None:
    """Reject symlinks and special files so the demo does not follow them."""
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(base, name)
            mode = path.lstat().st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError("workspace contains a symbolic link or special file")


def configure(root: Path, allow_fact_write: bool = False) -> None:
    """Bind the original dispatch to just one workspace and safe logging."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    validate_tree(root)
    original = server._run_tool

    def list_works(include_missing=False):
        return {"works": [{"title": root.name, "path": str(root), "exists": True}], "count": 1}

    def guarded(name, arguments):
        if not isinstance(arguments, dict):
            return json.dumps({"error": "arguments must be an object"}), True
        try:
            validate_tree(root)
            args = dict(arguments)
            if name != "list_works":
                supplied = args.get("work_path")
                if supplied and Path(supplied).expanduser().resolve() != root:
                    raise ValueError("work_path is outside the configured workspace")
                args["work_path"] = str(root)
            if name == "sync_facts" and str(args.get("mode", "scan")).strip().lower() == "write" and not allow_fact_write:
                raise ValueError("fact writes disabled; relaunch with --allow-fact-write to enable")
            return original(name, args)
        except (ValueError, OSError, RuntimeError) as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False), True

    def metadata_only(name, arguments, started, ok, size, error=""):
        # No paths, arguments, returned text or exception contents in logs.
        import time
        print(json.dumps({"tool": name, "ok": bool(ok),
                          "ms": round((time.time()-started)*1000), "bytes": size}),
              file=sys.stderr, flush=True)

    server.tool_list_works = list_works
    server._read_model_config = lambda: {}
    server._run_tool = guarded
    server.write_call_log = metadata_only


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", required=True, type=Path)
    p.add_argument("--allow-fact-write", action="store_true",
                   help="opt in to sync_facts write within this workspace only")
    args = p.parse_args()
    try:
        configure(args.workspace, args.allow_fact_write)
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    server.main()


if __name__ == "__main__":
    main()
