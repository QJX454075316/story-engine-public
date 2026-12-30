#!/usr/bin/env python3
"""Story Engine 一致性检查 — MCP Server（自包含版，零第三方依赖）。

为什么是自包含的
----------------
连接器包会随插件分发到用户机器，用 ${CODEBUDDY_PLUGIN_ROOT} 引用。
不能让用户去装本仓库的依赖，所以这里只依赖 Python 标准库，逻辑从
`python_langgraph/consistency_agent.py` 移植而来：

  - 称呼变体检测      <- _check_character_consistency + _find_name_variants
  - 角色特征矛盾检测  <- 同上（含「但是/然而」等转变豁免词）
  - 世界观禁忌检测    <- _check_world_consistency
  - 数字对账          <- 本文独有：.novel/facts.json 事实账本 vs 正文里的日期/金额/时刻

**这两份代码需要同步**。主仓库那份是权威实现，这里只保留纯规则部分
（不带 LLM 深度检查、不带 character.behavior_validator 依赖）。

刻意不移植的部分（主仓库里也是空实现）：
  - _check_timeline_consistency  只提取时间标记，不做判断
  - 力量体系检查                  主仓库里是 pass

协议：MCP stdio，每行一条 JSON-RPC 2.0 消息。日志一律写 stderr。

兼容 Python 3.8+（系统自带 python3 可能较老，不用 3.10+ 语法）。
"""

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

SERVER_NAME = "story-engine-consistency"
SERVER_VERSION = "1.1.2"
PROTOCOL_VERSION = "2024-11-05"

MAX_PLAN_CHAPTERS = 200

# 特征 -> 与之矛盾的描述关键词。与主仓库保持同一张表。
TRAIT_CONTRADICTIONS = {
    "勇敢": ["胆小", "畏缩", "退缩", "害怕", "恐惧", "发抖"],
    "胆小": ["勇敢", "无畏", "毫不畏惧", "挺身而出"],
    "善良": ["残忍", "冷酷", "无情", "狠毒", "嗜杀"],
    "残忍": ["善良", "仁慈", "心软", "怜悯"],
    "诚实": ["撒谎", "欺骗", "说谎", "虚伪"],
    "忠诚": ["背叛", "出卖", "背弃", "变节"],
    "冷静": ["冲动", "激动", "失控", "暴怒"],
    "热情": ["冷漠", "冷淡", "漠不关心"],
    "正直": ["腐败", "贪污", "徇私", "枉法"],
    "慷慨": ["吝啬", "小气", "斤斤计较"],
    "勤奋": ["懒惰", "懈怠", "偷懒"],
    "谦虚": ["傲慢", "自负", "狂妄", "目中无人"],
}

# 出现这些词时，认为角色行为有转变解释，不报矛盾。
EXPLANATION_KEYWORDS = ["但是", "然而", "不过", "却", "虽然", "突然", "渐渐地", "开始变得"]

# 事实账本：记录日期/金额/时刻/物件/承诺。数字矛盾靠它对账，不靠记忆。
FACTS_FILE = ".novel/facts.json"

# 中文数字 -> 数值（支持「四十七」「四百七十」「三百一十」「一万」）
CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}

