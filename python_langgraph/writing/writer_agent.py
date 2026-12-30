"""
Writer Agent - 写作生成器
负责章节生成、场景描写、文风控制
v3: Two-pass writing (draft → refine) + craft-focused system prompt
"""

import json
import re
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from ..core.logger import get_logger as _get_logger
_logger = _get_logger("writing.writer_agent")


from ..core.llm import complete, acomplete, astream
from ..memory.narrative_context_engine import OptimizedContext
from ..world.story_state import ArcStage
from .style_engine import StyleEngine, StyleProfile


@dataclass
class ChapterOutput:
    """章节输出"""
    title: str
    content: str
    summary: str = ""
    word_count: int = 0
    tension_change: int = 0
    characters_involved: List[str] = field(default_factory=list)
    events: List[str] = field(default_factory=list)
    new_minor_characters: List[Dict[str, str]] = field(default_factory=list)
    open_threads: Dict[str, Any] = field(default_factory=dict)
    new_promises: List[Dict[str, str]] = field(default_factory=list)
    resolved_promises: List[str] = field(default_factory=list)
    numeric_updates: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "content": self.content,
            "summary": self.summary,
            "word_count": self.word_count,
            "tension_change": self.tension_change,
            "characters_involved": self.characters_involved,
            "events": self.events,
            "new_minor_characters": self.new_minor_characters,
            "open_threads": self.open_threads,
            "new_promises": self.new_promises,
            "resolved_promises": self.resolved_promises,
            "numeric_updates": self.numeric_updates,
        }


def compose_style_instructions(style_profile, style_extra_rules=None) -> str:
    """Style block for the writer SYSTEM prompt: StyleEngine output + pack rules."""
    parts = []
    if style_profile:
        parts.append(StyleEngine().to_prompt(style_profile))
    rules = [str(r).strip() for r in (style_extra_rules or []) if str(r).strip()]
    if rules:
        parts.append("【风格附加规则】\n" + "\n".join(f"- {r}" for r in rules))
    return "\n".join(parts)


class WriterAgent:
    """
    写作生成器 Agent (V5)

    V5: Self-Critic — rule-based inline check, no LLM call.
    Draft → Self-Critic (score<80→Refine, else return draft)
    """

    # v6 system prompt — Writer only handles text expression.
    # Pacing/structure → SceneDirector. Style → StyleEngine. Decisions → CharacterBrain.
    SYSTEM_PROMPT_TEMPLATE = """你是中文小说作者。根据精确指令生成章节正文。

**输出格式：**
直接输出 JSON，包含 content（正文）、summary（摘要）、characters_involved（本章出场角色名单）和 new_minor_characters（本章新申报的次要角色，无则为空数组）：
{{"content": "...", "summary": "...", "characters_involved": ["本章出场的角色名"], "new_minor_characters": [{{"name": "称谓", "role_tag": "身份标签", "description": "一两句描述"}}], "open_threads": {{"location": "结尾时主角所在地点", "present_characters": ["结尾在场角色"], "threats": ["结尾仍未解除的危机，每条一句完整陈述句"], "suspense": ["结尾抛出的悬念"]}}, "new_promises": [{{"text": "本章新埋设的伏笔/悬念/期限，一句陈述", "kind": "hook"}}], "resolved_promises": ["本章回收的伏笔编号，如 P7-1"], "numeric_updates": [{{"key": "倒计时或日期名称", "value": "如 07:12", "direction": "down"}}]}}

**所有字段都必须出现在 JSON 里；没有内容的填空数组 []。**

**characters_involved 要求：列出本章正文中出场或被直接描写的所有有名有姓（或固定代号）的个体，包括新申报的次要角色；使用正文里的称呼原样填写，不填群体与泛称（如“众人”“守卫们”）。**

**open_threads 要求：写完正文后如实填写章节结尾的未清账状态，供下一章承接。不要写对白原句、不要带引号，用第三人称陈述句。**

**叙事账本申报（同样在 JSON 里，无则为空数组）：**
- new_promises：本章新埋设的伏笔/悬念/期限，每条 {{"text": "一句陈述", "kind": "hook|mystery|deadline"}}
- resolved_promises：本章回收的伏笔（写上下文【未回收的伏笔/承诺】里给出的编号，如 "P7-1"）
- numeric_updates：本章出现的倒计时/日期等数值状态终值，每条 {{"key": "名称", "value": "如 07:12", "direction": "down|up|free"}}；必须与上下文【数值状态快照】保持连续

**正文长度要求：{word_min}-{word_max} 个中文字符（按 content 的 len() 统计，不是英文 words；必须优先满足下限，宁可接近上限，不要短于下限）**
**张力目标：{tension_target}/100**

**写作执行规则：**
- 严格按照【场景节拍】中的每个 beat 顺序、情绪目标和字数建议写作
- 不得自行决定剧情走向、节奏变化或人物决策
- 每个场景按照给定的 beat_type（pressure/reveal/deflection/climax）展开
- 少解释，多呈现。不要用"轮廓浮现/阴影笼罩/基石裂开/危机坍缩"等抽象总结替读者下判断
- 每个重大揭示后，必须写人物的具体动作、生理反应、旧记忆或一句有潜台词的短对话
- 技术信息只保留推动剧情所需的部分，其余转成可感知的压力和画面
- content 中只能保留章节标题和小说正文，不得输出 Markdown 标题、场景/节拍编号、提纲标签，尤其禁止出现"### 场景1：..."这类内部结构行
- 对话一律使用全角引号“”，禁止使用半角引号 " 或直角引号「」
- 正文中禁止出现"第N章""上一章""本章"等章节交叉引用，禁止"读者""伏笔""悬念"等叙述者视角词汇（章节标题行除外）；前情回忆必须写成角色的记忆或感知
- 同一生理反应描写（如"瞳孔骤然收缩""手指无意识地敲击"）每章最多出现两次，重复处改用该角色独有的动作

{style_instructions}

{genre_rule}

{genre_guidelines}

{drama_guidelines}

{isolation_rules}

{continuity_rules}

{behavior_constraints}"""

    # 精修系统提示（强调细节打磨和一致性）
    REFINE_PROMPT_TEMPLATE = """你是中文小说编辑。请对以下章节初稿进行精修。

**精修目标：**
1. 对话润色：让每句对话更符合角色性格，减少解释性叙述
2. 描写增强：添加感官细节，让场景更生动
3. 节奏调整：紧张处加快，抒情处放缓
4. 情感深化：通过角色的行动、表情、内心活动展现情感层次
5. 连贯性：确保章节内部逻辑自洽，前后呼应
6. 人物化：删除抽象总结句，把结论改成动作、记忆、对话和感官细节
7. 格式清理：删除 Markdown 标题、场景/节拍编号、提纲标签，只保留章节标题和小说正文

**保留要求：**
- 保持原有场景顺序和结构
- 保持原有剧情走向和关键事件
- 扩写或压缩到正文长度范围（{word_min}-{word_max} 个中文字符，按 content 的 len() 统计；短于下限时必须补足场景、动作、记忆和对话）
- 不要改变角色关系和设定

**输出格式：**
直接输出 JSON，包含 content（精修后正文）和 summary（摘要）：
{{"content": "精修后的正文...", "summary": "本章摘要", "open_threads": {{"location": "结尾地点", "present_characters": ["结尾在场角色"], "threats": ["未解除危机"], "suspense": ["悬念"]}}, "new_promises": [], "resolved_promises": [], "numeric_updates": []}}

{genre_rule}

{continuity_rules}

{behavior_constraints}"""

    ISOLATION_RULES = """作品数据隔离规则：
1) 你只能使用本次输入中给出的当前作品信息，禁止引用任何"其他作品"的角色名或设定。
2) 把本次任务视为全新独立会话，不继承历史回答中的专有名词。
3) 如果当前作品是新建作品且角色设定为空，必须重新发明一套全新姓名，不复用你常见模板名。"""

    CONTINUITY_RULES = """连续性硬约束：
1) 人物设定必须与"角色设定"一致，不擅自改名、改关系、改能力边界。
2) 时间顺序必须与"时间线"一致，若用户请求冲突，先在文中给出合理过渡再推进。
3) 事件因果自洽，不凭空出现关键道具/信息。
4) 若信息不足，优先保守写法，不要编造会破坏后续一致性的事实。
5) 章节内容在不与【既定事实】矛盾的前提下遵循"本章大纲"的剧情安排和"关键事件"列表，不得跳过或替换指定情节，不得将其他章节的大纲内容写入本章；大纲中已经发生过的事件不得重演，只能作为既成事实推进其后果。
6) 【角色认知边界】角色只能基于自己已知的事实行动和推理，不得使用未知信息。"知道"一个事实意味着该角色亲眼目睹、亲身经历、或从其他角色处得知。禁止任一角色在未获得信息的情况下做出准确判断或展现"未卜先知"。
7) 【角色分级创建规则】主要角色严禁在正文中虚构：有名有姓、承担剧情功能的主要角色必须来自"作品已设定角色"列表，不得新造。剧情确实需要新的功能性次要角色（店小二、守卫、信使等路人）时，允许给其起可追踪的具体称谓（真名或固定代号），并且必须在输出 JSON 的 new_minor_characters 字段中申报（每章最多 3 个，格式 {"name","role_tag","description"}）；未申报的新名字视为违规。仍然严禁用一次性模糊泛指（"神秘老人""神秘黑衣人""一名路人""围观群众"等）称呼有姓名、对话或特征描写的个体；无戏份的群体只能作背景描写（如"街上行人熙攘"）。若剧情需要身份保密的角色，不要用模糊泛指——使用其在角色列表中注册的代号角色名（如"灰袍人"），保持跨章指代一致，真实身份由系统的隐藏设定管理。"""

    GENRE_RULES = {
        "玄幻": "保留境界成长、势力博弈与资源争夺，术法体系需有层级与代价，避免现代口语过重。",
        "仙侠": "强化修行门派、因果机缘与道心冲突，术法/法宝命名要有古风语感，节奏可张弛有度。",
        "武侠": "古代江湖背景，武学体系为核心（内功、轻功、招式），兵器拳脚为主，帮派宗门林立。人物对话需有古风侠气，情节围绕侠义恩仇、门派斗争、江湖奇遇展开。严禁出现现代科技、警匪、侦探事务所等设定。",
        "都市": "场景与职业生活要贴近现代城市现实，对话口语自然，冲突多来自人际/职场/利益。",
        "历史": "遵守时代制度与称谓礼制，避免现代词汇穿帮，事件因果需符合历史语境。",
        "科幻": "现代或未来科技背景。核心技术设定（如AI/星际航行/赛博朋克/基因改造）要自洽并推动剧情。冲突围绕技术边界与社会后果展开。严禁出现修仙/内力/真气/武功/法术/魔法/神仙/妖魔/宗门等奇幻元素。角色能力来自科技/基因/训练/义体改造，不可来自修炼/奇遇/传承。人物对话现代自然，无古风。",
        "悬疑": "信息披露要分层，线索与误导并行，推理链可回溯，避免过早揭底。营造冷峻压抑氛围。",
        "言情": "情感推进要有阶段与阻力，人物情绪变化细腻，互动避免模板化台词。",
        "游戏": "规则、数值或副本机制要明确，成长反馈清晰，任务驱动与剧情驱动结合。",
        "其他": "保持文风统一，围绕当前设定推进剧情，避免跳脱题材。",
    }

    def __init__(
        self,
        model_config: Optional[Dict[str, Any]] = None,
        default_word_min: int = 600,
        default_word_max: int = 1200,
        default_summary_min: int = 100,
        default_summary_max: int = 200,
    ):
        self.model_config = model_config or {}
        self.default_word_min = default_word_min
        self.default_word_max = default_word_max
        self.default_summary_min = default_summary_min
        self.default_summary_max = default_summary_max

    def _llm_timeout(self) -> int:
        raw_timeout = self.model_config.get("timeout")
        if raw_timeout not in (None, ""):
            try:
                return max(1, int(raw_timeout))
            except (TypeError, ValueError):
                pass

        try:
            max_tokens = int(self.model_config.get("max_tokens", 2000) or 2000)
        except (TypeError, ValueError):
            max_tokens = 2000
        if max_tokens >= 6000:
            return 180
        if max_tokens >= 4000:
            return 120
        return 60

    async def write(
        self,
        context: OptimizedContext,
        word_count: Optional[int] = None,
        word_min: Optional[int] = None,
        word_max: Optional[int] = None,
        scenes: Optional[List[dict]] = None,
        style_profile: Optional[StyleProfile] = None,
        genre_guidelines: str = "",
        drama_guidelines: str = "",
        style_extra_rules: Optional[List[str]] = None,
        critic_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> ChapterOutput:
        """
        生成章节（默认使用两遍写作：首稿 → 精修）

        Args:
            context: 写作上下文
            word_count: 目标正文字符数（向后兼容）
            word_min: 最小正文字符数
            word_max: 最大正文字符数
            scenes: 可选的场景计划列表
            style_profile: v6 P5 StyleProfile for prose style control
            genre_guidelines: v6 Phase 3 genre plugin writer guidelines
            critic_dimensions: 题材加权评审维度（genre plugin），注入 Draft→Refine 循环的 critic

        Returns:
            ChapterOutput 章节输出
        """
        if word_min is None:
            word_min = self.model_config.get("chapter_word_min", self.default_word_min)
        if word_max is None:
            word_max = self.model_config.get("chapter_word_max", self.default_word_max)
        if word_count is not None and word_min == self.default_word_min and word_max == self.default_word_max:
            word_min = word_count - 200
            word_max = word_count + 200

        # v6 P5: style instructions from StyleEngine + style pack extra rules
        style_instructions = compose_style_instructions(style_profile, style_extra_rules)

        use_refinement = self.model_config.get("chapter_refinement", True)

        if use_refinement:
            return await self._write_with_refinement(
                context, word_min, word_max, scenes, style_instructions, genre_guidelines, drama_guidelines,
                critic_dimensions=critic_dimensions,
            )
        else:
            return await self._write_single_pass(context, word_min, word_max, scenes, style_instructions, genre_guidelines, drama_guidelines)

    async def _write_single_pass(
        self,
        context: OptimizedContext,
        word_min: int,
        word_max: int,
        scenes: Optional[List[dict]] = None,
        style_instructions: str = "",
        genre_guidelines: str = "",
        drama_guidelines: str = "",
    ) -> ChapterOutput:
        """单遍写作（向后兼容）"""
        system_prompt = self._build_system_prompt(
            genre=context.novel_genre,
            tension_target=context.tension_target,
            word_min=word_min,
            word_max=word_max,
            behavior_constraints=context.behavior_constraints,
            style_instructions=style_instructions,
            genre_guidelines=genre_guidelines,
            drama_guidelines=drama_guidelines,
        )
        user_prompt = self._context_prompt(context)
        if scenes:
            user_prompt = f"{user_prompt}\n\n{self._format_scene_hint(scenes)}"

        response = await self._call_llm(
            system_prompt, user_prompt, cache_hint=self._context_cache_hint(context)
        )
        return self._parse_response(response, context.current_chapter_title)

    async def _write_with_refinement(
        self,
        context: OptimizedContext,
        word_min: int,
        word_max: int,
        scenes: Optional[List[dict]] = None,
        style_instructions: str = "",
        genre_guidelines: str = "",
        drama_guidelines: str = "",
        critic_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> ChapterOutput:
        """两遍写作：首稿 → 精修"""
        genre = context.novel_genre
        tension = context.tension_target
        constraints = context.behavior_constraints

        # --- Pass 1: Draft ---
        draft_prompt = self._build_system_prompt(
            genre=genre, tension_target=tension,
            word_min=word_min, word_max=word_max,
            behavior_constraints=constraints,
            style_instructions=style_instructions,
            genre_guidelines=genre_guidelines,
            drama_guidelines=drama_guidelines,
        )
        user_prompt = self._context_prompt(context)
        if scenes:
            user_prompt = f"{user_prompt}\n\n{self._format_scene_hint(scenes)}"

        _logger.info(f"Pass 1/2: generating draft ({word_min}-{word_max} chars)...")
        draft_response = await self._call_llm(
            draft_prompt, user_prompt, cache_hint=self._context_cache_hint(context)
        )
        draft = self._parse_response(draft_response, context.current_chapter_title)

        if not draft.content:
            _logger.info(f"Draft too short ({len(draft.content)} chars), cannot refine")
            return draft

        refinement_mode = str(self.model_config.get("chapter_refinement", True) or "").strip().lower()
        if refinement_mode == "length_only":
            inspection = {
                "critic_score": 100,
                "critic_hint": "",
                "inspector_score": 100,
                "inspector_context": "",
                "humanization_score": 100,
                "humanization_context": "",
                "needs_refine": len(draft.content) < word_min,
                "repair_issues": [],
            }
        else:
            inspection = await self._inspect_draft(draft.content, scenes, constraints, critic_dimensions)
        if len(draft.content) < word_min:
            inspection["needs_refine"] = True
            inspection.setdefault("repair_issues", [])
            inspection["repair_issues"].insert(
                0,
                f"篇幅不足：当前约{len(draft.content)}字，必须扩写到{word_min}-{word_max}字；扩写时补足场景、人物动作、记忆、对话和悬念推进。",
            )
            _logger.info(f"Draft short ({len(draft.content)} chars), forcing refinement")
        if not inspection["needs_refine"]:
            _logger.info(
                f"Draft accepted: critic={inspection['critic_score']} inspector={inspection['inspector_score']}"
            )
            return draft

        _logger.info(f"Pass 2/2: refining draft ({len(draft.content)} chars)...")

        # --- Pass 2: Refine ---
        refine_system = self._build_refine_prompt(
            genre=genre, word_min=word_min, word_max=word_max,
            behavior_constraints=constraints,
        )

        refine_user = self._build_refine_user_prompt(context, draft.content, scenes, inspection)

        refine_response = await self._call_llm(
            refine_system, refine_user, cache_hint=self._context_cache_hint(context)
        )
        refined = self._parse_response(refine_response, context.current_chapter_title)

        # If refinement produced bad output, fall back to draft
        if not refined.content or len(refined.content) < max(100, word_min * 0.3):
            _logger.error(f"Refinement failed (got {len(refined.content)} chars), using draft")
            return draft

        if len(refined.content) < word_min and refinement_mode != "length_only":
            length_inspection = dict(inspection)
            length_inspection["repair_issues"] = [
                (
                    f"精修后篇幅仍不足：当前约{len(refined.content)}字，必须补到"
                    f"{word_min}-{word_max}字。不要新增主线事实，只扩展已有场景中的"
                    "人物动作、环境压力、心理停顿、记忆闪回和有潜台词的短对话。"
                )
            ]
            _logger.info(f"Refined draft still short ({len(refined.content)} chars), expanding once more")
            expand_user = self._build_refine_user_prompt(context, refined.content, scenes, length_inspection)
            expand_response = await self._call_llm(
                refine_system, expand_user, cache_hint=self._context_cache_hint(context)
            )
            expanded = self._parse_response(expand_response, context.current_chapter_title)
            if expanded.content and len(expanded.content) >= len(refined.content):
                if not expanded.summary and refined.summary:
                    expanded.summary = refined.summary
                refined = expanded

        # Keep draft summary if refinement didn't produce one
        if not refined.summary and draft.summary:
            refined.summary = draft.summary

        # 精修不产生新申报；若初稿有申报而精修输出为空，保留初稿的申报
        if not refined.new_minor_characters and draft.new_minor_characters:
            refined.new_minor_characters = draft.new_minor_characters
        if not refined.characters_involved and draft.characters_involved:
            refined.characters_involved = draft.characters_involved

        # --- Pass 3: 回验精修结果，拒绝越改越差 ---
        # 此前 refine 后不再检测，精修质量无验证（可能越改越差也照单全收）。
        # writer_critic_recheck（默认开启）时重跑一轮检查，综合分明显退步则回退初稿。
        if bool(self.model_config.get("writer_critic_recheck", True)):
            try:
                re_inspection = await self._inspect_draft(refined.content, scenes, constraints, critic_dimensions)
                if self._inspection_regressed(inspection, re_inspection):
                    _logger.warning(
                        f"Refinement regression detected "
                        f"(draft composite={self._composite_score(inspection)}, "
                        f"refined composite={self._composite_score(re_inspection)}), keeping draft"
                    )
                    refined = draft
            except Exception as e:
                _logger.warning(f"Refinement recheck failed (non-fatal): {e}")

        _logger.info(f"Refinement complete: {len(draft.content)} → {len(refined.content)} chars")
        return refined

    @staticmethod
    def _composite_score(inspection: Dict[str, Any]) -> int:
        """综合分 = critic/inspector/humanization 三分量最小值。"""
        return min(
            int(inspection.get("critic_score") or 100),
            int(inspection.get("inspector_score") or 100),
            int(inspection.get("humanization_score") or 100),
        )

    @classmethod
    def _inspection_regressed(cls, before: Dict[str, Any], after: Dict[str, Any]) -> bool:
        """精修退步判定：综合分下降超过容差（2 分）且未达到通过线。"""
        tolerance = 2
        return cls._composite_score(after) < cls._composite_score(before) - tolerance

    async def _inspect_draft(
        self,
        draft: str,
        scenes: Optional[List[dict]],
        constraints: str,
        critic_dimensions: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Run rule/LLM checks and decide whether refinement is needed.

        writer_critic_llm（默认开启）时评审走 LLM：5 个基础维度 + 题材加权维度
        （critic_dimensions，genre plugin 提供）——此前 CriticAgent(llm_fn=None) 强制
        规则兜底，pacing/emotion 等文学性维度从不真正执行。
        LLM 评审失败时 CriticAgent 自动回退规则评估，不阻断写作。
        """
        critic_score_value = 100
        critic_hint = ""
        repair_issues: List[str] = []
        try:
            from ..critic_agent import CriticAgent
            use_llm_critic = bool(self.model_config.get("writer_critic_llm", True))
            critic = CriticAgent(
                async_llm_fn=self._critic_async_llm if use_llm_critic else None,
            )
            critic_score = await critic.evaluate_async(
                draft,
                scenes=scenes,
                behavior_constraints=constraints,
                extra_dimensions=critic_dimensions,
            )
            critic_score_value = getattr(critic_score, "overall_score", 100)
            critic_hint = critic.build_refine_hint(critic_score)
            try:
                from .repair_agent import RepairAgent
                repair = RepairAgent()
                if repair.needs_repair(critic_score):
                    repair_issues.extend(repair.extract_issues(critic_score))
            except Exception:
                pass
            if critic_hint:
                _logger.info(f"Critic: {critic_score_value}/100")
        except Exception:
            pass

        inspector_score = 100
        inspector_context = ""
        inspector_passed = True
        try:
            from .narrative_inspector import NarrativeInspector
            inspector = NarrativeInspector()
            result = inspector.inspect(str(draft))
            inspector_score = result.get("score", 100)
            inspector_passed = result.get("passed", True)
            if result.get("issues"):
                inspector_context = inspector.build_context(result)
                repair_issues.extend([i.description for i in result["issues"]])
                _logger.info(f"Inspector: {len(result['issues'])} issues (score:{inspector_score})")
        except Exception:
            pass

        humanization_score = 100
        humanization_context = ""
        try:
            from .humanization_check import HumanizationCheck
            humanization = HumanizationCheck()
            h_result = humanization.inspect(str(draft))
            humanization_score = h_result.score
            if h_result.issues:
                humanization_context = humanization.build_context(h_result)
                if h_result.score < 80 or any(i.severity in ("critical", "high") for i in h_result.issues):
                    repair_issues.extend([i.description for i in h_result.issues])
                _logger.info(f"Humanization: {len(h_result.issues)} issues (score:{humanization_score})")
        except Exception:
            pass

        needs_refine = (
            critic_score_value < 80
            or inspector_score < 80
            or humanization_score < 80
            or not inspector_passed
            or bool(repair_issues)
        )
        return {
            "critic_score": critic_score_value,
            "critic_hint": critic_hint,
            "inspector_score": inspector_score,
            "inspector_context": inspector_context,
            "humanization_score": humanization_score,
            "humanization_context": humanization_context,
            "needs_refine": needs_refine,
            "repair_issues": repair_issues[:8],
        }

    def _build_refine_user_prompt(
        self,
        context: OptimizedContext,
        draft_content: str,
        scenes: Optional[List[dict]],
        inspection: Dict[str, Any],
    ) -> str:
        """Build refine prompt from critic, inspector, repair hints, and critical context."""
        refine_parts = []
        if inspection.get("critic_hint"):
            refine_parts.append(inspection["critic_hint"])
            refine_parts.append("")
        if inspection.get("inspector_context"):
            refine_parts.append(inspection["inspector_context"])
            refine_parts.append("")
        if inspection.get("humanization_context"):
            refine_parts.append(inspection["humanization_context"])
            refine_parts.append("")
        if inspection.get("repair_issues"):
            try:
                from .repair_agent import RepairAgent
                refine_parts.append(RepairAgent().build_repair_prompt(draft_content, inspection["repair_issues"]))
                refine_parts.append("")
            except Exception:
                refine_parts.append("【待修复】")
                refine_parts.extend(f"- {i}" for i in inspection["repair_issues"])
                refine_parts.append("")
        if scenes:
            refine_parts.append("【场景计划 — 请确保精修后仍覆盖以下场景】")
            refine_parts.append(self._format_scene_hint(scenes))
            refine_parts.append("")

        context_os_prompt = str(getattr(context, "context_os_prompt", "") or "").strip()
        if context_os_prompt:
            refine_parts.append("【Context OS】")
            refine_parts.append(context_os_prompt)
            refine_parts.append("")

        for section in context.sections:
            if section.priority <= 1 and section.name not in ("用户请求", "作品信息"):
                refine_parts.append(f"【{section.name}】")
                content = section.content[:1500] if len(section.content) > 1500 else section.content
                refine_parts.append(content)
                refine_parts.append("")

        refine_parts.append("【初稿正文 — 请在此基础上精修】")
        refine_parts.append(draft_content)
        refine_parts.append("")
        refine_parts.append("【用户请求 — 最终输出必须满足】")
        refine_parts.append(context.user_request or "生成章节")
        return "\n".join(refine_parts)

    async def write_scene(
        self,
        context: OptimizedContext,
        scene_description: str,
        characters: List[str],
        mood: str = "neutral",
    ) -> str:
        """生成场景描写"""
        mood_prompts = {
            "tense": "场景紧张，注重细节和节奏感",
            "peaceful": "场景平和，注重氛围和情感",
            "emotional": "场景情感丰富，注重内心描写",
            "action": "场景动作激烈，注重动态描写",
            "neutral": "场景自然，注重真实感",
        }

        system_prompt = f"""你是中文小说作者，负责生成场景描写。

场景要求：
- 氛围：{mood_prompts.get(mood, mood_prompts['neutral'])}
- 角色：{', '.join(characters)}
- 类型：{context.novel_genre}

只输出场景正文，不要其他内容。"""

        user_prompt = f"""场景描述：{scene_description}

{self._context_prompt(context)}"""

        response = await self._call_llm(system_prompt, user_prompt)
        return response.strip()

    async def write_dialogue(
        self,
        context: OptimizedContext,
        characters: List[str],
        topic: str,
        tone: str = "natural",
    ) -> str:
        """生成对话"""
        system_prompt = f"""你是中文小说作者，负责生成角色对话。

对话要求：
- 角色：{', '.join(characters)}
- 主题：{topic}
- 基调：{tone}
- 类型：{context.novel_genre}

对话要自然流畅，符合角色性格。只输出对话内容，不要其他内容。"""

        user_prompt = self._context_prompt(context)
        response = await self._call_llm(system_prompt, user_prompt)
        return response.strip()

    def _context_prompt(self, context: OptimizedContext) -> str:
        """Return legacy optimized prompt plus optional Context OS packet content."""
        if hasattr(context, "to_prompt"):
            base = context.to_prompt()
        elif hasattr(context, "to_prompt_string"):
            base = context.to_prompt_string()
        else:
            base = str(context or "")
        context_os_prompt = str(getattr(context, "context_os_prompt", "") or "").strip()
        if not context_os_prompt:
            return base
        metadata = getattr(context, "context_os_metadata", {}) or {}
        stage = metadata.get("stage") if isinstance(metadata, dict) else ""
        heading = f"【Context OS{f' / {stage}' if stage else ''}】"
        return "\n\n".join(part for part in [base, heading, context_os_prompt] if part)

    def _build_system_prompt(
        self,
        genre: str,
        tension_target: int,
        word_min: int = 600,
        word_max: int = 1200,
        behavior_constraints: str = "",
        style_instructions: str = "",
        genre_guidelines: str = "",
        drama_guidelines: str = "",
    ) -> str:
        """构建首稿系统提示"""
        genre_rule = self.GENRE_RULES.get(genre, self.GENRE_RULES["其他"])
        genre_rule = f"类型约束：{genre_rule}"

        compact_constraints = ""
        if behavior_constraints:
            compact_constraints = behavior_constraints[:2500]
            if len(behavior_constraints) > 2500:
                compact_constraints += "\n...(行为约束已截断，核心规则已包含)"

        return self.SYSTEM_PROMPT_TEMPLATE.format(
            word_min=word_min,
            word_max=word_max,
            tension_target=tension_target,
            genre_rule=genre_rule,
            isolation_rules=self.ISOLATION_RULES,
            continuity_rules=self.CONTINUITY_RULES,
            behavior_constraints=f"角色行为约束：\n{compact_constraints}" if compact_constraints else "",
            style_instructions=style_instructions,
            genre_guidelines=genre_guidelines,
            drama_guidelines=drama_guidelines,
        )

    def _build_refine_prompt(
        self,
        genre: str,
        word_min: int = 600,
        word_max: int = 1200,
        behavior_constraints: str = "",
    ) -> str:
        """构建精修系统提示"""
        genre_rule = self.GENRE_RULES.get(genre, self.GENRE_RULES["其他"])
        genre_rule = f"类型约束：{genre_rule}"

        compact_constraints = ""
        if behavior_constraints:
            compact_constraints = behavior_constraints[:2000]
            if len(behavior_constraints) > 2000:
                compact_constraints += "\n...(已截断)"

        return self.REFINE_PROMPT_TEMPLATE.format(
            word_min=word_min,
            word_max=word_max,
            genre_rule=genre_rule,
            continuity_rules=self.CONTINUITY_RULES,
            behavior_constraints=f"角色行为约束：\n{compact_constraints}" if compact_constraints else "",
        )

    @staticmethod
    def _format_scene_hint(scenes: List[dict]) -> str:
        """Format scene plans as structured writing instructions (v3 with beats/tension/goals)."""
        lines = ["【场景写作顺序 — 内部写作计划；必须覆盖这些场景，但禁止把场景/节拍编号或 Markdown 标题写进正文】"]
        for i, s in enumerate(scenes):
            title = s.get("title", f"场景{i + 1}")
            obj = s.get("objective", "")
            conf = s.get("conflict", "")
            reveal = s.get("reveal", "")
            emo = s.get("emotional_change", "")
            rel = s.get("relationship_change", "")
            chars = s.get("characters", [])
            loc = s.get("location", "")
            wc = s.get("word_count_target", 0)
            reader_goal = s.get("reader_goal", "")
            emotion_goal = s.get("emotion_goal", "")
            drama_type = s.get("drama_type", "")
            beats = s.get("beats", [])
            t_start = s.get("tension_start", 50)
            t_end = s.get("tension_end", 60)

            lines.append(f"\n场景{i + 1}：{title}")
            lines.append(f"  写作目标：{obj}")
            lines.append(f"  核心冲突：{conf}")
            lines.append(f"  需要揭示：{reveal}")
            if reader_goal or emotion_goal:
                goals = [g for g in [f"读者体验:{reader_goal}", f"情感目标:{emotion_goal}"] if ":" in g and g.split(":")[1]]
                lines.append(f"  叙事目标：{' | '.join(goals)}")
            if drama_type:
                drama_labels = {"reveal": "揭示真相", "reversal": "反转", "escalation": "冲突升级", "delay": "延宕蓄势", "misdirection": "误导转向"}
                lines.append(f"  戏剧类型：{drama_labels.get(drama_type, drama_type)}")
            if beats:
                lines.append(f"  节拍结构（{t_start:.0f}→{t_end:.0f}张力）：")
                for b in beats:
                    if isinstance(b, dict):
                        bt = b.get("beat_type", b.get("type", ""))
                        bd = b.get("description", b.get("desc", ""))
                        bc = b.get("target_character", b.get("target", ""))
                        bi = b.get("intensity", 5)
                        beat_labels = {"pressure": "施压", "deflection": "转折", "reveal": "揭示", "relationship_shift": "关系变化", "climax": "高潮"}
                        label = beat_labels.get(bt, bt)
                        target = f" → {bc}" if bc else ""
                        lines.append(f"    [{label}] {bd}{target} (强度:{bi:.0f})")
            if emo:
                lines.append(f"  情感弧线：{emo}")
            if rel:
                lines.append(f"  关系变化：{rel}")
            if chars:
                chars_str = ", ".join(chars) if isinstance(chars, list) else str(chars)
                lines.append(f"  出场角色：{chars_str}")
            if loc:
                lines.append(f"  地点：{loc}")
            if wc:
                lines.append(f"  参考字数：{wc}字")
        return "\n".join(lines)

    async def _critic_async_llm(self, prompt: str) -> str:
        """CriticAgent 的单参 LLM 适配器：prompt 已含完整评审指令（含动态题材维度），
        作为 user 消息发送；system 留空。复用 writer 同一模型配置与超时策略。"""
        return await acomplete(
            system="",
            user=prompt,
            provider=self.model_config.get("provider", "openai_compatible"),
            api_key=self.model_config.get("api_key", ""),
            base_url=self.model_config.get("base_url", ""),
            model=self.model_config.get("model", "gpt-4o-mini"),
            chat_path=self.model_config.get("chat_path", ""),
            anthropic_version=self.model_config.get("anthropic_version", "2023-06-01"),
            temperature=self.model_config.get("temperature", 0.75),
            max_tokens=self.model_config.get("max_tokens", 2000),
            proxy=self.model_config.get("proxy", ""),
            timeout=self._llm_timeout(),
        )

    @staticmethod
    def _context_cache_hint(context: OptimizedContext) -> Optional[dict]:
        """提取 Context OS 组装时生成的稳定前缀缓存提示。

        cache_hint 由 chapter_pipeline/context.py 的 _attach_context_os 挂载，
        描述稳定层（世界观/角色卡等）/动态层（本章大纲等）的 token 估算，
        Anthropic 传输层据此给 system 打 cache_control（ephemeral）。
        """
        try:
            metadata = getattr(context, "context_os_metadata", None)
            if isinstance(metadata, dict):
                hint = metadata.get("cache_hint")
                if isinstance(hint, dict):
                    return hint
        except Exception:
            pass
        return None

    async def _call_llm(self, system: str, user: str, cache_hint: Optional[dict] = None) -> str:
        """调用 LLM（原生异步：draft 生成不再阻塞事件循环，v7.2 P1）"""
        streamed = await self._maybe_stream(system, user, cache_hint)
        if streamed is not None:
            return streamed
        response = await acomplete(
            system=system,
            user=user,
            provider=self.model_config.get("provider", "openai_compatible"),
            api_key=self.model_config.get("api_key", ""),
            base_url=self.model_config.get("base_url", ""),
            model=self.model_config.get("model", "gpt-4o-mini"),
            chat_path=self.model_config.get("chat_path", ""),
            anthropic_version=self.model_config.get("anthropic_version", "2023-06-01"),
            temperature=self.model_config.get("temperature", 0.75),
            max_tokens=self.model_config.get("max_tokens", 2000),
            proxy=self.model_config.get("proxy", ""),
            timeout=self._llm_timeout(),
            cache_hint=cache_hint,
        )
        return response

    async def _maybe_stream(self, system: str, user: str, cache_hint: Optional[dict] = None):
        """v7.2 P2: when a token callback is set, stream deltas to the UI while
        accumulating the full response (structured-JSON parsing stays unchanged).
        Returns the joined text, or None to signal the caller to use acomplete."""
        token_cb = getattr(self, "_token_callback", None)
        if token_cb is None:
            return None
        chat_path = self.model_config.get("chat_path", "")
        if chat_path and chat_path != "chat/completions":
            return None  # custom endpoints are not supported by the stream path
        try:
            parts: List[str] = []
            async for delta in astream(
                system=system, user=user,
                provider=self.model_config.get("provider", "openai_compatible"),
                api_key=self.model_config.get("api_key", ""),
                base_url=self.model_config.get("base_url", ""),
                model=self.model_config.get("model", "gpt-4o-mini"),
                anthropic_version=self.model_config.get("anthropic_version", "2023-06-01"),
                temperature=self.model_config.get("temperature", 0.75),
                max_tokens=self.model_config.get("max_tokens", 2000),
                proxy=self.model_config.get("proxy", ""),
                timeout=self._llm_timeout(),
                cache_hint=cache_hint,
            ):
                parts.append(delta)
                try:
                    await token_cb(delta)
                except Exception:
                    pass
            return "".join(parts) if parts else None
        except Exception as e:
            _logger.warning(
                f"stream failed, falling back to non-stream: {type(e).__name__}: {e!s} repr={e!r}",
                exc_info=True,
            )
            return None

    @staticmethod
    def _derive_title(default_title: str, content: str) -> str:
        """Prefer the bound chapter title; else recover it from the content's
        first line (models put "第N章 ..." there); placeholder only as last
        resort — a placeholder title gets persisted and prepended to the
        chapter body as a redundant line (test9: "新章节")."""
        if default_title:
            return default_title
        first_line = str(content or "").lstrip().split("\n", 1)[0].strip().lstrip("#").strip()
        if first_line and len(first_line) <= 40 and re.match(
            r"^第[一二两三四五六七八九十百千零〇\d]+章", first_line
        ):
            return first_line
        return "新章节"

    def _parse_response(
        self,
        response: str,
        default_title: str = "",
    ) -> ChapterOutput:
        """解析 LLM 响应，优先提取 JSON，失败时用全文"""
        content = ""
        summary = ""

        response = response.strip()

        # 移除可能的 markdown 代码块
        if response.startswith("```"):
            response = re.sub(r'^```(?:json)?\s*', '', response)
            response = re.sub(r'\s*```\s*$', '', response)

        # Try direct JSON parse first
        try:
            data = json.loads(response)
            if isinstance(data, dict):
                content = data.get("content", "")
                summary = data.get("summary", "")
                if content:
                    content = self._sanitize_chapter_content(content)
                    return ChapterOutput(
                        title=self._derive_title(default_title, content),
                        content=content, summary=summary, word_count=len(content),
                        characters_involved=self._sanitize_name_list(data.get("characters_involved")),
                        new_minor_characters=self._sanitize_minor_declarations(data.get("new_minor_characters")),
                        open_threads=self._sanitize_open_threads(data.get("open_threads")),
                        **self._sanitize_ledger_fields(data),
                    )
        except json.JSONDecodeError:
            pass

        # Repair unescaped inner quotes (e.g. half-width dialogue quotes inside
        # "content") before falling back to lossy scans — otherwise the whole
        # response degrades to content-only and summary is lost.
        from ..core.json_utils import loads_with_repair
        repaired = loads_with_repair(response)
        if isinstance(repaired, dict):
            content = repaired.get("content", "")
            summary = repaired.get("summary", "")
            if content:
                content = self._sanitize_chapter_content(content)
                return ChapterOutput(
                    title=self._derive_title(default_title, content),
                    content=content, summary=summary, word_count=len(content),
                    characters_involved=self._sanitize_name_list(repaired.get("characters_involved")),
                    new_minor_characters=self._sanitize_minor_declarations(repaired.get("new_minor_characters")),
                    open_threads=self._sanitize_open_threads(repaired.get("open_threads")),
                    **self._sanitize_ledger_fields(repaired),
                )

        # Scan for JSON objects containing "content" or "summary"
        decoder = json.JSONDecoder()
        for key_marker in ['"content"', '"summary"']:
            search_from = 0
            while True:
                idx = response.find(key_marker, search_from)
                if idx == -1:
                    break
                brace_start = response.rfind('{', 0, idx)
                if brace_start == -1:
                    search_from = idx + len(key_marker)
                    continue
                try:
                    data, _ = decoder.raw_decode(response[brace_start:])
                    if isinstance(data, dict):
                        content = data.get("content", "") or content
                        summary = data.get("summary", "") or summary
                        if content or summary:
                            content = self._sanitize_chapter_content(content)
                            return ChapterOutput(
                                title=self._derive_title(default_title, content),
                                content=content, summary=summary, word_count=len(content),
                                characters_involved=self._sanitize_name_list(data.get("characters_involved")),
                                new_minor_characters=self._sanitize_minor_declarations(data.get("new_minor_characters")),
                            )
                except json.JSONDecodeError:
                    pass
                search_from = idx + len(key_marker)

        # Some real models return JSON-looking text with literal newlines inside
        # string values. It is invalid JSON, but the fields are still recoverable.
        loose_content = self._extract_loose_json_field(response, "content", ("summary",))
        loose_summary = self._extract_loose_json_field(response, "summary", ())
        if loose_content:
            content = self._sanitize_chapter_content(loose_content)
            summary = loose_summary or summary
            return ChapterOutput(
                title=self._derive_title(default_title, content),
                content=content,
                summary=summary,
                word_count=len(content),
                tension_change=self._estimate_tension_change(content),
            )

        # Fallback: use entire response as content
        if not content:
            content = response
        content = self._sanitize_chapter_content(content)

        if not summary and content:
            # test12 ch3：原实现是 content[:150]+"..."，把标题行和半句正文
            # 当摘要存盘并喂给下一章上下文；改用统一兜底（跳标题行 + 断句）
            summary = self.fallback_summary(content)

        word_count = len(content)
        tension_change = self._estimate_tension_change(content)

        return ChapterOutput(
            title=self._derive_title(default_title, content),
            content=content,
            summary=summary,
            word_count=word_count,
            tension_change=tension_change,
            events=[],
        )

    @classmethod
    def _sanitize_minor_declarations(cls, value: Any) -> List[Dict[str, str]]:
        """new_minor_characters 申报清洗：非法输入视为无申报（spec 错误处理）。"""
        from ..character.tier import MINOR_PER_CHAPTER_LIMIT
        if not isinstance(value, list):
            return []
        cleaned: List[Dict[str, str]] = []
        for entry in value:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if not name:
                continue
            cleaned.append({
                "name": name,
                "role_tag": str(entry.get("role_tag") or "").strip(),
                "description": str(entry.get("description") or "").strip(),
            })
            if len(cleaned) >= MINOR_PER_CHAPTER_LIMIT * 2:
                break
        return cleaned

    # 出场名单上限与单名长度上限：超长条目多半是模型把句子塞进了名单
    _NAME_LIST_LIMIT = 30
    _NAME_MAX_LEN = 12

    @classmethod
    def _sanitize_name_list(cls, value: Any) -> List[str]:
        """characters_involved 清洗：非列表视为无申报；去空白、去重、保序。"""
        if not isinstance(value, list):
            return []
        names: List[str] = []
        for entry in value:
            if entry is None or isinstance(entry, (dict, list)):
                continue
            name = str(entry).strip()
            if not name or len(name) > cls._NAME_MAX_LEN or name in names:
                continue
            names.append(name)
            if len(names) >= cls._NAME_LIST_LIMIT:
                break
        return names

    @classmethod
    def _sanitize_chapter_content(cls, content: str) -> str:
        """Remove internal planning labels that sometimes leak into prose."""
        if not content:
            return ""
        kept_lines = []
        for line in str(content).splitlines():
            if cls._is_internal_structure_heading(line):
                continue
            kept_lines.append(line.rstrip())
        cleaned = "\n".join(kept_lines).strip()
        cleaned = cls._strip_garbage_head_lines(cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cls._normalize_ascii_quotes(cleaned)

    # F9 垃圾行剥离：正文前 3 行（跳过首行标题）中的章号式/纯序号/
    # markdown 标题残留（test11 ch32「第三章十二」、ch37「【第37章 …】」）
    _GARBAGE_HEAD_PATTERNS = [
        # 「第X章」开头、短且无句读的残留行（含"第三章十二"与
        # "第12章 江蓠"章号+空格+标题式；has_punct 前置检查保护真正文）
        re.compile(r"^第[零一二三四五六七八九十百\d]+章.{0,12}$"),
        # 括号包裹的章标题残留：【第X章 …】/ [第X章 …]
        re.compile(r"^[【\[]第[零一二三四五六七八九十百\d]+章[^】\]]*[】\]]$"),
        # 纯序号孤行
        re.compile(r"^[0-9零一二三四五六七八九十百]+$"),
        # markdown 标题残留
        re.compile(r"^#{1,6}\s+\S{0,20}$"),
        # markdown 前缀的章号标题行（test13 ch6「## 第六章 母亲的手印」——
        # 标题含空格躲过上一条，「##」前缀躲过章号条）
        re.compile(r"^#{1,6}\s*第[零一二三四五六七八九十百\d]+章.{0,15}$"),
    ]

    @classmethod
    def _strip_garbage_head_lines(cls, content: str) -> str:
        lines = str(content or "").split("\n")
        # 定位前 4 个非空行（首个视为标题行保留，检查其后 3 行）
        checked = 0
        seen_nonempty = 0
        drop_indices = []
        for idx, line in enumerate(lines):
            text = line.strip()
            if not text:
                continue
            seen_nonempty += 1
            if seen_nonempty == 1:
                # 首行视为标题保留；但「第X章」式章号行不是合法标题风格
                # （标题剥离章号后由 order 承载；仓储层会补规范标题行），
                # 模型把章号行放在第一行时同样剥离（重放 ch12 实证）
                has_punct = bool(re.search(r"[。！？；，、：“”]", text))
                # 剥掉 markdown 前缀再判章号（test13 ch6「## 第六章 …」）
                bare = re.sub(r"^#{1,6}\s*", "", text)
                if not has_punct and re.match(
                    r"^[【\[]?第[零一二三四五六七八九十百\d]+章", bare
                ):
                    drop_indices.append(idx)
                continue
            if checked >= 3:
                break
            checked += 1
            has_punct = bool(re.search(r"[。！？；，、：“”]", text))
            if not has_punct and any(p.match(text) for p in cls._GARBAGE_HEAD_PATTERNS):
                drop_indices.append(idx)
            elif re.match(r"^[【\[]第[零一二三四五六七八九十百\d]+章", text):
                # 括号章标题内可能带空格/标点，仍属残留
                drop_indices.append(idx)
        if not drop_indices:
            return content
        return "\n".join(
            line for idx, line in enumerate(lines) if idx not in drop_indices
        )

    @staticmethod
    def _normalize_ascii_quotes(text: str) -> str:
        """把半角双引号按开合交替归一为全角“”。

        部分模型写中文对话时逐章在半角/全角引号间漂移，触发
        humanization_mixed_quote_style 告警。奇数个引号时最后一个保持开引号。
        """
        if '"' not in text:
            return text
        out = []
        is_open = True
        for ch in text:
            if ch == '"':
                out.append("“" if is_open else "”")
                is_open = not is_open
            else:
                out.append(ch)
        return "".join(out)

    @staticmethod
    def _sanitize_ledger_fields(data: Any) -> Dict[str, Any]:
        """校验写手申报的账本字段；结构不合法的条目丢弃。"""
        if not isinstance(data, dict):
            return {"new_promises": [], "resolved_promises": [], "numeric_updates": []}

        promises = []
        for item in (data.get("new_promises") or [])[:8]:
            if isinstance(item, dict) and len(str(item.get("text") or "").strip()) >= 6:
                promises.append({
                    "text": str(item["text"]).strip()[:120],
                    "kind": str(item.get("kind") or "hook").strip(),
                })
        resolved = [
            str(r).strip()[:120] for r in (data.get("resolved_promises") or [])[:8]
            if str(r or "").strip()
        ]
        numerics = []
        for item in (data.get("numeric_updates") or [])[:6]:
            if isinstance(item, dict) and str(item.get("key") or "").strip()                     and str(item.get("value") or "").strip():
                numerics.append({
                    "key": str(item["key"]).strip()[:40],
                    "value": str(item["value"]).strip()[:20],
                    "direction": str(item.get("direction") or "free").strip(),
                })
        return {"new_promises": promises, "resolved_promises": resolved,
                "numeric_updates": numerics}

    @staticmethod
    def _sanitize_open_threads(raw: Any) -> Dict[str, Any]:
        """校验写手申报的结尾线头；结构不合法则返回 {} 退回规则抽取。"""
        if not isinstance(raw, dict):
            return {}

        def _texts(value, limit, min_len=4):
            if isinstance(value, str):
                value = [value]
            if not isinstance(value, list):
                return []
            out = []
            for item in value:
                text = re.sub(r"\s+", " ", str(item or "")).strip().strip("“”\"'")
                if len(text) >= min_len:
                    out.append(text[:80])
                if len(out) >= limit:
                    break
            return out

        threads = {
            # 角色名短于线头句，单独放宽下限
            "present_characters": _texts(raw.get("present_characters"), 8, min_len=1),
            "threats": _texts(raw.get("threats"), 8, min_len=6),
            "suspense": _texts(raw.get("suspense"), 3, min_len=6),
            "location_hint": re.sub(
                r"\s+", " ", str(raw.get("location") or raw.get("location_hint") or "")
            ).strip()[:40],
        }
        if not (threads["present_characters"] or threads["threats"] or threads["suspense"]):
            return {}
        return threads

    @staticmethod
    def fallback_summary(content: str, max_len: int = 200) -> str:
        """从正文本地提取兜底摘要（模型未按 JSON 输出、summary 缺失时用）。"""
        lines = [line.strip() for line in str(content or "").splitlines() if line.strip()]
        # 跳过开头的标题行（短、无句读）
        while lines and len(lines[0]) <= 30 and not re.search(r"[。！？]", lines[0]):
            lines.pop(0)
        text = "".join(lines)
        if not text:
            return ""
        cut = text[:max_len]
        boundary = cut.rfind("。")
        return cut[: boundary + 1] if boundary >= 60 else cut

    @staticmethod
    def _is_internal_structure_heading(line: str) -> bool:
        clean = str(line or "").strip()
        if not clean:
            return False
        clean = re.sub(r"^#{1,6}\s*", "", clean).strip()
        clean = clean.strip("*_ ")
        clean = clean.strip("【】[]（）() ")
        number = r"[一二三四五六七八九十百千万\d]+"
        heading_patterns = [
            rf"^(?:场景|scene)\s*{number}(?:\s*[:：、.．\-—].*)?$",
            rf"^(?:节拍|beat)\s*{number}(?:\s*[:：、.．\-—].*)?$",
            rf"^(?:镜头|幕)\s*{number}(?:\s*[:：、.．\-—].*)?$",
            rf"^第\s*{number}\s*(?:场|个场景|幕|节拍)(?:\s*[:：、.．\-—].*)?$",
        ]
        return any(re.match(pattern, clean, re.IGNORECASE) for pattern in heading_patterns)

    @staticmethod
    def _extract_loose_json_field(response: str, field: str, next_fields: tuple[str, ...]) -> str:
        key_match = re.search(rf'"{re.escape(field)}"\s*:\s*"', response)
        if not key_match:
            return ""

        start = key_match.end()
        end_candidates: List[int] = []
        for next_field in next_fields:
            next_match = re.search(rf'"\s*,\s*"{re.escape(next_field)}"\s*:', response[start:], re.S)
            if next_match:
                end_candidates.append(start + next_match.start())

        if not end_candidates:
            close_match = re.search(r'"\s*[,}]?\s*$', response[start:], re.S)
            if close_match:
                end_candidates.append(start + close_match.start())

        if not end_candidates:
            return ""

        raw = response[start:min(end_candidates)]
        return (
            raw.replace(r"\\", "\\")
            .replace(r'\"', '"')
            .replace(r"\n", "\n")
            .replace(r"\t", "\t")
            .strip()
        )

    def _estimate_tension_change(self, text: str) -> int:
        tension_keywords = {
            "战斗": 10, "冲突": 8, "危机": 10, "危险": 8,
            "发现": 5, "惊讶": 3, "震惊": 5,
            "平静": -5, "休息": -8, "日常": -5,
            "死亡": 15, "背叛": 12, "秘密": 8,
        }
        change = 0
        for keyword, delta in tension_keywords.items():
            if keyword in text:
                change += delta
        return max(-20, min(20, change))

    def rewrite(
        self,
        original_text: str,
        instruction: str,
        genre: str = "其他",
    ) -> str:
        """改写文本"""
        genre_rule = self.GENRE_RULES.get(genre, self.GENRE_RULES["其他"])

        system_prompt = f"""你是中文小说编辑，按用户意图改写「已有正文节选」，保持人称、时态和体裁一致。

类型约束：{genre_rule}

{self.CONTINUITY_RULES}

只输出改写后的正文，不要解释。"""

        user_prompt = f"""原文：
{original_text}

改写要求：{instruction}"""

        response = complete(
            system=system_prompt,
            user=user_prompt,
            provider=self.model_config.get("provider", "openai_compatible"),
            api_key=self.model_config.get("api_key", ""),
            base_url=self.model_config.get("base_url", ""),
            model=self.model_config.get("model", "gpt-4o-mini"),
            chat_path=self.model_config.get("chat_path", ""),
            anthropic_version=self.model_config.get("anthropic_version", "2023-06-01"),
            temperature=self.model_config.get("temperature", 0.75),
            max_tokens=self.model_config.get("max_tokens", 2000),
            proxy=self.model_config.get("proxy", ""),
            timeout=self._llm_timeout(),
        )

        return response.strip()

    # V5.0: Self-Critic — rule-based, no LLM call
    def _self_critic(self, draft: str, constraints: str = "") -> int:
        """Rule-based quality check. Returns 0-100 score."""
        score = 100
        if len(draft) < 500: score -= 20
        if len(draft) < 100: score -= 30
        # Genre violation: forbidden wuxia terms in sci-fi
        forbidden = ["内力","真气","丹田","经脉","武功","法术","魔法","修仙"]
        found = [w for w in forbidden if w in draft]
        if found: score -= len(found) * 5
        # Repetition check
        paragraphs = [p for p in draft.split("\n") if len(p) > 20]
        if len(paragraphs) >= 4:
            unique = len(set(paragraphs[-4:]))
            if unique < 3: score -= 15
        return max(0, min(100, score))
