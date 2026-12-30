"""意图规则单一真相源。

散落在 intent_router.py / intent_decision.py / capability_registry.py 的意图正则、
置信度、依赖/互斥/顺序数据在此收敛。消费方读表，不再各持字面量。
纯数据模块（叶子），不 import 其他 intent 子模块，避免循环依赖。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class IntentRule:
    id: str
    domain: str
    keywords: str = ""
    strong_anchor: str = ""
    strong_order: int = 999
    priority: int = 999
    structure_patterns: Tuple[str, ...] = ()
    step_patterns: Tuple[str, ...] = ()
    target_asset: str = ""
    content_type: str = ""
    prereqs: Tuple[str, ...] = ()
    order: int = 999
    structure_order: int = 999
    step_order: int = 999


# 21 条：id → IntentRule。数据来源见 task-2-brief.md，逐条 verbatim 搬自：
#   keywords          <- intent_router.py:100-119 KEYWORD_PATTERNS
#   strong_anchor/-order <- intent_router.py:173-183 _strong_regex_route.anchors（列表顺序）
#   priority          <- intent_router.py:296-305 priority_order（列表下标）
#   structure_patterns/target_asset/content_type <- intent_decision.py:181-186 structure_checks
#   step_patterns     <- intent_decision.py:286-296 _step_from_fragment.checks
#   prereqs           <- intent_router.py:381-387 PREREQUISITES
#   order             <- intent_router.py:367-374 INTENT_ORDER（列表下标）
#   domain            <- intent_router.py:46-68 DOMAIN_MAP
#   structure_order   <- intent_decision.py:181-186 structure_checks（列表下标，原手写顺序）
#   step_order        <- intent_decision.py:286-296 _step_from_fragment.checks（列表下标，原手写顺序）
INTENT_RULES: Dict[str, IntentRule] = {
    "create_work": IntentRule(
        id="create_work", domain="management",
        keywords=r'create_work|创建.*小说|创建.*作品|新建.*小说|新建.*作品|写一部.*小说|创作.*小说|帮我.*小说',
        priority=2,
        order=0,
    ),
    "generate_roles": IntentRule(
        id="generate_roles", domain="novel",
        keywords=r'generate_roles|新建人物|创建人物|生成人物|人物设定|角色设定|角色小传|角色卡|创建新角色|创建角色|新建角色',
        strong_anchor=r"(?:生成|创建|重新生成).{0,6}(?:角色|人物)",
        strong_order=5, priority=5,
        structure_patterns=(r"生成.*角色", r"生成.*人物", r"补全.*角色", r"完善.*角色"),
        step_patterns=(r"角色", r"人物", r"主角", r"配角"),
        target_asset="characters", content_type="character_profile",
        order=3, structure_order=1, step_order=2,
    ),
    "modify_roles": IntentRule(
        id="modify_roles", domain="management",
        keywords=r'modify_roles|修改人物|修改角色|修改主角|修改配角|把.*改为|把.*改成|将.*改为|将.*改成',
        priority=0,
        order=13,
    ),
    "update_canon": IntentRule(
        id="update_canon", domain="management",
        keywords=r'update_canon|Canon\s*OS|隐藏世界观|隐藏的世界观|隐藏设定|隐藏真相|终极真相|补充.*真相|完善.*真相',
        strong_anchor=r"(?:补充|更新|写入).{0,8}(?:隐藏世界观|隐藏设定|Canon\s*OS|canon)",
        strong_order=3, priority=6,
        step_patterns=(r"隐藏.*世界观", r"隐藏.*设定", r"真相", r"秘密", r"伏笔", r"谜团", r"Canon\s*OS", r"canon"),
        target_asset="canon_os", content_type="hidden_worldview",
        step_order=0,
    ),
    "generate_worldview": IntentRule(
        id="generate_worldview", domain="novel",
        keywords=r'generate_worldview|世界观|世界设定|世界架构|地理文明|禁忌与共识',
        strong_anchor=r"(?:生成|创建|重新生成).{0,6}(?:公开世界观|世界观)",
        strong_order=4, priority=7,
        structure_patterns=(r"生成.*世界观", r"重新生成.*世界观", r"补全.*世界观", r"完善.*世界观"),
        step_patterns=(r"世界观", r"世界设定", r"世界背景"),
        target_asset="worldview", content_type="public_worldview",
        prereqs=(), order=1, structure_order=0, step_order=1,
    ),
    "generate_timeview": IntentRule(
        id="generate_timeview", domain="novel",
        keywords=r'generate_timeview|时间观|时间体系|历法|纪年|时间规则|时间流速',
        priority=8,
        order=2,
    ),
    "generate_timeline": IntentRule(
        id="generate_timeline", domain="novel",
        keywords=r'generate_timeline|新建时间线|创建时间线|生成时间线|剧情时间线|事件时间线|时间轴',
        strong_anchor=r"(?:生成|创建|重新生成).{0,6}(?:时间线|时间轴)",
        strong_order=6, priority=9,
        structure_patterns=(r"生成.*时间线", r"补全.*时间线", r"完善.*时间线"),
        step_patterns=(r"时间线", r"时间轴", r"事件线"),
        target_asset="timeline", content_type="timeline",
        prereqs=("generate_outline",), order=4, structure_order=2, step_order=4,
    ),
    "generate_outline": IntentRule(
        id="generate_outline", domain="novel",
        keywords=r'generate_outline|大纲|提纲|概要|剧情走向|梗概|故事主线',
        strong_anchor=r"(?:生成|创建|重新生成).{0,6}(?:大纲|提纲)",
        strong_order=7, priority=17,
        structure_patterns=(r"生成.*大纲", r"补全.*大纲", r"补充.*大纲", r"完善.*大纲"),
        step_patterns=(r"大纲", r"提纲", r"故事主线"),
        target_asset="outline", content_type="outline",
        prereqs=("generate_worldview", "generate_roles"), order=5, structure_order=3, step_order=3,
    ),
    "split_outline": IntentRule(
        id="split_outline", domain="management",
        keywords=r'split_outline|拆分大纲|细纲|分章|章节规划|章节大纲|拆成章节',
        priority=3,
        prereqs=("generate_outline",), order=6,
    ),
    "generate_plot": IntentRule(
        id="generate_plot", domain="novel",
        keywords=r'generate_plot|新建剧情|创建剧情|生成剧情|剧情设计|冲突设计|目标冲突',
        priority=10,
        prereqs=("generate_outline",), order=7,
    ),
    "write_chapter": IntentRule(
        id="write_chapter", domain="novel",
        keywords=r'write_chapter|续写|接着写|往下写|接下来|接着来|写章节|下一段|下一章|写第.*章|生成第.*章|撰写第.*章',
        strong_anchor=r"(?:写|续写|撰写|生成)第[一二三四五六七八九十百千\d]+章",
        strong_order=2, priority=4,
        step_patterns=(r"写.*章", r"第[一二三四五六七八九十百千\d]+章", r"正文", r"续写"),
        target_asset="chapter", content_type="chapter_text",
        prereqs=("generate_outline",), order=8, step_order=5,
    ),
    "delete_chapter": IntentRule(
        id="delete_chapter", domain="management",
        strong_anchor=r"(?:删除|移除)第[一二三四五六七八九十百千\d]+章",
        strong_order=0,
        target_asset="chapter", content_type="chapter_record",
    ),
    "rewrite_text": IntentRule(
        id="rewrite_text", domain="novel",
        keywords=r'rewrite_text|改写|重写|润色|换成|换个风格',
        strong_anchor=r"(?:重写|重新写|改写|润色)第[一二三四五六七八九十百千\d]+章",
        strong_order=1, priority=1,
        order=12,
    ),
    "expand_content": IntentRule(
        id="expand_content", domain="novel",
        keywords=r'expand_content|扩写|展开描写|丰富细节|充实内容|写得更详细|细化|拓展一下|展开.*写',
        priority=11,
        order=9,
    ),
    "generate_dialogue": IntentRule(
        id="generate_dialogue", domain="novel",
        keywords=r'generate_dialogue|对话|写对话|角色对话|对白|台词|设计对话|生成对话',
        priority=12,
        order=10,
    ),
    "generate_title": IntentRule(
        id="generate_title", domain="novel",
        keywords=r'generate_title|标题|取.*名|起.*名|书名|章节名|改.*标题|生成标题|想.*标题',
        priority=13,
        order=11,
    ),
    "analyze_chapter": IntentRule(
        id="analyze_chapter", domain="analysis",
        keywords=r'analyze_chapter|分析.*章节|分析.*内容|分析.*节奏|分析.*结构|分析.*写法|分析.*文风|评价.*章节|点评|优缺点',
        priority=14,
        order=15,
    ),
    "summarize_chapter": IntentRule(
        id="summarize_chapter", domain="analysis",
        keywords=r'summarize_chapter|总结本章|章节总结|章总结|生成摘要|概括本章|总结这一章|小结',
        priority=15,
        order=14,
    ),
    "check_consistency": IntentRule(
        id="check_consistency", domain="analysis",
        keywords=r'check_consistency|检查|一致性|连续性|设定冲突|人物设定冲突|前后矛盾|逻辑矛盾',
        strong_anchor=r"(?:检查|校验).{0,8}(?:一致性|矛盾|正文|第[一二三四五六七八九十百千\d]+章)",
        strong_order=8, priority=16,
        step_patterns=(r"检查", r"一致性", r"设定冲突"),
        target_asset="quality", content_type="consistency_report",
        order=16, step_order=6,
    ),
    "chat": IntentRule(
        id="chat", domain="chat",
        order=17,
    ),
    "creative_edit": IntentRule(
        id="creative_edit", domain="novel",
    ),
}

CONFIDENCE: Dict[str, float] = {
    "named_skill": 0.99,
    "strong_anchor": 0.9,
    "canon_explicit": 0.96,
    "canon_fallback": 0.82,
    "delete_chapter": 0.92,
    "multi_step": 0.9,
    "write_chapter": 0.9,
    "structure_generate": 0.88,
    "keyword_regex": 0.7,
    "compound": 0.7,
    "llm_classify": 0.85,
    "llm_accept_threshold": 0.6,
    "chat_fallback": 0.4,
}

MUTUALLY_EXCLUSIVE: Dict[Tuple[str, str], str] = {
    ("write_chapter", "split_outline"): "不能同时写章节和拆分大纲",
    ("modify_roles", "generate_roles"): "修改和生成角色冲突",
}

COMPOUND_RULES: List[Tuple[str, List[str]]] = [
    (r'写一部.*小说|创作.*小说|帮我.*小说|写个.*小说|写本.*小说',
     ["generate_worldview", "generate_roles", "generate_outline"]),
]

HIDDEN_PATTERNS: List[str] = [
    r"(补充|完善|更新|写入|加入|保存|整理).*隐藏.*世界观",
    r"(补充|完善|更新|写入|加入|保存|整理).*隐藏.*设定",
    r"(补充|完善|更新|写入|加入|保存|整理).*(真相|秘密|伏笔|谜团)",
    r"(Canon\s*OS|canon)",
]

# 意图展示文案（id → 中文描述），供 planner 拼接执行计划的可读串。
# 收敛自 intent_router.py 原内联 INTENT_DESCRIPTIONS；键集须与 INTENT_RULES 一致。
INTENT_DESCRIPTIONS: Dict[str, str] = {
    "create_work": "创建新小说作品",
    "generate_roles": "创建/生成新角色",
    "modify_roles": "修改现有角色",
    "generate_worldview": "生成世界观设定",
    "update_canon": "更新 Canon OS / 隐藏设定",
    "generate_timeview": "生成时间观设定",
    "generate_timeline": "生成时间线",
    "generate_outline": "生成故事大纲",
    "split_outline": "拆分大纲为章节",
    "generate_plot": "生成剧情设计",
    "write_chapter": "续写/写章节",
    "delete_chapter": "删除指定章节并保留可恢复备份",
    "rewrite_text": "改写/润色文本",
    "summarize_chapter": "总结/概括章节",
    "check_consistency": "检查设定一致性",
    "chat": "闲聊对话",
    "expand_content": "扩写/丰富内容",
    "generate_dialogue": "生成角色对话",
    "generate_title": "生成标题/命名",
    "analyze_chapter": "分析章节",
    "creative_edit": "开放式创作修改",
}


def build_keyword_patterns() -> Dict[str, str]:
    return {r.id: r.keywords for r in INTENT_RULES.values() if r.keywords}


def build_priority_order() -> List[str]:
    ranked = [r for r in INTENT_RULES.values() if r.priority < 999]
    return [r.id for r in sorted(ranked, key=lambda r: r.priority)]


def build_intent_order() -> List[str]:
    ranked = [r for r in INTENT_RULES.values() if r.order < 999]
    return [r.id for r in sorted(ranked, key=lambda r: r.order)]


def build_prerequisites() -> Dict[str, List[str]]:
    return {r.id: list(r.prereqs) for r in INTENT_RULES.values() if r.prereqs}


def build_strong_anchors() -> List[Tuple[str, str]]:
    ranked = [r for r in INTENT_RULES.values() if r.strong_anchor]
    return [(r.id, r.strong_anchor) for r in sorted(ranked, key=lambda r: r.strong_order)]


def build_structure_checks() -> List[Tuple[str, str, str, Tuple[str, ...]]]:
    """(intent, target_asset, content_type, patterns)，用于 decide_intent.structure_checks。

    排序键是 structure_order（原 structure_checks 手写列表下标），不是 order——
    order 服务于 IntentConflictResolver.INTENT_ORDER，与此处的手写顺序并不总是一致。
    """
    ranked = [r for r in INTENT_RULES.values() if r.structure_patterns]
    ranked.sort(key=lambda r: r.structure_order)
    return [(r.id, r.target_asset, r.content_type, r.structure_patterns) for r in ranked]


def build_step_checks() -> List[Tuple[str, str, str, Tuple[str, ...]]]:
    """(intent, target_asset, content_type, patterns)，用于 _step_from_fragment.checks。

    排序键是 step_order（原 checks 手写列表下标），不是 order——理由同上。
    """
    ranked = [r for r in INTENT_RULES.values() if r.step_patterns]
    ranked.sort(key=lambda r: r.step_order)
    return [(r.id, r.target_asset, r.content_type, r.step_patterns) for r in ranked]
