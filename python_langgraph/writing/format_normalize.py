"""M3 电报体规则级合段（不调 LLM）。

test12 ch10-12（qwen3.8-27b）：几乎每句独立成段（180-266 行、均值 10 字/行），
叙事密度趋零。本模块把连续的短叙述行合并成段——对白行（引号开头）、
标题行、时间标记行一律不动，保守合并。环境变量 FORMAT_AUTOMERGE=0 可关。
"""

import os
import re
from typing import Tuple

# 触发阈值：非空行数 > TRIGGER_LINES 且平均行长 < TRIGGER_AVG
TRIGGER_LINES = 80
TRIGGER_AVG = 13.0
# 合并目标：段落拼到约这个长度就换段
PARA_TARGET = 110

_DIALOGUE_HEAD = ("\u201c", '"', "\u300c", "\u2018")  # “ " 「 ‘
_MARKER_RE = re.compile(r"^第[\d零一二三四五六七八九十百]+[日章卷]|^【")


def is_telegraph(content: str) -> bool:
    lines = [l for l in str(content or "").splitlines() if l.strip()]
    if len(lines) <= TRIGGER_LINES:
        return False
    avg = sum(len(l) for l in lines) / len(lines)
    return avg < TRIGGER_AVG


def merge_telegraph_lines(content: str) -> Tuple[str, int]:
    """合并连续短叙述行。返回 (新正文, 合并掉的换行数)。非电报体原样返回。"""
    if os.environ.get("FORMAT_AUTOMERGE", "1") == "0":
        return content, 0
    if not is_telegraph(content):
        return content, 0
    out_lines = []
    buffer = ""
    merged = 0

    def flush():
        nonlocal buffer
        if buffer:
            out_lines.append(buffer)
            buffer = ""

    for rawline in str(content).splitlines():
        line = rawline.strip()
        if not line:
            flush()
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue
        # 对白/标题/标记行保持独立
        if line.startswith(_DIALOGUE_HEAD) or _MARKER_RE.match(line) or len(line) > 60:
            flush()
            out_lines.append(line)
            continue
        if buffer:
            buffer += line
            merged += 1
        else:
            buffer = line
        if len(buffer) >= PARA_TARGET:
            flush()
    flush()
    text = "\n".join(out_lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")
    return text, merged
