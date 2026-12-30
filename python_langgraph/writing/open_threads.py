"""F3: 章节结尾开放线头抽取与渲染（衔接契约 v2，规则实现不调 LLM）。

test11 根因2：ch26 结尾陆沉陷在「门禁冻结/十分钟熔断/探照灯逼近」的
死局里，ch27 开篇却整体丢弃。末 400 字实录只给了"画面"，没给结构化
的"未清账状态"——本模块在章节定稿时抽取 open_threads 存入章节记录，
下一章 handoff 注入并升格措辞。
"""

import re
from typing import Any, Dict, List, Optional

# 未解除威胁关键词（结尾状态里出现即视为悬置危机）
THREAT_KEYWORDS = [
    "冻结", "锁死", "熔断", "警报", "逼近", "封死", "倒计时", "倒数",
    "爆炸", "坍塌", "追兵", "探照灯", "包围", "截获", "清洗协议",
    "打击目标", "断电", "泄漏", "辐射", "锁定", "通缉", "最后期限",
]

# 位置提示关键词（粗粒度，规则先行）
LOCATION_KEYWORDS = [
    "门前", "大门", "驻地", "通道", "大厅", "房间", "走廊", "楼",
    "站", "舱", "营", "区", "库", "实验室", "档案", "废墟",
]

TAIL_CHARS = 800
MAX_THREATS = 8
MAX_SUSPENSE = 3
# 清洗后仍需达到的最小长度（"现在？""你看见了？"这类碎片不构成线头）
MIN_FRAGMENT_CHARS = 8
LOCATION_PHRASE_CHARS = 8

# 对白归属尾巴："”鹿眠说，“" / "，她说，" —— 抽取时必须剥掉
_ATTRIBUTION_RE = re.compile(
    r"[”“\"]?\s*[\u4e00-\u9fff]{0,4}(?:说|道|问|答|喊|低声|补了一句)[，,。]?\s*[“”\"]?"
)
_QUOTES = "“”\"'‘’「」『』"
# 位置短语里的主谓前缀："她重新打开档案" → "档案"
_LOC_LEAD_RE = re.compile(
    r"^(?:[\u4e00-\u9fff]{1,3}(?:重新|又|才|再)?"
    r"(?:打开|走进|走向|走到|回到|站在|坐在|靠在|进入|来到|推开|穿过|退到|停在)"
    r"|(?:是|在|于|到|从|向|往|该|这|那))+"
)


def _sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[。！？!?])\s*|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def _clean_fragment(text: str) -> str:
    """剥离引号与对白归属，返回可直接进契约块的干净片段。

    test12 实测脏数据：threats=["”鹿眠说，“警报改成设备自检。"]、
    suspense=["“你看见了？"] —— 引号不成对、半句对白当线头。
    """
    frag = str(text or "").strip()
    frag = _ATTRIBUTION_RE.sub("", frag).strip()
    frag = frag.strip(_QUOTES).strip()
    # 剥离后仍残留的单侧引号
    frag = re.sub(rf"^[{_QUOTES}]+|[{_QUOTES}]+$", "", frag).strip()
    return frag


def _is_dialogue(text: str) -> bool:
    return str(text or "").lstrip().startswith(("“", "\"", "「"))


def extract_open_threads(
    content: str,
    character_names: Optional[List[str]] = None,
    tail_chars: int = TAIL_CHARS,
) -> Dict[str, Any]:
    """从章节结尾抽取开放线头：在场人员/未解除威胁/悬念句/位置提示。"""
    content = str(content or "")
    tail = content[-tail_chars:] if content else ""
    sents = _sentences(tail)

    threats = []
    for sent in sents:
        if not any(k in sent for k in THREAT_KEYWORDS):
            continue
        frag = _clean_fragment(sent)
        if len(frag) >= MIN_FRAGMENT_CHARS and any(k in frag for k in THREAT_KEYWORDS):
            threats.append(frag)
        if len(threats) >= MAX_THREATS:
            break

    suspense = []
    for sent in sents:
        if not (sent.endswith("？") or sent.endswith("?") or "难道" in sent):
            continue
        frag = _clean_fragment(sent)
        if len(frag) >= MIN_FRAGMENT_CHARS:
            suspense.append(frag)
        if len(suspense) >= MAX_SUSPENSE:
            break

    present = []
    for name in character_names or []:
        name = str(name or "").strip()
        if name and name in tail:
            present.append(name)

    # 位置提示取"地点短语"而非整句（旧实现回填过
    # "她重新打开档案终端，调出那枚旧案清洗令。"这种整句）
    location_hint = ""
    for sent in reversed(sents):
        if _is_dialogue(sent):
            continue
        hit = None
        for keyword in LOCATION_KEYWORDS:
            idx = sent.rfind(keyword)
            if idx >= 0 and (hit is None or idx > hit[0]):
                hit = (idx, keyword)
        if hit is None:
            continue
        idx, keyword = hit
        start = max(0, idx - LOCATION_PHRASE_CHARS)
        phrase = sent[start: idx + len(keyword)]
        phrase = re.split(r"[，,。；;：:！？!?、“”]", phrase)[-1].strip()
        phrase = _LOC_LEAD_RE.sub("", phrase).strip()
        if phrase:
            location_hint = phrase
            break

    return {
        "present_characters": present,
        "threats": threats,
        "suspense": suspense,
        "location_hint": location_hint,
    }


def has_threads(threads: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(threads, dict):
        return False
    return bool(
        threads.get("present_characters")
        or threads.get("threats")
        or threads.get("suspense")
    )


def render_open_threads(threads: Dict[str, Any]) -> str:
    """渲染结构化线头块（衔接契约 v2 升格措辞）。"""
    if not has_threads(threads):
        return ""
    lines = ["【上一章开放线头 — 必须承接】"]
    if threads.get("present_characters"):
        lines.append("在场人员：" + "、".join(threads["present_characters"]))
    if threads.get("location_hint"):
        lines.append("人物位置：" + str(threads["location_hint"]))
    for item in threads.get("threats") or []:
        lines.append(f"未解除威胁：{item}")
    for item in threads.get("suspense") or []:
        lines.append(f"悬念：{item}")
    lines.append(
        "（本章开篇必须承接以上状态；如大纲要求切换场景，"
        "须先用至少一段交代上述线头的去向，禁止无交代地丢弃。）"
    )
    return "\n".join(lines)
