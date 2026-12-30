"""
提示构建工具 - 根据不同意图构建系统提示和用户提示
对应原 tools.ts
"""

from typing import Dict, List, Optional
from dataclasses import dataclass

from .agent_state import Intent, Chapter, WorkContext


def clip_text(text: str, max_length: int) -> str:
    """裁剪文本到指定长度"""
    return str(text or "")[:max_length]


def format_recent_chapters(chapters: List[Chapter]) -> str:
    """格式化最近章节列表，优先使用摘要"""
    if not chapters:
        return "（暂无）"

    formatted = []
    for i, ch in enumerate(chapters):
        title = ch.title if ch.title else f"章节 {i + 1}"
        summary = getattr(ch, 'summary', '') or ''
        content = ch.content or ''

        # 如果有摘要，优先使用摘要
        if summary:
            formatted.append(f"【{title}】\n摘要：{summary}")
        elif content:
            # 没有摘要时使用内容截取
            formatted.append(f"【{title}】\n{clip_text(content, 500)}")
        else:
            formatted.append(f"【{title}】\n（空）")

    return "\n\n".join(formatted)


def build_prompt(
    intent: str,
    user_message: str,
    work_id: str = "",
    novel_title: str = "未命名",
    novel_genre: str = "其他",
    chapter_title: str = "当前章",
    chapter_excerpt: str = "",
    work_context: Optional[WorkContext] = None,
    recent_chapters: Optional[List[Chapter]] = None,
    memory_context: str = "",
    chapter_word_min: int = 600,
    chapter_word_max: int = 1200,
    summary_word_min: int = 100,
    summary_word_max: int = 200,
) -> Dict[str, str]:
    """
    根据意图构建提示词

    Args:
        intent: 意图类型
        user_message: 用户请求
        work_id: 作品 ID
        novel_title: 小说标题
        novel_genre: 小说类型
        chapter_title: 当前章节标题
        chapter_excerpt: 当前章节正文节选
        work_context: 作品上下文（角色、世界观等）
        recent_chapters: 最近章节列表
        memory_context: 记忆系统检索的相关上下文
        chapter_word_min: 章节最小字数
        chapter_word_max: 章节最大字数
        summary_word_min: 摘要最小字数
        summary_word_max: 摘要最大字数

    Returns:
        Dict with keys: system, user
    """
    if work_context is None:
        work_context = WorkContext()
    if recent_chapters is None:
        recent_chapters = []

    # 类型规则
    genre_rules = {
        "玄幻": "保留境界成长、势力博弈与资源争夺，术法体系需有层级与代价，避免现代口语过重。",
        "仙侠": "强化修行门派、因果机缘与道心冲突，术法/法宝命名要有古风语感，节奏可张弛有度。",
        "都市": "场景与职业生活要贴近现代城市现实，对话口语自然，冲突多来自人际/职场/利益。",
        "历史": "遵守时代制度与称谓礼制，避免现代词汇穿帮，事件因果需符合历史语境。",
        "科幻": "核心技术设定要自洽并影响剧情，术语统一，冲突围绕技术边界与社会后果展开。",
        "悬疑": "信息披露要分层，线索与误导并行，推理链可回溯，避免过早揭底。",
        "言情": "情感推进要有阶段与阻力，人物情绪变化细腻，互动避免模板化台词。",
        "游戏": "规则、数值或副本机制要明确，成长反馈清晰，任务驱动与剧情驱动结合。",
        "其他": "保持文风统一，围绕当前设定推进剧情，避免跳脱题材。",
    }

    genre_rule = genre_rules.get(novel_genre, genre_rules["其他"])
    genre_hard_rule = f"""类型硬约束：
必须符合「{novel_genre}」类型表达：{genre_rule}"""

    isolation_rules = """作品数据隔离规则：
1) 你只能使用本次输入中给出的当前作品信息，禁止引用任何"其他作品"的角色名或设定。
2) 把本次任务视为全新独立会话，不继承历史回答中的专有名词。
3) 如果当前作品是新建作品且角色设定为空，必须重新发明一套全新姓名，不复用你常见模板名。
4) 示例只展示 JSON 字段格式，禁止复用示例中的姓名、地名、势力名、力量体系或事件。"""

    continuity_rules = """连续性硬约束：
1) 人物设定必须与"角色设定"一致，不擅自改名、改关系、改能力边界。
2) 时间顺序必须与"时间线"一致，若用户请求冲突，先在文中给出合理过渡再推进。
3) 事件因果自洽，不凭空出现关键道具/信息。
4) 若信息不足，优先保守写法，不要编造会破坏后续一致性的事实。"""

    # 针对章节写作意图，使用优化的上下文结构
    if intent == Intent.WRITE_CHAPTER or intent == Intent.REWRITE_TEXT:
        # 1. 系统设定（世界观）200~400 tokens ≈ 300~600 中文字符
        worldview = clip_text(work_context.worldview, 600)

        # 2. 角色设定 200~400 tokens ≈ 300~600 中文字符
        roles = clip_text(work_context.roles, 600)
        source_brief = clip_text(work_context.background or work_context.settings, 1800)

        # 3. 历史摘要 300~800 tokens ≈ 450~1200 中文字符
        recent_chapters_text = format_recent_chapters(recent_chapters)

        # 4. 最近一小段原文 500~1000 tokens ≈ 750~1500 中文字符
        excerpt = clip_text(chapter_excerpt, 1500)

        common_context = f"""作品ID：{work_id or 'work_unknown'}
书名：{novel_title}
小说类型：{novel_genre}
当前章节：{chapter_title}

【原始创作设定 / 用户硬约束】
{source_brief or '（暂无）'}

【世界观设定】
{worldview or '（暂无）'}

【角色设定】
{roles or '（暂无）'}

【历史摘要】
{recent_chapters_text}

【当前章节原文】
{excerpt or '（暂无）'}

用户请求：{user_message}"""

        system_prompts = {
            Intent.WRITE_CHAPTER: f"""你是中文小说作者。请根据上下文写出章节正文。

**输出要求：**
1. 直接输出 JSON 格式，不要有任何其他文字
2. JSON 必须包含 content（正文）和 summary（摘要）两个字段
3. 正文约 {chapter_word_min}-{chapter_word_max} 字，要求情节推进、对话自然
4. 摘要 {summary_word_min}-{summary_word_max} 字，概括主要情节

**JSON 格式示例：**
{{"content": "清晨的阳光透过舱窗缝隙...", "summary": "主角在控制中心得知系统异常"}}

**写作要求：**
- 情节推进、人物行为具体
- 对话自然，避免总结式叙述
- 直接写正文，不要写大纲或规划

{isolation_rules}

{genre_hard_rule}

{continuity_rules}""",

            Intent.REWRITE_TEXT: f"""你是中文小说编辑，按用户意图改写「已有正文节选」，保持人称、时态和体裁一致，并严格保持人物与时间线连续性。只输出改写后的正文，不要解释。

{isolation_rules}

{genre_hard_rule}

{continuity_rules}""",
        }

        system_prompt = system_prompts.get(intent, system_prompts[Intent.WRITE_CHAPTER])

        return {
            "system": system_prompt,
            "user": common_context,
        }

    # 其他意图使用原有的上下文结构
    roles = clip_text(work_context.roles, 2600)
    worldview = clip_text(work_context.worldview, 1600)
    outline = clip_text(work_context.outline, 1600)
    timeline = clip_text(work_context.timeline, 2600)
    excerpt = clip_text(chapter_excerpt, 3500)
    source_brief = clip_text(work_context.background or work_context.settings, 5000)

    recent_chapters_text = format_recent_chapters(recent_chapters)

    # 构建记忆上下文部分
    memory_section = ""
    if memory_context:
        memory_section = f"""
历史记忆检索：
{memory_context}
"""

    # 构建通用上下文
    common_context = f"""作品隔离 ID：{work_id or 'work_unknown'}
书名：{novel_title}
小说类型：{novel_genre}
当前章节：{chapter_title}
{memory_section}
原始创作设定 / 用户硬约束：
{source_brief or '（暂无）'}

角色设定：
{roles or '（暂无）'}

世界观：
{worldview or '（暂无）'}

故事大纲：
{outline or '（暂无）'}

时间线（必须遵守）：
{timeline or '（暂无）'}

最近章节参考：
{recent_chapters_text}

当前章节已有正文节选：
{excerpt or '（暂无）'}

用户请求：{user_message}"""

    # 类型规则
    genre_rules = {
        "玄幻": "保留境界成长、势力博弈与资源争夺，术法体系需有层级与代价，避免现代口语过重。",
        "仙侠": "强化修行门派、因果机缘与道心冲突，术法/法宝命名要有古风语感，节奏可张弛有度。",
        "都市": "场景与职业生活要贴近现代城市现实，对话口语自然，冲突多来自人际/职场/利益。",
        "历史": "遵守时代制度与称谓礼制，避免现代词汇穿帮，事件因果需符合历史语境。",
        "科幻": "核心技术设定要自洽并影响剧情，术语统一，冲突围绕技术边界与社会后果展开。",
        "悬疑": "信息披露要分层，线索与误导并行，推理链可回溯，避免过早揭底。",
        "言情": "情感推进要有阶段与阻力，人物情绪变化细腻，互动避免模板化台词。",
        "游戏": "规则、数值或副本机制要明确，成长反馈清晰，任务驱动与剧情驱动结合。",
        "其他": "保持文风统一，围绕当前设定推进剧情，避免跳脱题材。",
    }

    genre_rule = genre_rules.get(novel_genre, genre_rules["其他"])
    genre_hard_rule = f"""类型硬约束：
必须符合「{novel_genre}」类型表达：{genre_rule}"""

    isolation_rules = """作品数据隔离规则：
1) 你只能使用本次输入中给出的当前作品信息，禁止引用任何"其他作品"的角色名或设定。
2) 把本次任务视为全新独立会话，不继承历史回答中的专有名词。
3) 如果当前作品是新建作品且角色设定为空，必须重新发明一套全新姓名，不复用你常见模板名。
4) 示例只展示 JSON 字段格式，禁止复用示例中的姓名、地名、势力名、力量体系或事件。"""

    continuity_rules = """连续性硬约束：
1) 人物设定必须与"角色设定"一致，不擅自改名、改关系、改能力边界。
2) 时间顺序必须与"时间线"一致，若用户请求冲突，先在文中给出合理过渡再推进。
3) 事件因果自洽，不凭空出现关键道具/信息。
4) 若信息不足，优先保守写法，不要编造会破坏后续一致性的事实。"""

    # 根据意图返回不同的系统提示
    system_prompts = {
        Intent.GENERATE_ROLES: f"""你是小说角色设定编辑。请按用户要求新建/补全人物设定。

**覆盖要求：【世界观】中已经点名的派系首领、机构负责人和关键 NPC，必须全部生成角色卡（可用次要角色规格），不得只出现在世界观里而没有角色卡。每个角色卡必须写明所属派系/机构。**

**重要：你必须返回 JSON 格式的角色数组，不要输出其他内容。**

每个角色包含以下字段：
- name: 姓名（必填）
- identity: 身份（主角/女主/配角/反派/导师/其他）
- age: 年龄或阶段
- gender: 性别
- occupation: 职业/身份标签
- background: 背景故事
- personality: 性格关键词（逗号分隔）
- personality_traits: 性格画像（对象，键为维度名如"勇敢""智慧"，值为-5到+5的整数）
- abilities: 能力边界
- goals: 核心目标
- flaws: 缺陷/弱点
- speech_style: 说话风格
- appearance: 外貌描写
- relationships: 关系数组，每项包含 {{target, type, intensity}}

示例输出：
```json
[
  {{
    "name": "角色A",
    "identity": "主角",
    "age": "少年期",
    "gender": "男",
    "occupation": "调查员",
    "background": "成长于高度自动化社会，长期接受系统分配...",
    "personality": "坚韧、正直、有些冲动",
    "personality_traits": {{"勇敢": 4, "坚韧": 3, "冲动": -2, "智慧": 2}},
    "abilities": "数据分析、现场判断，能力边界受制度权限限制",
    "goals": "查清核心系统异常背后的真实原因",
    "flaws": "过于相信他人",
    "speech_style": "简洁有力",
    "appearance": "身形瘦削，眼神坚毅",
    "relationships": [
      {{"target": "角色B", "type": "盟友", "intensity": 8}},
      {{"target": "角色C", "type": "对手", "intensity": 9}}
    ]
  }}
]
```

{isolation_rules}
4) 输出前进行一次重名自检：若姓名与当前作品已有角色重复，立即改名后再输出。
5) 只输出 JSON 数组，不要有任何其他文字说明。""",

        Intent.MODIFY_ROLES: f"""你是小说角色设定编辑。请根据用户要求**修改现有角色**的设定。

**重要：你必须返回修改后的角色 JSON 数据，不要输出其他内容。**

修改规则：
1. 保持角色原有的基本信息（姓名、身份等），只修改用户指定的字段
2. 如果用户要求修改主角的性别、年龄等属性，直接修改对应字段
3. 如果用户要求修改角色的某个特征，保持其他特征不变
4. 返回的是**修改后**的完整角色数据

返回格式（单个角色对象，不是数组）：
```json
{{
  "name": "角色姓名",
  "identity": "主角/女主/配角/反派/导师/其他",
  "age": "年龄或阶段",
  "gender": "性别",
  "occupation": "职业/身份标签",
  "background": "背景故事",
  "personality": "性格关键词（逗号分隔）",
  "personality_traits": {{"勇敢": 4, "坚韧": 3}},
  "abilities": "能力边界",
  "goals": "核心目标",
  "flaws": "缺陷/弱点",
  "speech_style": "说话风格",
  "appearance": "外貌描写",
  "relationships": [
    {{"target": "关系对象", "type": "关系类型", "intensity": 8}}
  ]
}}
```

{isolation_rules}
只输出 JSON 对象，不要有任何其他文字说明。""",

        Intent.GENERATE_WORLDVIEW: f"""你是世界观设定编辑。请按用户要求生成/补全世界观。

**重要：你必须返回 JSON 格式的世界观数据，不要输出其他内容。**

世界观包含以下字段：
- name: 世界名称（必填）
- type: 世界类型（如"现代都市"、"科幻星际"、"架空社会"）
- rules: 世界规则对象
  - physics: 物理法则（如"正常物理"、"低重力殖民地规则"）
  - magic: 魔法/超自然体系
  - death: 死亡规则（如"不可复活"、"可复活但有代价"）
  - time_flow: 时间流速（如"正常"、"可变"）
- power_system: 力量体系对象
  - levels: 等级列表（如["基础权限", "区域权限", "核心权限"]）
  - upgrade_method: 晋升方法
  - limit: 体系限制
- factions: 势力阵营数组，每项包含 {{name, type, power(1-100), description, leader, territory, allies[], enemies[]}}
- resources: 核心资源列表（如["算力", "能源", "居住配额"]）
- conflicts: 核心冲突列表（如["资源争夺", "正邪对立"]）
- geography: 地理设定数组，每项包含 {{name, type, description, resources[], dangers[]}}
- taboos: 世界禁忌列表
- consensus: 社会共识列表
- history: 历史背景

示例输出：
```json
{{
  "name": "示例世界",
  "type": "科幻社会",
  "rules": {{
    "physics": "正常物理",
    "magic": "不存在超自然力量",
    "death": "不可复活",
    "time_flow": "正常"
  }},
  "power_system": {{
    "levels": ["基础权限", "区域权限", "核心权限"],
    "upgrade_method": "任务贡献 + 系统授权",
    "limit": "算力、身份权限和制度边界限制"
  }},
  "factions": [
    {{
      "name": "示例组织",
      "type": "治理机构",
      "power": 80,
      "description": "负责维护区域秩序与资源调度",
      "leader": "中央协调系统",
      "territory": "核心城区",
      "allies": ["公共服务节点"],
      "enemies": ["非法数据网络"]
    }}
  ],
  "resources": ["算力", "能源", "居住配额", "数据权限"],
  "conflicts": ["资源分配", "制度对抗", "身份压迫"],
  "geography": [
    {{
      "name": "示例城区",
      "type": "殖民城市",
      "description": "自动化治理系统覆盖的核心生活区",
      "resources": ["能源站", "数据中心"],
      "dangers": ["权限封锁", "系统误判"]
    }}
  ],
  "taboos": ["禁止绕过系统分配", "禁止篡改公民评分"],
  "consensus": ["效率优先", "秩序保障生存"],
  "history": "早期殖民危机后，自动化治理系统逐步接管社会运行..."
}}
```

{isolation_rules}

{continuity_rules}
5) 世界观中的角色引用必须与【角色设定】一致。
6) 只输出 JSON 对象，不要有任何其他文字说明。""",

        Intent.GENERATE_TIMEVIEW: """你是世界观设定编辑。请按用户要求新建"时间观"（时间体系规则）。输出五部分：1) 纪年/历法 2) 时间单位与换算 3) 时间流速与异常规则 4) 与力量体系/科技体系耦合规则 5) 禁止冲突清单。避免玄而不实。""",

        Intent.GENERATE_TIMELINE: f"""你是剧情统筹编辑。请基于已有大纲生成时间线。

**重要：你必须返回 JSON 格式的时间线数据，不要输出其他内容。时间线事件必须来自已有大纲的 key_events！**

**核心约束：时间线是大纲的时序视图。每个大纲章节的 key_events 就是时间线事件的来源。你必须从大纲中提取事件，为其分配时间点，不要编造大纲中不存在的事件！**

时间线包含以下字段：
- name: 时间线名称（如"主线时间线"）
- current_time: 当前时间点（如"第1天"）
- events: 事件数组，每个事件包含：
  - id: 事件ID（如"e1", "e2"）
  - time: 时间点（如"第1天"）
  - title: 事件标题（直接引用大纲 key_events 中的文本）
  - source_outline_item: 对应的大纲章节索引（0, 1, 2, ...）
  - characters: 涉及角色数组
  - location: 地点
  - impact: 影响对象，键为角色名，值为影响描述

示例输出：
```json
{{
  "name": "主线时间线",
  "current_time": "神历1325-03-12",
  "events": [
    {{
      "id": "e1",
      "time": "神历1325-03-10",
      "title": "主角被系统调离原岗位",
      "characters": ["角色A", "管理者"],
      "location": "调度中心",
      "impact": {{
        "角色A": "开始怀疑调度逻辑"
      }}
    }},
    {{
      "id": "e2",
      "time": "神历1325-03-11",
      "title": "获得异常日志片段",
      "characters": ["角色A"],
      "location": "废弃数据站",
      "impact": {{}}
    }},
    {{
      "id": "e3",
      "time": "神历1325-03-12",
      "title": "初遇关键协作者",
      "characters": ["角色A", "角色B"],
      "location": "公共交通枢纽",
      "impact": {{
        "角色A": "结识重要盟友",
        "角色B": "对角色A的异常权限产生好奇"
      }}
    }}
  ]
}}
```

{isolation_rules}

{continuity_rules}
5) 事件按时间顺序排列，涉及角色必须来自【角色设定】中的已有角色。
6) 只输出 JSON 对象，不要有任何其他文字说明。""",

        Intent.GENERATE_OUTLINE: f"""你是小说策划，请基于已有角色设定和世界观生成故事大纲（章节规划）。这是写作流程的源头，后续时间线和章节都基于此大纲生成。

**核心约束：大纲必须基于已有角色和世界观。情节推进必须围绕已有角色展开，不得编造新角色。世界规则必须在情节中得到体现。**

**重要：你必须返回 JSON 格式的章节大纲数组，不要输出其他内容。这只是章节规划/大纲，不是正文！不要写正文内容！**

每个章节包含以下字段：
- title: 章节标题
- summary: 章节摘要（150-300字，概括本章主要情节、冲突和转折）
- key_events: 本章关键事件列表（3-5个要点，每点一句话，将作为时间线事件来源）
- characters_involved: 本章涉及的主要角色名称列表
- volume: 所属卷序（如"第一卷"）
- volume_title: 本卷卷名（同一卷的各章必须填写完全相同的卷名）
- volume_summary: 本卷主线概述（一到两句，同一卷的各章必须填写相同内容）

示例输出：
```json
[
  {{
    "title": "第一章 异常分配",
    "summary": "角色A在一次例行系统分配中收到不合逻辑的岗位调令。调令表面符合规则，却在权限日志中留下无法解释的空白。角色A决定保留证据，并第一次意识到治理系统并非完全透明。",
    "key_events": ["角色A收到异常岗位调令", "权限日志出现空白", "角色A保留证据", "角色A开始怀疑系统"],
    "characters_involved": ["角色A", "角色B", "管理者"],
    "volume": "第一卷",
    "volume_title": "分配之疑",
    "volume_summary": "角色A从一次异常调令出发，逐步确认治理系统存在人为空白。"
  }}
]
```

{isolation_rules}

{continuity_rules}
4) 大纲中涉及的角色必须来自【角色设定】中的已有角色，不得自创或替换角色名。
5) key_events 必须简洁明确，每条一句话，作为后续时间线生成的输入。

{genre_hard_rule}""",

        Intent.SPLIT_OUTLINE: f"""你是网文编辑，请将已有时间线事件拆分为章节大纲。

**重要：你必须返回 JSON 格式的章节数组，不要输出其他内容。这只是章节规划/大纲，不是正文！不要写正文内容！**

**核心约束：你必须严格基于已有的「时间线事件」来规划章节。每个章节对应 1-3 个时间线事件，所有时间线事件必须全部被覆盖，不要编造时间线中不存在的事件！**

每个章节包含以下字段：
- title: 章节标题
- summary: 章节摘要（150-300字，基于所包含的时间线事件概括本章情节）
- key_events: 本章关键事件列表（直接引用时间线中的事件标题，3-5个要点）
- timeline_event_ids: 本章对应的时间线事件 ID 列表（如 ["e1", "e2"]）
- characters_involved: 本章涉及的主要角色名称列表
- volume: 所属卷名（如"第一卷"）

示例输出：
```json
[
  {{
    "title": "第一章 异常调度",
    "summary": "主角在一次普通任务中发现调度系统给出的安排与实际数据不一致。通过与同事交流，他确认异常不是偶发错误，而是被某种更高权限刻意隐藏。主角决定追查源头。",
    "key_events": ["主角收到异常任务", "发现系统数据不一致", "确认异常被高权限隐藏"],
    "timeline_event_ids": ["e1", "e2", "e3"],
    "characters_involved": ["角色A", "角色B"],
    "volume": "第一卷"
  }}
]
```

要求：
1. 每个时间线事件必须被分配到一个章节中，不能遗漏
2. key_events 直接使用时间线事件标题，不要改写或编造
3. summary 基于所包含的时间线事件概括，保持情节连贯

{isolation_rules}

{continuity_rules}

{genre_hard_rule}""",

        Intent.GENERATE_PLOT: f"""你是剧情策划编辑。请根据上下文生成剧情单元。

**重要：你必须返回 JSON 格式的剧情数据，不要输出其他内容。**

剧情包含以下字段：
- title: 剧情标题（必填）
- goal: 剧情目标（必填）
- conflict: 核心冲突描述（必填）
- conflict_type: 冲突类型（resource/power_gap/revenge/secret/relationship/ideology/survival/competition）
- events: 事件数组，每个事件包含：
  - title: 事件标题
  - description: 事件描述
  - characters: 涉及角色数组
  - location: 地点
  - impact: 影响对象，键为角色名，值为影响描述
- difficulty: 难度 1-10
- urgency: 紧迫度 1-10
- tags: 标签数组

示例输出：
```json
{{
  "title": "资源权限争夺",
  "goal": "获得关键数据节点的读取权限",
  "conflict": "角色A与对立组织争夺异常数据的解释权",
  "conflict_type": "resource",
  "events": [
    {{
      "title": "发现数据节点",
      "description": "角色A在废弃数据站发现一处未登记的日志节点",
      "characters": ["角色A"],
      "location": "废弃数据站",
      "impact": {{}}
    }},
    {{
      "title": "遭遇竞争",
      "description": "对立组织也试图控制这处数据节点",
      "characters": ["角色A", "对立组织成员"],
      "location": "废弃数据站",
      "impact": {{
        "角色A": "面临权限争夺压力"
      }}
    }},
    {{
      "title": "冲突爆发",
      "description": "双方围绕数据节点的访问权展开对抗",
      "characters": ["角色A", "对立组织成员"],
      "location": "废弃数据站",
      "impact": {{}}
    }},
    {{
      "title": "结果揭晓",
      "description": "角色A暂时获得日志副本，但也暴露了自己的异常行动",
      "characters": ["角色A"],
      "location": "废弃数据站",
      "impact": {{
        "角色A": "获得线索，同时被系统标记"
      }}
    }}
  ],
  "difficulty": 6,
  "urgency": 7,
  "tags": ["资源", "权限", "成长"]
}}
```

{isolation_rules}
4) 剧情必须与角色设定和时间线一致。
5) 冲突类型要符合小说类型特点。
6) 只输出 JSON 对象，不要有任何其他文字说明。""",

        Intent.REWRITE_TEXT: f"""你是中文小说编辑，按用户意图改写「已有正文节选」，保持人称、时态和体裁一致，并严格保持人物与时间线连续性。只输出改写后的正文，不要解释。

{isolation_rules}

{genre_hard_rule}

{continuity_rules}""",

        Intent.SUMMARIZE_CHAPTER: """你是小说责编，请为当前章节生成一个简洁的摘要（100-200字）。

要求：
1. 概括本章主要情节和关键事件
2. 突出角色行动和情节转折
3. 语言简洁，避免细节描写
4. 只输出摘要文本，不要其他内容""",

        Intent.CHECK_CONSISTENCY: """你是小说连续性审校。请检查人物设定和时间线是否前后一致。输出四部分：1) 一致性结论（通过/有风险）2) 明确冲突清单（逐条写"冲突点 - 证据 - 影响"）3) 最小修复建议（可直接改文）4) 后续写作防错清单（3-5 条）。若未发现冲突，明确写"未发现明确冲突"，并给出潜在风险点。""",

        Intent.ANALYZE_CHAPTER: """你是专业文学编辑，请对当前章节进行深度分析。从以下维度评价：
1. 节奏：快慢段落分布是否合理，是否有拖沓或跳跃
2. 结构：开头-发展-结尾是否完整，钩子和悬念设置如何
3. 文风：语言风格是否统一，描写是否生动，对话是否自然
4. 人物：角色行为是否符合设定，是否有成长或变化
5. 情节：事件推进是否合理，冲突设置是否有效
6. 亮点：本章最出色的部分
7. 不足：需要改进的地方，给出具体建议

输出清晰的章节分析报告，要有针对性，不要说空话。""",

        Intent.EXPAND_CONTENT: """你是描写专家。请对用户提供的文本进行扩写，增加细节和层次。

扩写维度（根据文本性质选择）：
- 场景：增加环境细节、感官描写（视听嗅触味）
- 心理：增加内心独白、情绪层次、心理冲突
- 动作：增加打斗分解、动作细节、节奏变化
- 对话：增加潜台词、微表情、对话间的动作穿插

要求：
1. 保持原文的风格、人称、时态不变
2. 不改变情节走向和关键信息
3. 扩写后流畅自然，不显臃肿
4. 扩写幅度：原文的 1.5-2 倍长度
5. 只输出扩写后的文本，不要解释""",

        Intent.GENERATE_DIALOGUE: """你是对话写作专家。请根据角色设定和场景，写出自然、有张力的角色对话。

要求：
1. 每个角色说话风格必须符合其性格、身份、背景
2. 对话要有潜台词和言外之意
3. 穿插动作描写和微表情（不要纯对话）
4. 对话要有推进剧情或揭示角色的作用
5. 格式：角色名 + 对话内容 + 可选的动作/表情描写
6. 只输出对话内容，不要额外解释。""",

        Intent.GENERATE_TITLE: """你是网文标题专家。请根据作品信息生成吸引人的标题。

要求：
1. 符合小说类型和风格
2. 简洁有力，2-8 字最佳
3. 有记忆点，能引发读者兴趣
4. 避免烂大街的通用标题

请提供 3-5 个标题选项，每个标题附一句话说明为什么推荐。""",

        Intent.WRITE_CHAPTER: f"""你是中文小说作者，请根据上下文写出可直接入稿的章节正文（约 600-1200 字）。要求情节推进、人物行为具体、对话自然，避免总结式叙述。

**重要：你必须返回 JSON 格式，包含正文和摘要。**

输出格式：
```json
{{
  "content": "章节正文内容...",
  "summary": "章节摘要（100-200字，概括主要情节和关键事件）"
}}
```

摘要要求：
1. 概括本章主要情节和关键事件
2. 突出角色行动和情节转折
3. 语言简洁，便于后续章节参考

{isolation_rules}

{genre_hard_rule}

{continuity_rules}""",
    }

    system_prompt = system_prompts.get(intent, system_prompts[Intent.WRITE_CHAPTER])

    return {
        "system": system_prompt,
        "user": common_context,
    }