_DATE_RE = re.compile(r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*月\s*(\d{1,2}|[一二三四五六七八九十]{1,3})\s*[日号]")
_TIME_COLON_RE = re.compile(r"(?<![\d:])(\d{1,2})\s*[:：]\s*(\d{2})(?![\d:])")
_TIME_POINT_RE = re.compile(
    r"(?<![\d.])(凌晨|清晨|早上|上午|中午|下午|傍晚|晚上|夜里|半夜)?\s*"
    r"(\d{1,2}|[一二三四五六七八九十]{1,3})\s*点\s*"
    r"(\d{1,2}|[一二三四五六七八九十]{1,3})?\s*(分)?"
)
_MONEY_RE = re.compile(
    r"(?<![\d.])(\d{1,9}(?:\.\d+)?|[一二三四五六七八九十百千]{1,6})\s*(万|亿)"
)
# 日期前出现这些词时，说明是回忆/往年，不参与「未来日期」判定
_PAST_MARKERS = ["去年", "前年", "上一年", "那一年", "往年", "早些年", "六年前", "五年前"]


def _cn_to_int(text):
    """中文数字转 int。失败返回 None。支持到「亿」。"""
    if text is None:
        return None
    text = str(text).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    total = 0
    section = 0
    number = 0
    matched = False
    for ch in text:
        if ch in CN_DIGITS:
            number = CN_DIGITS[ch]
            matched = True
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            matched = True
            if unit >= 10000:
                section = (section + number) * unit
                total += section
                section = 0
            else:
                if number == 0:
                    number = 1
                section += number * unit
            number = 0
        else:
            return None
    if not matched:
        return None
    return total + section + number


# ================================================================
# 读写与解析
# ================================================================

def log(message):
    sys.stderr.write("[story-engine] %s\n" % message)
    sys.stderr.flush()


# ---- 调用日志（可观测性；只记元数据，不记正文）----

CALL_LOG_NAME = "mcp-calls.log"
GLOBAL_LOG_DIR = Path.home() / ".story-engine-mcp"


def _call_log_enabled():
    return os.environ.get("STORY_ENGINE_MCP_LOG", "1").lower() not in ("0", "false", "off", "no")


def _call_log_path(arguments):
    work = str((arguments or {}).get("work_path") or "").strip()
    if work:
        target = Path(work) / ".novel" / CALL_LOG_NAME
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            return target
        except OSError:
            pass
    try:
        GLOBAL_LOG_DIR.mkdir(parents=True, exist_ok=True)
        return GLOBAL_LOG_DIR / "calls.jsonl"
    except OSError:
        return None


def write_call_log(name, arguments, started, ok, size, error=""):
    """每次工具调用追加一行 JSONL。日志失败绝不影响工具本身。"""
    if not _call_log_enabled():
        return
    try:
        path = _call_log_path(arguments)
        if path is None:
            return
        args = dict(arguments or {})
        work = str(args.pop("work_path", "") or "").strip()
        if "text" in args:
            args["text"] = "<%d 字>" % len(str(args.get("text") or ""))
        record = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "tool": str(name or ""),
            "work": Path(work).name if work else "",
            "args": args,
            "ok": bool(ok),
            "ms": int(round((time.time() - started) * 1000)),
            "bytes": int(size),
        }
        if error:
            record["error"] = str(error)[:200]
        with open(str(path), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as exc:
        log("call log failed: %r" % exc)


def read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return None


def load_characters(work_path):
    """解析 characters.json，兼容 {id:{static:{name}}} 与扁平 {id:{name}} 两种结构。"""
    data = read_json(work_path / "characters.json")
    if not isinstance(data, dict):
        return []

    characters = []
    for char_id, char_data in data.items():
        if not isinstance(char_data, dict):
            continue
        static = char_data.get("static")
        if not isinstance(static, dict):
            static = {}
        name = char_data.get("name") or static.get("name") or char_id
        profile = static.get("personality_profile")
        if not isinstance(profile, dict):
            profile = {}
        traits = char_data.get("traits") or profile.get("traits") or []
        if isinstance(traits, dict):
            traits = list(traits.keys())
        identity = char_data.get("identity") or static.get("identity") or ""
        characters.append({
            "id": char_id,
            "name": str(name),
            "traits": list(traits),
            "identity": str(identity),
        })
    return characters


def load_worldview(work_path):
    data = read_json(work_path / "worldviews.json")
    return data if isinstance(data, dict) else {}


def load_chapters(work_path):
    chapter_dir = work_path / "chapters"
    if not chapter_dir.is_dir():
        return []
    chapters = []
    for file in sorted(chapter_dir.glob("*.json")):
        data = read_json(file)
        if isinstance(data, dict) and isinstance(data.get("content"), str):
            chapters.append(data)
    chapters.sort(key=lambda item: int(item.get("order") or 0))
    return chapters


def read_text_file(path):
    """允许直接传一个 .txt/.md 文件代替作品目录。"""
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception:
        return ""


# ================================================================
# 检查规则（移植自主仓库）
# ================================================================

def find_name_variants(text, name):
    """返回正文里出现过的该角色称呼。多于一个即视为称呼不统一。"""
    if not name:
        return []
    variants = [name]
    patterns = [name, name[0] + "某", "小" + name[0], name + "哥", name + "姐"]
    for pattern in patterns:
        if pattern and pattern in text and pattern not in variants:
            variants.append(pattern)
    return variants


def check_characters(text, characters):
    issues = []

    for character in characters:
        name = character["name"]
        variants = find_name_variants(text, name)
        if len(variants) > 1:
            issues.append({
                "type": "character_name",
                "severity": "medium",
                "description": "角色 '%s' 有多种称呼：%s" % (name, ", ".join(variants)),
                "suggestion": "统一使用 '%s' 或说明称呼切换的语境" % name,
                "related_entity": name,
            })

    for character in characters:
        name = character["name"]
        if name not in text:
            continue
        for trait in character["traits"]:
            for contradiction in TRAIT_CONTRADICTIONS.get(str(trait), []):
                index = text.find(contradiction)
                if index < 0:
                    continue
                window = text[max(0, index - 50):index + 50]
                if any(word in window for word in EXPLANATION_KEYWORDS):
                    continue
                issues.append({
                    "type": "character_trait",
                    "severity": "medium",
                    "description": "角色 '%s' 的特征 '%s' 与正文中的 '%s' 矛盾" % (name, trait, contradiction),
                    "location": "附近: ...%s..." % window.strip(),
                    "suggestion": "补上角色转变的动机，或调整描写以符合既定特征",
                    "related_entity": name,
                })

    return issues


def check_worldview(text, worldview):
    issues = []
    if not worldview:
        return issues

    taboos = worldview.get("taboos") or []
    if isinstance(taboos, str):
        taboos = [taboos]

    for taboo in taboos:
        taboo = str(taboo).strip()
        if taboo and taboo in text:
            issues.append({
                "type": "world_rule",
                "severity": "critical",
                "description": "正文出现世界观禁忌：'%s'" % taboo,
                "suggestion": "确认是否为有意违反（若是，正文需要给出解释）",
                "related_entity": taboo,
            })
    return issues


def load_facts(work_path):
    """读事实账本 .novel/facts.json。没有就返回 None（表示未启用数字对账）。"""
    data = read_json(Path(work_path) / FACTS_FILE)
    if not isinstance(data, dict):
        return None
    # 兼容 {"facts": {...}} 包一层
    if isinstance(data.get("facts"), dict) and "story_clock" not in data:
        data = data["facts"]
    return data


def _date_pair(value):
    """从「4月14日」「四月十四日」里取 (月, 日)，取不到返回 None。"""
    match = _DATE_RE.search(str(value or ""))
    if not match:
        return None
    month = _cn_to_int(match.group(1))
    day = _cn_to_int(match.group(2))
    if month is None or day is None:
        return None
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return (month, day)


def _extract_dates(text):
    """抽出正文里所有「X月Y日」，返回 [(原始串, (月,日), 位置)]。"""
    out = []
    for match in _DATE_RE.finditer(text):
        pair = _date_pair(match.group(0))
        if pair:
            out.append((match.group(0), pair, match.start()))
    return out


def _extract_money(text):
    """抽出正文里所有「N万 / N亿」，返回 [(原始串, 数值, 位置)]。"""
    out = []
    for match in _MONEY_RE.finditer(text):
        raw_number = match.group(1)
        if raw_number.replace(".", "", 1).isdigit():
            number = float(raw_number)
        else:
            number = _cn_to_int(raw_number)
        if number is None:
            continue
        unit = match.group(2)
        value = int(round(number * (10000 if unit == "万" else 100000000)))
        out.append((match.group(0).strip(), value, match.start()))
    return out


def _extract_times(text):
    """抽出正文里所有明确时刻，统一成 'HH:MM'。"""
    out = []
    for match in _TIME_COLON_RE.finditer(text):
        hour = int(match.group(1))
        minute = int(match.group(2))
        if 0 <= hour <= 24 and 0 <= minute <= 59:
            out.append(("%02d:%02d" % (hour, minute), match.start()))
    for match in _TIME_POINT_RE.finditer(text):
        prefix = match.group(1) or ""
        minute_text = match.group(3)
        minute_mark = match.group(4)
        # 没有时段前缀、也没有「分」、也没有分钟数：多半是「一点小事」「一点点」这类，
        # 不是时刻。宁可漏抽，不要误报。
        if not prefix and not minute_mark and not minute_text:
            continue
        hour = _cn_to_int(match.group(2))
        minute = _cn_to_int(minute_text) if minute_text else 0
        if hour is None or minute is None:
            continue
        if not (0 <= hour <= 24 and 0 <= minute <= 59):
            continue
        if prefix in ("下午", "傍晚", "晚上", "夜里") and hour < 12:
            hour += 12
        elif prefix == "半夜" and hour >= 12:
            hour -= 12
        out.append(("%02d:%02d" % (hour % 24, minute), match.start()))
    return out


def check_numeric_drift(text, facts, chapter_order=None):
    """数字对账：正文里的日期/金额/时刻 vs 事实账本。

    只做规则层能可靠判定的四件事，不做语义理解：
      1. future_date     正文写了故事当前时间之后才发生的日期
      2. retired_value   正文复活了账本里标记为「已废弃」的错值
      3. unregistered    正文出现账本没登记的金额
      4. no_time_anchor  正文没有任何明确的日期或时刻（时间不落地）
    语义级矛盾（同一事实换了个说法、事件序列缺环）本函数抓不到，见 checked_by.limits。
    """
    issues = []
    if not isinstance(facts, dict):
        return issues

    # ---- 0. 先收集已废弃的错值 ----
    # 这些值要单独报「改用哪个正确值」，比「未来日期」的信息量大得多；
    # 同一个值两种判定都成立时，只报 retired_value，不重复报警。
    retired_items = [i for i in (facts.get("retired") or []) if isinstance(i, dict)]
    retired_keys = set()
    for item in retired_items:
        bad = str(item.get("value") or "").strip()
        if not bad:
            continue
        retired_keys.add(bad)
        pair = _date_pair(bad)
        if pair:
            retired_keys.add("d:%d-%d" % pair)

    # ---- 1. 未来日期 ----
    reported_values = set()
    clock = facts.get("story_clock")
    clock_chapter = 0
    if isinstance(clock, dict):
        try:
            clock_chapter = int(clock.get("chapter") or 0)
        except (TypeError, ValueError):
            clock_chapter = 0
    # 本章在账本记录的那章之后 → 故事时间本来就该往前走，不做「未来日期」判定，
    # 只提醒账本该更新了。
    clock_stale = bool(chapter_order) and clock_chapter and int(chapter_order) > clock_chapter
    if clock_stale:
        issues.append({
            "type": "numeric_drift",
            "subtype": "clock_stale",
            "severity": "low",
            "description": "本章是第%s章，账本 story_clock 还停在第%s章（%s）" % (
                chapter_order, clock_chapter, clock.get("date") or "未填"),
            "suggestion": "把 story_clock 更新到本章的时间；否则数字对账的「未来日期」判定会失效",
            "related_entity": "story_clock",
        })
    clock_pair = _date_pair(clock.get("date")) if isinstance(clock, dict) else None
    if clock_pair and not clock_stale:
        for raw, pair, position in _extract_dates(text):
            if raw in retired_keys or ("d:%d-%d" % pair) in retired_keys:
                # retired_value 会给出「改成哪个值」，比未来日期更有用
                continue
            delta = (pair[0] - clock_pair[0]) * 31 + (pair[1] - clock_pair[1])
            if not (0 < delta <= 180):
                continue
            window = text[max(0, position - 30):position + 10]
            if any(marker in window for marker in _PAST_MARKERS):
                continue
            if any(marker in window for marker in ("计划", "预计", "约定", "定在", "到期")):
                continue
            issues.append({
                "type": "numeric_drift",
                "subtype": "future_date",
                "severity": "high",
                "description": "正文日期「%s」晚于故事当前时间「%s」，这件事还没发生" % (
                    raw, clock.get("date")),
                "location": "附近: ...%s..." % window.strip(),
                "suggestion": "改成当前时间之前的日期，或把 story_clock 往后推；"
                              "若是有意的未来计划，请在句子里点明「计划/预计」",
                "related_entity": raw,
            })
            reported_values.add(raw)

    # ---- 2. 已废弃的错值复活 ----
    for item in retired_items:
        bad = str(item.get("value") or "").strip()
        if not bad or bad not in text:
            continue
        if bad in reported_values:
            continue
        issues.append({
            "type": "numeric_drift",
            "subtype": "retired_value",
            "severity": "medium",
            "description": "正文出现已废弃的数值「%s」" % bad,
            "suggestion": "改用「%s」。原因：%s" % (
                item.get("replaced_by") or "账本里的正确值",
                item.get("reason") or "该值已确认有误"),
            "related_entity": bad,
        })

    # ---- 3. 未登记的金额 ----
    known = set()
    for item in (facts.get("money") or []):
        if isinstance(item, dict) and item.get("value") is not None:
            try:
                known.add(int(item["value"]))
            except (TypeError, ValueError):
                continue
    if known:
        seen = set()
        for raw, value, position in _extract_money(text):
            if value in known or value in seen:
                continue
            seen.add(value)
            issues.append({
                "type": "numeric_drift",
                "subtype": "unregistered_money",
                "severity": "low",
                "description": "金额「%s」不在事实账本里" % raw,
                "location": "附近: ...%s..." % text[max(0, position - 20):position + 20].strip(),
                "suggestion": "如果是本章新增的真实事实，补进 %s；如果写错了，对回账本里的值" % FACTS_FILE,
                "related_entity": raw,
            })
            if len(seen) >= 5:
                break

    # ---- 4. 时间不落地 ----
    # 开篇片段、短章、纯对话段本来就可以没有明确时刻，不拿它扣分
    has_date = bool(_extract_dates(text))
    has_time = bool(_extract_times(text))
    if len(text) >= 800 and not has_date and not has_time:
        issues.append({
            "type": "numeric_drift",
            "subtype": "no_time_anchor",
            "severity": "low",
            "description": "本章正文没有任何明确的日期或时刻，无法与故事时间对账",
            "suggestion": "至少给出一个时间锚点（几点、第几天、几月几日），读者和账本都需要它",
            "related_entity": "",
        })

    return issues


def score_of(issues):
    penalty = 0
    for issue in issues:
        severity = issue.get("severity")
        if severity == "critical":
            penalty += 20
        elif severity == "high":
            penalty += 12
        elif severity == "medium":
            penalty += 6
        else:
            penalty += 3
    return max(0, 100 - penalty)


def check_text(text, characters, worldview, chapter_meta=None, facts=None):
    issues = check_characters(text, characters)
    issues.extend(check_worldview(text, worldview))

    dimensions = ["character_name", "character_trait", "world_rule"]
    if facts is not None:
        issues.extend(check_numeric_drift(text, facts))
        dimensions.append("numeric_drift")

    payload = {
        "chapter": chapter_meta or {"order": None, "title": "", "word_count": len(text)},
        "valid": len(issues) == 0,
        "issue_count": len(issues),
        "score": score_of(issues),
        "issues": issues,
        "checked_by": {
            "dimensions": dimensions,
            "mode": "rule-only",
            "note": "纯本地规则，不调用任何模型，不上传正文。",
            "limits": (
                "numeric_drift 只做算术级对账（日期越界、错值复活、金额未登记、时间缺失）。"
                "同一件事换成另一种说法、事件序列缺环、物件归属变化——这些语义级矛盾抓不到，"
                "需要人对着 facts.json 读一遍。"
            ),
        },
    }
    if facts is None:
        payload["facts_hint"] = (
            "未找到 %s，数字对账未启用。建议先运行 sync_facts 生成账本。" % FACTS_FILE
        )
    return payload


# ================================================================
# 工具实现
# ================================================================

def tool_check_consistency(work_path, chapter_order=None, text=None):
    # 直接给一段文本：没有设定可比，只能做称呼层面之外的通用检查
    if text:
        payload = check_text(str(text), [], {}, {"order": None, "title": "(内联文本)", "word_count": len(str(text))})
        payload["hint"] = "只传了正文、没传作品目录，因此没有角色/世界观设定可比对。"
        return payload

    path = Path(str(work_path or "")).expanduser()
    if not path.exists():
        return {
            "error": "路径不存在：%s" % path,
            "hint": "需要作品根目录（包含 chapters/ 与 characters.json），或直接传 text 参数。",
        }

    if path.is_file():
        content = read_text_file(path)
        if not content:
            return {"error": "无法读取文件：%s" % path}
        return check_text(content, [], {}, {"order": None, "title": path.name, "word_count": len(content)})

    if not path.is_dir():
        return {"error": "不是目录也不是文件：%s" % path}

    chapters = load_chapters(path)
    if not chapters:
        return {
            "error": "该目录下没有可检查的章节：%s" % (path / "chapters"),
            "hint": "确认路径指向作品根目录。",
        }
    if len(chapters) > MAX_PLAN_CHAPTERS:
        chapters = chapters[:MAX_PLAN_CHAPTERS]

    if chapter_order is None:
        chapter = chapters[-1]
    else:
        chapter = None
        for item in chapters:
            if int(item.get("order") or 0) == int(chapter_order):
                chapter = item
                break
        if chapter is None:
            return {
                "error": "找不到第 %s 章" % chapter_order,
                "available_orders": [int(item.get("order") or 0) for item in chapters],
            }

    characters = load_characters(path)
    worldview = load_worldview(path)
    facts = load_facts(path)
    content = str(chapter.get("content") or "")

    meta = {
        "order": int(chapter.get("order") or 0),
        "title": chapter.get("title") or "",
        "word_count": len(content),
    }
    payload = check_text(content, characters, worldview, meta, facts=facts)
    payload["work"] = {
        "chapter_count": len(chapters),
        "character_count": len(characters),
        "facts_loaded": facts is not None,
    }
    return payload


def _scan_local_works(limit=12):
    """recent-works.json 里没有可用记录时的兜底：扫常见的作品存放目录。

    只认带 chapters/ 或 characters.json 的目录，避免把随便一个文件夹当作品。
    """
    bases = [
        Path.home() / "Documents" / "novels",
        Path.home() / "Documents" / "小说",
        Path.home() / "Documents" / "AI小说",
    ]
    found = []
    for base in bases:
        if not base.is_dir():
            continue
        try:
            children = [p for p in base.iterdir() if p.is_dir()]
            children.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            continue
        for child in children[:limit]:
            if not ((child / "chapters").is_dir() or (child / "characters.json").exists()):
                continue
            found.append({
                "title": child.name,
                "genre": "",
                "path": str(child),
                "exists": True,
                "source": "scan",
            })
    return found


def tool_list_works(include_missing=False):
    """列出可用作品。

    recent-works.json 里常有指向临时目录的残留记录（作品文件夹早被清掉了）。
    把它们原样返回会让模型以为「没有可用作品」然后停下来反问用户，所以：
    - 默认只返回仍存在的作品
    - 失效条数单独报出来，不隐藏
    - 一条可用的都没有时，扫 ~/Documents 下常见目录兜底
    """
    candidates = [
        # 环境变量优先：它是显式覆盖，测试和自定义数据目录都靠它，
        # 排在真实 home 后面就等于永远读不到。
        Path(os.environ.get("AI_NOVEL_HOME", "")) / "recent-works.json" if os.environ.get("AI_NOVEL_HOME") else None,
        Path.home() / ".ai-novel-agent" / "recent-works.json",
    ]
    scanned = False
    for candidate in candidates:
        if not candidate or not candidate.exists():
            continue
        data = read_json(candidate)
        if isinstance(data, dict):
            data = data.get("works")
        if not isinstance(data, list):
            continue
        works = []
        missing = []
        broken = 0
        for item in data:
            if not isinstance(item, dict):
                broken += 1
                continue
            path = str(item.get("path") or "").strip()
            if not path:
                broken += 1
                continue
            exists = Path(path).is_dir()
            record = {
                "id": str(item.get("id") or ""),
                "title": item.get("title") or Path(path).name,
                "genre": item.get("genre") or "",
                "path": path,
                "exists": exists,
            }
            if exists:
                works.append(record)
            else:
                missing.append({"title": record["title"], "path": path})

        if not works:
            scanned = True
            works = _scan_local_works()

        payload = {
            "works": works if (works or include_missing) else [],
            "count": len(works),
            "missing_count": len(missing),
            "broken_count": broken,
        }
        if include_missing and missing:
            payload["missing"] = missing[:10]
        if scanned and works:
            payload["hint"] = (
                "recent-works.json 里的记录都指向已不存在的目录（多为临时目录残留），"
                "以上是扫描 ~/Documents 下常见作品目录得到的结果。"
            )
        elif not works:
            payload["hint"] = (
                "没有找到可用作品：recent-works.json 里有 %d 条失效记录、%d 条记录缺 path。"
                "请让用户直接给作品目录的绝对路径（含 chapters/ 的文件夹）。" % (len(missing), broken)
            )
        return payload

    works = _scan_local_works()
    payload = {
        "works": works,
        "count": len(works),
        "missing_count": 0,
        "broken_count": 0,
    }
    if works:
        payload["hint"] = "没有 recent-works.json，以上是扫描 ~/Documents 下常见作品目录得到的结果。"
    else:
        payload["hint"] = "没有找到任何作品，请直接传作品目录的绝对路径。"
    return payload


def _resolve_work_dir(work_path):
    """统一解析作品目录，返回 (path, error_dict)。三个只读工具共用。"""
    path = Path(str(work_path or "")).expanduser()
    if not path.exists():
        return None, {"error": "路径不存在：%s" % path,
                      "hint": "需要作品根目录（含 chapters/ 与 characters.json）"}
    if not path.is_dir():
        return None, {"error": "不是目录：%s" % path}
    return path, None


def tool_list_chapters(work_path, limit=200):
    """只列章节元信息，不返回正文——避免把上下文撑爆。"""
    path, error = _resolve_work_dir(work_path)
    if error:
        return error

    chapters = load_chapters(path)
    if not chapters:
        return {"error": "该目录下没有章节：%s" % (path / "chapters")}

    rows = []
    for chapter in chapters[:limit]:
        content = str(chapter.get("content") or "")
        rows.append({
            "order": int(chapter.get("order") or 0),
            "title": chapter.get("title") or "",
            "word_count": len(content),
            "has_content": bool(content.strip()),
            "summary": str(chapter.get("summary") or "")[:120],
        })
    return {
        "work": {"path": str(path), "chapter_count": len(chapters)},
        "chapters": rows,
        "truncated": len(chapters) > limit,
    }


def tool_get_chapter(work_path, chapter_order=None, max_chars=8000):
    """读单章正文。max_chars 默认截断到 8000 字，防止一次读入过多内容。"""
    path, error = _resolve_work_dir(work_path)
    if error:
        return error

    chapters = load_chapters(path)
    if not chapters:
        return {"error": "该目录下没有章节：%s" % (path / "chapters")}

    if chapter_order is None:
        chapter = chapters[-1]
    else:
        chapter = None
        for item in chapters:
            if int(item.get("order") or 0) == int(chapter_order):
                chapter = item
                break
        if chapter is None:
            return {"error": "找不到第 %s 章" % chapter_order,
                    "available_orders": [int(c.get("order") or 0) for c in chapters]}

    content = str(chapter.get("content") or "")
    limit = max(500, int(max_chars or 8000))
    truncated = len(content) > limit

    payload = {
        "order": int(chapter.get("order") or 0),
        "title": chapter.get("title") or "",
        "summary": chapter.get("summary") or "",
        "word_count": len(content),
        "content": content[:limit],
        "truncated": truncated,
    }
    if truncated:
        payload["note"] = "正文超过 %d 字已截断，只看前半部分时不要对结尾下结论" % limit
    return payload


def tool_read_canon(work_path, what="all"):
    """读设定：characters / worldview / timeline / all。只回精简投影，不回传原始大对象。"""
    path, error = _resolve_work_dir(work_path)
    if error:
        return error

    target = str(what or "all").strip().lower()
    if target not in ("all", "characters", "worldview", "timeline"):
        return {"error": "what 只能是 all / characters / worldview / timeline"}

    payload = {"work": {"path": str(path)}}

    if target in ("all", "characters"):
        characters = load_characters(path)
        payload["characters"] = [
            {"id": item["id"], "name": item["name"],
             "identity": item.get("identity") or "", "traits": item["traits"][:8]}
            for item in characters[:30]
        ]
        payload["character_count"] = len(characters)
        if len(characters) > 30:
            payload["character_truncated"] = True

    if target in ("all", "worldview"):
        payload["worldview"] = load_worldview(path)

    if target in ("all", "timeline"):
        timeline = read_json(path / "timelines.json")
        if not isinstance(timeline, list):
            timeline = []
        payload["timeline"] = timeline[:50]
        payload["timeline_count"] = len(timeline)
        if len(timeline) > 50:
            payload["timeline_truncated"] = True

    return payload


def _read_model_config():
    """读全局写作参数（字数区间、风格）。缺失时用安全默认值。"""
    data = read_json(Path.home() / ".ai-novel-agent" / "model-config.json")
    return data if isinstance(data, dict) else {}


def _load_open_threads(path):
    """读开放线索台账（.novel/threads.json）。

    格式：{"threads": [{"id","title","opened_chapter","status","note"}]}
    status: open（待回收）/ resolved（已回收）。解析容错：坏条目直接跳过。
    """
    data = read_json(path / ".novel" / "threads.json")
    items = data.get("threads") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if str(item.get("status") or "open") != "open":
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        out.append({
            "id": str(item.get("id") or ""),
            "title": title,
            "opened_chapter": item.get("opened_chapter"),
            "note": str(item.get("note") or "").strip(),
        })
    return out


def _render_facts_lines(facts, max_items=12):
    """把事实账本渲染成「照抄清单」。写给模型看，措辞要硬。"""
    if not isinstance(facts, dict):
        return []

    lines = ["【已确立的事实｜照抄，不许改】"]
    lines.append("下面这些数字/物件/承诺已经写进前文。本章凡提到它们，一字不改照抄；"
                 "本章新造的数字，交稿时补进 %s。" % FACTS_FILE)

    clock = facts.get("story_clock")
    if isinstance(clock, dict) and (clock.get("date") or clock.get("time")):
        tag = "（%s）" % clock.get("label") if clock.get("label") else ""
        when = " ".join(str(x) for x in (clock.get("date"), clock.get("time")) if x)
        line = "- 故事当前时间：%s%s" % (when, tag)
        if clock.get("date"):
            line += "。本章不能早于这个时间；要把时间往后推可以，但交稿时先把 story_clock 更新到本章"
        lines.append(line)

    sections = [
        ("dates", "日期", lambda i: "%s「%s」第%s章" % (
            i.get("value"), i.get("label") or "未标注", i.get("chapter") or "?")),
        ("money", "金额", lambda i: "%s（= %s）「%s」第%s章" % (
            str(i.get("display") or i.get("value")),
            "{:,}".format(int(i["value"])) if str(i.get("value", "")).isdigit() else i.get("value"),
            i.get("label") or "未标注", i.get("chapter") or "?")),
        ("times", "时刻", lambda i: "%s「%s」第%s章" % (
            i.get("value"), i.get("label") or "未标注", i.get("chapter") or "?")),
        ("objects", "物件", lambda i: "%s%s〔%s〕第%s章" % (
            i.get("name"),
            (" × %s" % i.get("count")) if i.get("count") is not None else "",
            "、".join(str(h) for h in (i.get("holders") or [])) or (i.get("label") or "未标注"),
            i.get("chapter") or "?")),
    ]
    for key, title, render in sections:
        items = facts.get(key) or []
        if not isinstance(items, list):
            continue
        rows = []
        for item in items[:max_items]:
            if not isinstance(item, dict):
                continue
            try:
                rows.append(render(item))
            except Exception:
                continue
        if rows:
            lines.append("- %s：%s" % (title, "；".join(rows)))

    promises = facts.get("promises") or []
    if isinstance(promises, list):
        open_items = []
        for item in promises[:8]:
            if not isinstance(item, dict):
                continue
            if str(item.get("status") or "open") != "open":
                continue
            open_items.append("%s 承诺「%s」（第%s章，本章应有交代）" % (
                item.get("maker") or "某人", item.get("content") or "",
                item.get("chapter") or "?"))
        if open_items:
            lines.append("- 未兑现的承诺：%s" % "；".join(open_items))

    retired = facts.get("retired") or []
    if isinstance(retired, list) and retired:
        bad = [str(i.get("value")) for i in retired if isinstance(i, dict) and i.get("value")]
        if bad:
            lines.append("- 已经废掉的错值（一个都不许再出现）：%s" % "、".join(bad))

    # 只有开头的说明、没有任何实际条目时，别把空账本当事实讲给模型听
    if len(lines) <= 2:
        return []

    return lines


def tool_prepare_chapter_context(work_path, chapter_order=None):
    """生成"写这一章需要的全部上下文"，交给宿主模型写正文。

    这个工具不写任何文件、不调模型——它只把散落在作品目录里的信息
    聚成一份可直接执行的写作包。这样模型调用留在宿主侧（花订阅积分），
    本工具零 API 成本。
    """
    path, error = _resolve_work_dir(work_path)
    if error:
        return error

    meta = read_json(path / ".novel" / "meta.json") or {}
    if not isinstance(meta, dict):
        meta = {}
    chapters = load_chapters(path)
    characters = load_characters(path)
    worldview = load_worldview(path)
    facts = load_facts(path)

    existing_orders = set(int(item.get("order") or 0) for item in chapters)
    if chapter_order is None:
        target_order = (max(existing_orders) if existing_orders else 0) + 1
    else:
        target_order = int(chapter_order)

    # 只看目标章之前的章节：后面章节的摘要会剧透，反而是噪声
    prior = [item for item in chapters if int(item.get("order") or 0) < target_order]
    recent = [
        {
            "order": int(item.get("order") or 0),
            "title": item.get("title") or "",
            "summary": str(item.get("summary") or "")[:200],
        }
        for item in prior[-3:]
    ]

    previous_ending = ""
    if prior:
        content = str(prior[-1].get("content") or "").strip()
        previous_ending = content[-400:]

    open_threads = _load_open_threads(path)

    outline_text = ""
    outline_file = path / "outline.md"
    if outline_file.is_file():
        try:
            outline_text = outline_file.read_text(encoding="utf-8").strip()
        except Exception:
            outline_text = ""

    config = _read_model_config()
    word_min = config.get("chapter_word_min") or config.get("chapterWordMin") or 600
    word_max = config.get("chapter_word_max") or config.get("chapterWordMax") or 1200
    style_profile = str(config.get("style_profile") or "").strip()

    taboos = worldview.get("taboos") if isinstance(worldview, dict) else []
    if isinstance(taboos, str):
        taboos = [taboos]
    taboos = [str(item).strip() for item in (taboos or []) if str(item).strip()]

    # 写作指令：直接给模型一段可照做的任务说明，而不是让它自己拼
    lines = []
    title = meta.get("title") or path.name
    genre = meta.get("genre") or ""
    lines.append("请写《%s》第 %d 章。" % (title, target_order))
    if genre:
        lines.append("【题材】%s" % genre)
    lines.append("【字数】%s–%s 字（硬性要求，不是建议）" % (word_min, word_max))
    lines.append("")
    lines.append("【必须遵守】")
    lines.append("- 正文字数必须落在 %s–%s 字区间内：写完自查一遍，不足就继续扩展场景、"
                 "对话和心理描写，超了就删减，不许交短稿" % (word_min, word_max))
    lines.append("- 角色名只用设定里的正式名，不要出现「小X」「某」「X哥/姐」等变体")
    if taboos:
        lines.append("- 禁止出现：%s" % "、".join(taboos))
    if style_profile:
        lines.append("- 文风：%s" % style_profile)
    if characters:
        lines.append("")
        lines.append("【登场角色】")
        for character in characters[:12]:
            traits = "、".join(str(t) for t in character["traits"][:4]) if character["traits"] else "（未设定）"
            role = ("（%s）" % character["identity"]) if character.get("identity") else ""
            lines.append("- %s%s：%s" % (character["name"], role, traits))
    facts_lines = _render_facts_lines(facts)
    if facts_lines:
        lines.append("")
        lines.extend(facts_lines)
    if recent:
        lines.append("")
        lines.append("【前情】")
        for item in recent:
            lines.append("- 第%d章 %s：%s" % (item["order"], item["title"], item["summary"] or "（无摘要）"))
    if previous_ending:
        prev_order = int(prior[-1].get("order") or 0) if prior else 0
        lines.append("")
        lines.append("【第 %d 章结尾，从这里接着写】" % prev_order if prev_order else "【上一章结尾，从这里接着写】")
        lines.append(previous_ending)
    if open_threads:
        lines.append("")
        lines.append("【待回收线索】前文遗留的悬置问题（来自线索台账）：")
        lines.append("- 本章至少正面推进或回收其中一条，不要无视；如果本章确实不适合处理，")
        lines.append("  交稿时说明原因。台账见 materials.open_threads。")
        for item in open_threads[:10]:
            chapter_tag = "（第%s章埋下）" % item["opened_chapter"] if item["opened_chapter"] else ""
            note = "：%s" % item["note"] if item["note"] else ""
            lines.append("- %s%s%s" % (item["title"], chapter_tag, note))
    lines.append("")
    lines.append("【本章任务】")
    if outline_text:
        lines.append(outline_text[:1500])
    else:
        lines.append("大纲为空：衔接上一章结尾推进主线，本章要有一个明确的小高潮或转折，结尾留钩子。")

    return {
        "work": {
            "title": title,
            "genre": genre,
            "path": str(path),
            "chapter_count": len(chapters),
        },
        "target": {
            "order": target_order,
            "exists": target_order in existing_orders,
            "note": "该章已存在，可用 get_chapter 读原文后做修订" if target_order in existing_orders else "新章",
        },
        "materials": {
            "characters": [
                {"name": c["name"], "traits": c["traits"][:6]} for c in characters[:12]
            ],
            "character_count": len(characters),
            "worldview": worldview,
            "taboos": taboos,
            "recent_chapters": recent,
            "previous_ending": previous_ending,
            "outline_excerpt": outline_text[:1500],
            "word_range": [word_min, word_max],
            "style_profile": style_profile,
            "open_threads": open_threads[:10],
            "facts": facts,
            "facts_loaded": facts is not None,
        },
        "instruction": "\n".join(lines),
        "next_step": (
            "把 instruction 交给宿主模型生成正文；写完后：①列出本章新开/推进/回收的线索，"
            "更新 .novel/threads.json；②把本章新造的日期/金额/时刻/物件/承诺补进 %s，"
            "用 sync_facts 落盘；③调用 check_consistency(work_path, chapter_order=%d) 校验，"
            "再决定是否落盘正文。①②③都涉及写盘，先征得用户同意。" % (FACTS_FILE, target_order)
        ),
    }


def _collect_fact_candidates(chapters, limit_per_kind=40):
    """从已有正文里抽取候选数字，用于生成账本骨架。"""
    money, dates, times = {}, {}, {}
    for chapter in chapters:
        order = int(chapter.get("order") or 0)
        content = str(chapter.get("content") or "")
        for raw, value, _position in _extract_money(content):
            if value not in money:
                money[value] = {"id": "m_auto_%d" % len(money), "value": value,
                                "display": raw, "label": "", "chapter": order, "auto": True}
        for raw, pair, _position in _extract_dates(content):
            # 统一成「N月N日」，避免「四月三日」「四月三号」被算成两条
            key = "%d月%d日" % pair
            if key not in dates:
                dates[key] = {"id": "d_auto_%d" % len(dates), "value": key,
                              "label": "", "chapter": order, "auto": True}
        for value, _position in _extract_times(content):
            if value not in times:
                times[value] = {"id": "t_auto_%d" % len(times), "value": value,
                                "label": "", "chapter": order, "auto": True}
    return (
        [dict(item) for item in money.values()][:limit_per_kind],
        [dict(item) for item in dates.values()][:limit_per_kind],
        [dict(item) for item in times.values()][:limit_per_kind],
    )


def _fact_key(kind, value):
    """归一键：让「三月一日」「3月1日」算同一条，「4700000」「4700000」算同一条。"""
    if kind == "dates":
        pair = _date_pair(value)
        if pair:
            return "d:%d-%d" % pair
    if kind == "money":
        try:
            return "m:%d" % int(value)
        except (TypeError, ValueError):
            pass
    return "v:%s" % str(value)


def _merge_facts(base, scanned):
    """以 base 为准，把 scanned 里账本还没有的条目补进去（只补数值，不覆盖 label）。

    retired 里的错值一律不吸纳——否则扫描会把「已知写错的数」重新洗白成正确值。
    """
    merged = (
        {k: (list(v) if isinstance(v, list) else v) for k, v in base.items()}
        if isinstance(base, dict) else {}
    )
    merged.setdefault("version", 1)

    retired_keys = set()
    for item in (merged.get("retired") or []):
        if not isinstance(item, dict):
            continue
        value = item.get("value")
        if value is None:
            continue
        retired_keys.add("v:%s" % value)
        pair = _date_pair(value)
        if pair:
            retired_keys.add("d:%d-%d" % pair)
        try:
            retired_keys.add("m:%d" % int(value))
        except (TypeError, ValueError):
            pass

    added = 0
    skipped_retired = 0
    for key, items in scanned.items():
        existing = merged.get(key)
        if not isinstance(existing, list):
            existing = []
        known = set()
        for item in existing:
            if isinstance(item, dict) and item.get("value") is not None:
                known.add(_fact_key(key, item.get("value")))
        for item in items:
            fingerprint = _fact_key(key, item.get("value"))
            if fingerprint in known:
                continue
            if fingerprint in retired_keys:
                skipped_retired += 1
                continue
            existing.append(item)
            known.add(fingerprint)
            added += 1
        merged[key] = existing
    return merged, added, skipped_retired


def _write_json_atomic(path, data):
    """原子写：先写临时文件再替换，避免中途崩掉留下半截账本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(str(temp), str(path))


def tool_sync_facts(work_path, mode="scan", chapter_order=None, facts=None):
    """事实账本维护：scan 只抽不写，write 合并落盘。

    这是本服务里唯一会写盘的工具（只写 .novel/facts.json，不碰正文）。
    """
    path, error = _resolve_work_dir(work_path)
    if error:
        return error

    mode = str(mode or "scan").strip().lower()
    if mode not in ("scan", "write"):
        return {"error": "mode 只能是 scan 或 write"}

    chapters = load_chapters(path)
    if not chapters:
        return {"error": "该目录下没有章节：%s" % (path / "chapters")}

    if chapter_order is not None:
        chapters = [c for c in chapters if int(c.get("order") or 0) <= int(chapter_order)]
        if not chapters:
            return {"error": "第 %s 章及之前没有章节" % chapter_order}

    scanned_money, scanned_dates, scanned_times = _collect_fact_candidates(chapters)
    current = load_facts(path) or {}

    scanned = {"money": scanned_money, "dates": scanned_dates, "times": scanned_times}

    if mode == "scan":
        return {
            "mode": "scan",
            "written": False,
            "warning": "本次只扫描，**没有写盘**。用户说的是「保存 / 更新 / 记下来」时，"
                       "必须改用 mode=write 才能真正落盘——否则用户会以为已经存好了。",
            "work": {"path": str(path), "chapter_count": len(chapters)},
            "current_facts_exists": bool(current),
            "candidates": scanned,
            "candidate_counts": {k: len(v) for k, v in scanned.items()},
            "hint": (
                "这些是机器抽出来的裸值，label 全空。补上 label 后用 mode=write 落盘。"
                "账本里没有 label 的条目，check_consistency 仍然能用来查金额冲突，"
                "但写进写作包时读者看不出它是哪笔钱。"
            ),
        }

    base = facts if isinstance(facts, dict) else current
    # 金额和日期是硬事实，抽出来就能用；时刻噪声大（「九点」「十点四十」满篇都是），
    # 只在调用方显式传 facts 时才合并。
    merge_keys = {"money": scanned["money"], "dates": scanned["dates"]}
    times_held = True
    if isinstance(facts, dict):
        merge_keys["times"] = scanned["times"]
        times_held = False
    merged, added, skipped_retired = _merge_facts(base, merge_keys)
    merged_path = path / FACTS_FILE
    _write_json_atomic(merged_path, merged)

    missing_label = []
    for key in ("money", "dates", "times"):
        for item in merged.get(key) or []:
            if isinstance(item, dict) and not str(item.get("label") or "").strip():
                missing_label.append({"kind": key, "value": item.get("value"),
                                      "chapter": item.get("chapter")})
    return {
        "mode": "write",
        "written": str(merged_path),
        "added_entries": added,
        "skipped_retired": skipped_retired,
        "times_merged": not times_held,
        "totals": {k: len(merged.get(k) or []) for k in ("money", "dates", "times",
                                                          "objects", "promises", "retired")},
        "missing_label_count": len(missing_label),
        "missing_label": missing_label[:20],
        "hint": (
            "有 label 为空的条目：写下一章时它们只会以裸数字出现在写作包里，"
            "模型看不出指代。重要数字建议手工补 label 和 chapter。"
            + ("" if not times_held else "本次只合并了金额和日期；时刻噪声大，"
               "确认候选后带 facts 参数再写一次才会合并。")
        ),
    }


TOOLS = [
    {
        "name": "check_consistency",
        "description": (
            "检查小说章节与设定是否冲突：称呼是否统一、角色行为是否违背既定性格、是否出现世界观禁忌，"
            "并在有 .novel/facts.json 事实账本时做数字对账（日期越界、错值复活、金额未登记、时间缺失）。"
            "纯本地规则计算，不调用模型、不上传正文、不修改任何文件。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_path": {
                    "type": "string",
                    "description": "作品根目录绝对路径（含 chapters/ 与 characters.json 目录）",
                },
                "chapter_order": {
                    "type": "integer",
                    "description": "章节序号（从 1 开始）；省略则检查最新章节",
                },
                "text": {
                    "type": "string",
                    "description": "直接用一段正文检查（此时没有设定可比对，只能做通用检查）",
                },
            },
        },
    },
    {
        "name": "list_works",
        "description": (
            "列出可用的作品及其绝对路径，用于拿到其它工具需要的 work_path。"
            "只返回目录仍存在的作品；recent-works.json 里的失效记录会单独计数"
            "（missing_count），一条可用都没有时会自动扫描 ~/Documents 下的常见作品目录。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_missing": {
                    "type": "boolean",
                    "description": "true 时同时返回已失效的历史记录（默认只返回存在的）",
                },
            },
        },
    },
    {
        "name": "list_chapters",
        "description": (
            "列出作品的章节清单（序号、标题、字数、摘要），不含正文。"
            "用于了解作品进度、决定检查或阅读哪一章。只读。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_path": {"type": "string", "description": "作品根目录绝对路径"},
                "limit": {"type": "integer", "description": "最多返回多少章，默认 200"},
            },
            "required": ["work_path"],
        },
    },
    {
        "name": "get_chapter",
        "description": (
            "读取指定章节的正文（默认最新章）。正文超过 max_chars 会被截断并标注，"
            "避免一次塞入过多内容。只读，不修改文件。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_path": {"type": "string", "description": "作品根目录绝对路径"},
                "chapter_order": {"type": "integer", "description": "章节序号（从 1 开始），省略则读最新章"},
                "max_chars": {"type": "integer", "description": "正文最大字符数，默认 8000"},
            },
            "required": ["work_path"],
        },
    },
    {
        "name": "read_canon",
        "description": (
            "读取作品设定：角色名单与特征、世界观、时间线。用于写正文前对齐设定，"
            "或核对某个角色的设定细节。只读，只返回精简投影。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_path": {"type": "string", "description": "作品根目录绝对路径"},
                "what": {
                    "type": "string",
                    "description": "读哪部分：all（默认）/ characters / worldview / timeline",
                },
            },
            "required": ["work_path"],
        },
    },
    {
        "name": "prepare_chapter_context",
        "description": (
            "生成「写下一章」需要的完整写作包：作品信息、登场角色及其性格、世界观禁忌、"
            "最近几章摘要、上一章结尾、字数区间与文风，并输出一段可直接交给模型执行的 instruction。"
            "只读：不写文件、不调模型。用它让宿主模型写正文，写完后用 check_consistency 校验。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_path": {"type": "string", "description": "作品根目录绝对路径"},
                "chapter_order": {
                    "type": "integer",
                    "description": "要写的章节序号；省略则取下一章（最大序号 + 1）",
                },
            },
            "required": ["work_path"],
        },
    },
    {
        "name": "sync_facts",
        "description": (
            "维护事实账本 .novel/facts.json——记录日期、金额、时刻、物件、承诺，供数字对账使用。"
            "mode=scan 只扫描正文抽取候选值、**绝不写盘**；mode=write 才合并进账本并落盘。"
            "用户说「更新账本 / 保存 / 写进去 / 落盘 / 记下来」时**必须用 write**；"
            "只是想看看有哪些数字还没记时用 scan。"
            "这是本服务唯一会写文件的工具，只写 .novel/facts.json，绝不碰正文。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "work_path": {"type": "string", "description": "作品根目录绝对路径"},
                "mode": {
                    "type": "string",
                    "description": (
                        "scan（只抽候选，不写盘）或 write（合并落盘）。"
                        "用户说「保存 / 更新账本 / 写进去 / 记下来」时必须用 write；"
                        "只是想看有哪些数字没记时才用 scan。"
                    ),
                },
                "chapter_order": {
                    "type": "integer",
                    "description": "只扫描到第几章（含）；省略则扫全书",
                },
                "facts": {
                    "type": "object",
                    "description": "可选：以这份账本为基底做合并（未提供的字段从扫描结果补）",
                },
            },
            "required": ["work_path"],
        },
    },
]


# ================================================================
# MCP stdio 协议
# ================================================================

def send(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def send_result(request_id, result):
    send({"jsonrpc": "2.0", "id": request_id, "result": result})


def send_error(request_id, code, message):
    send({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}})


def send_tool_text(request_id, text, is_error=False):
    send_result(request_id, {"content": [{"type": "text", "text": text}], "isError": is_error})


def _run_tool(name, arguments):
    """执行工具，返回 (text, is_error)。未知工具返回 (None, None)。"""
    if name == "list_works":
        payload = tool_list_works(include_missing=bool(arguments.get("include_missing")))
        return json.dumps(payload, ensure_ascii=False, indent=2), False
    if name == "check_consistency":
        payload = tool_check_consistency(
            work_path=arguments.get("work_path") or "",
            chapter_order=arguments.get("chapter_order"),
            text=arguments.get("text"),
        )
        return (json.dumps(payload, ensure_ascii=False, indent=2), ("error" in payload))
    if name == "list_chapters":
        payload = tool_list_chapters(
            work_path=arguments.get("work_path") or "",
            limit=arguments.get("limit") or 200,
        )
        return (json.dumps(payload, ensure_ascii=False, indent=2), ("error" in payload))
    if name == "get_chapter":
        payload = tool_get_chapter(
            work_path=arguments.get("work_path") or "",
            chapter_order=arguments.get("chapter_order"),
            max_chars=arguments.get("max_chars"),
        )
        return (json.dumps(payload, ensure_ascii=False, indent=2), ("error" in payload))
    if name == "read_canon":
        payload = tool_read_canon(
            work_path=arguments.get("work_path") or "",
            what=arguments.get("what") or "all",
        )
        return (json.dumps(payload, ensure_ascii=False, indent=2), ("error" in payload))
    if name == "prepare_chapter_context":
        payload = tool_prepare_chapter_context(
            work_path=arguments.get("work_path") or "",
            chapter_order=arguments.get("chapter_order"),
        )
        return (json.dumps(payload, ensure_ascii=False, indent=2), ("error" in payload))
    if name == "sync_facts":
        payload = tool_sync_facts(
            work_path=arguments.get("work_path") or "",
            mode=arguments.get("mode") or "scan",
            chapter_order=arguments.get("chapter_order"),
            facts=arguments.get("facts"),
        )
        return (json.dumps(payload, ensure_ascii=False, indent=2), ("error" in payload))
    return None, None


def handle_tool_call(request_id, params):
    name = params.get("name")
    arguments = params.get("arguments") or {}
    started = time.time()
    try:
        text, is_error = _run_tool(name, arguments)
        if text is None:
            write_call_log(name, arguments, started, False, 0, "unknown tool")
            send_error(request_id, -32602, "未知工具：%s" % name)
            return
        write_call_log(name, arguments, started, not is_error, len(text.encode("utf-8")))
        send_tool_text(request_id, text, is_error=is_error)
    except Exception as exc:
        log("tool call failed: %r" % exc)
        write_call_log(name, arguments, started, False, 0,
                       "%s: %s" % (type(exc).__name__, exc))
        send_tool_text(
            request_id,
            json.dumps({"error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False),
            is_error=True,
        )


def main():
    log("started, version %s" % SERVER_VERSION)
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue

        method = request.get("method")
        request_id = request.get("id")
        params = request.get("params") or {}

        if method == "initialize":
            send_result(request_id, {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            })
        elif method in ("notifications/initialized", "initialized"):
            continue
        elif method == "ping":
            send_result(request_id, {})
        elif method == "tools/list":
            send_result(request_id, {"tools": TOOLS})
        elif method == "tools/call":
            handle_tool_call(request_id, params)
        elif request_id is not None:
            send_error(request_id, -32601, "Method not found: %s" % method)


if __name__ == "__main__":
    raise SystemExit("Use python -m showcase.mcp --workspace PATH (scoped public entrypoint)")
