"""Simple workspace-level file lock for JSON write workflows."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict


class WorkspaceLockError(RuntimeError):
    pass


def workspace_lock_path(work_path: str | Path) -> Path:
    return Path(work_path).expanduser().resolve() / ".novel" / "workspace.lock"


class WorkspaceLock:
    """Exclusive lock backed by O_EXCL lock-file creation."""

    def __init__(self, work_path: str | Path, owner: str = "python", ttl_seconds: int = 900):
        self.work_path = Path(work_path).expanduser().resolve()
        self.owner = owner or "python"
        self.ttl_seconds = max(int(ttl_seconds or 900), 1)
        self.token = uuid.uuid4().hex
        self.path = workspace_lock_path(self.work_path)
        self.acquired = False

    def acquire(self) -> "WorkspaceLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._remove_if_stale()
        payload = self._payload()
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        try:
            fd = os.open(str(self.path), flags)
        except FileExistsError as exc:
            raise WorkspaceLockError(f"Workspace is locked: {self.path}") from exc
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        self.acquired = True
        return self

    def release(self) -> None:
        if not self.acquired:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("token") == self.token:
                self.path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        finally:
            self.acquired = False

    def __enter__(self) -> "WorkspaceLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()

    def _payload(self) -> Dict[str, Any]:
        now = time.time()
        return {
            "owner": self.owner,
            "pid": os.getpid(),
            "token": self.token,
            "acquired_at": now,
            "expires_at": now + self.ttl_seconds,
        }

    def _remove_if_stale(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            expires_at = float(data.get("expires_at") or 0)
            if expires_at and expires_at < time.time():
                self.path.unlink(missing_ok=True)
        except Exception:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass
