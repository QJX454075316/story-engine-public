"""pytest 全局配置。

**唯一职责：把用户数据目录隔离到临时目录。**

`core.storage.get_user_data_dir()` 默认返回 `~/.ai-novel-agent`。不隔离的后果是实测过的：
跑一轮测试，真实的 `recent-works.json` 里就多几条 `"title": "测试作品"`、
路径指向 `/var/folders/...` 早已失效的临时目录；累计 20 条僵尸记录、
112 个 `tmp*.tmp` 残留（896K）。这些脏数据会让 `list_works` 这类工具直接答废。

`pytest_configure` 在收集阶段之前执行，所以模块导入时读到的也是隔离路径；
`_USER_DATA_ROOT` 保留到 `pytest_unconfigure` 才删，避免会话中途目录消失。
"""

from __future__ import annotations

import os
import shutil
import tempfile

_ENV_KEY = "AI_NOVEL_HOME"
_USER_DATA_ROOT = None
_PREVIOUS = None


def pytest_configure(config):
    global _USER_DATA_ROOT, _PREVIOUS
    if os.environ.get("AI_NOVEL_KEEP_HOME"):
        return
    _PREVIOUS = os.environ.get(_ENV_KEY)
    _USER_DATA_ROOT = tempfile.mkdtemp(prefix="ai-novel-test-home-")
    os.environ[_ENV_KEY] = _USER_DATA_ROOT


def pytest_unconfigure(config):
    global _USER_DATA_ROOT, _PREVIOUS
    if _USER_DATA_ROOT:
        shutil.rmtree(_USER_DATA_ROOT, ignore_errors=True)
        _USER_DATA_ROOT = None
    if _PREVIOUS is None:
        os.environ.pop(_ENV_KEY, None)
    else:
        os.environ[_ENV_KEY] = _PREVIOUS
        _PREVIOUS = None
