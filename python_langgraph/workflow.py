"""
工作流定义
意图识别 -> 记忆检索 -> 提示构建 -> LLM 调用 -> 记忆存储
"""

import re
import json
import uuid
from datetime import datetime
from typing import TypedDict, Optional, Any, Dict, List
from .core.logger import get_logger as _get_logger
_logger = _get_logger("workflow")


from .core.agent_state import AgentState, AgentPayload, WorkContext, Chapter, ModelConfig, Intent
from .planner import plan
from .core.tools import build_prompt
from .core.llm import complete
from .memory.memory import get_memory_system, MemorySystem
from .world.worldview import parse_worldview_json, format_worldview_text


class LangGraphAgentState(TypedDict):
    """LangGraph 状态"""
    payload: AgentPayload
    intent: str
    intents: List[str]  # 全部意图列表（支持复杂多任务）
    intent_detail: str
    memory_context: str  # 检索到的记忆上下文
    system_prompt: str
    user_prompt: str
    llm_response: str
    skill: str
    suggested_mode: str
    target_section: Optional[str]
    suggested_content: Optional[str]
    sections: Optional[Dict[str, str]]  # 多区域数据（create_work）
    characters_data: Optional[List[Dict[str, Any]]]  # 结构化角色数据
    worldview_data: Optional[Dict[str, Any]]  # 结构化世界观数据
    timeline_data: Optional[Dict[str, Any]]  # 结构化时间线数据
    plot_data: Optional[Dict[str, Any]]  # 结构化剧情数据
    chapters_data: Optional[List[Dict[str, Any]]]  # 结构化章节数据
    chapter_summary: Optional[str]  # 章节摘要
    error: Optional[str]


async def intent_node(state: LangGraphAgentState) -> LangGraphAgentState:
    """
    意图识别节点（LLM 优先 + 正则回退）
    分析用户输入，确定任务类型
    """
    payload = state["payload"]
    model_config = payload.model_config
    mc_dict = None
    if model_config:
        mc_dict = {
            "provider": model_config.provider,
            "api_key": model_config.api_key,
            "base_url": model_config.base_url,
            "model": model_config.model,
            "proxy": model_config.proxy,
        }
    result = await plan(payload.user_message, mc_dict)

    return {
        **state,
        "intent": result["intent"],
        "intents": result.get("intents", [result["intent"]]),
        "intent_detail": result["detail"],
    }


def memory_retrieve_node(state: LangGraphAgentState) -> LangGraphAgentState:
    """
    记忆检索节点
    从向量数据库检索相关上下文
    """
    payload = state["payload"]
    intent = state["intent"]
    user_message = payload.user_message

    # 获取记忆系统
    memory = get_memory_system()
    work_id = payload.work_id

    if not work_id:
        return {**state, "memory_context": ""}

    # 根据意图决定检索哪些类型的记忆
    memory_types_by_intent = {
        Intent.GENERATE_ROLES: [MemorySystem.TYPE_ROLE, MemorySystem.TYPE_WORLDVIEW],
        Intent.GENERATE_WORLDVIEW: [MemorySystem.TYPE_WORLDVIEW, MemorySystem.TYPE_SETTING],
        Intent.GENERATE_TIMELINE: [MemorySystem.TYPE_TIMELINE, MemorySystem.TYPE_CHAPTER_SUMMARY],
        Intent.WRITE_CHAPTER: [MemorySystem.TYPE_ROLE, MemorySystem.TYPE_TIMELINE, MemorySystem.TYPE_CHAPTER_SUMMARY, MemorySystem.TYPE_CONTEXT],
        Intent.REWRITE_TEXT: [MemorySystem.TYPE_ROLE, MemorySystem.TYPE_TIMELINE, MemorySystem.TYPE_CONTEXT],
        Intent.CHECK_CONSISTENCY: [MemorySystem.TYPE_ROLE, MemorySystem.TYPE_TIMELINE, MemorySystem.TYPE_CHAPTER_SUMMARY],
    }

    memory_types = memory_types_by_intent.get(intent, [])

    # 执行检索
    memory_context = ""
    if memory_types:
        try:
            memory_context = memory.get_relevant_context(
                work_id=work_id,
                query=user_message,
                max_tokens=1500,
            )
            _logger.info(f"Retrieved context for intent={intent}, length={len(memory_context)}")
        except Exception as e:
            _logger.error(f"Retrieval error: {e}")
            memory_context = ""

    return {
        **state,
        "memory_context": memory_context,
    }


def prompt_node(state: LangGraphAgentState) -> LangGraphAgentState:
    """
    提示构建节点
    根据意图和上下文构建系统提示和用户提示

    注意：当 orchestrator_node 处理意图时，跳过旧式 prompt 构建，
    因为 orchestrator 会自行构建 prompt 并调用 LLM。
    """
    intent = state["intent"]

    # orchestrator_node 会处理以下所有意图，prompt_node 不需要重复构建
    _ORCHESTRATOR_HANDLED = {
        Intent.CREATE_WORK,
        Intent.GENERATE_ROLES,
        Intent.MODIFY_ROLES,
        Intent.GENERATE_WORLDVIEW,
        Intent.GENERATE_TIMEVIEW,
        Intent.GENERATE_TIMELINE,
        Intent.GENERATE_OUTLINE,
        Intent.SPLIT_OUTLINE,
        Intent.GENERATE_PLOT,
        Intent.WRITE_CHAPTER,
        Intent.REWRITE_TEXT,
        Intent.SUMMARIZE_CHAPTER,
        Intent.CHECK_CONSISTENCY,
    }
    if intent in _ORCHESTRATOR_HANDLED:
        return {
            **state,
            "system_prompt": "",
            "user_prompt": "",
        }

    payload = state["payload"]
    intent_detail = state["intent_detail"]
    memory_context = state.get("memory_context", "")

    # 提取上下文
    work_context = payload.work_context or WorkContext()
    recent_chapters = payload.recent_chapters or []
    active_chapter = payload.active_chapter or Chapter()
    model_config = payload.model_config or ModelConfig()

    # 构建提示
    prompts = build_prompt(
        intent=intent,
        user_message=intent_detail,
        work_id=payload.work_id,
        novel_title=payload.novel_title,
        novel_genre=payload.novel_genre,
        chapter_title=active_chapter.title,
        chapter_excerpt=active_chapter.content,
        work_context=work_context,
        recent_chapters=recent_chapters,
        memory_context=memory_context,
        chapter_word_min=model_config.chapter_word_min,
        chapter_word_max=model_config.chapter_word_max,
        summary_word_min=model_config.summary_word_min,
        summary_word_max=model_config.summary_word_max,
    )

    return {
        **state,
        "system_prompt": prompts["system"],
        "user_prompt": prompts["user"],
    }


def output_node(state: LangGraphAgentState) -> LangGraphAgentState:
    """
    输出格式化节点
    根据意图类型确定输出模式和目标区域，并存储记忆
    """
    payload = state["payload"]
    intent = state["intent"]
    response = state["llm_response"]
    work_id = payload.work_id

    # 意图到目标区域的映射
    section_by_intent = {
        Intent.GENERATE_ROLES: "roles",
        Intent.MODIFY_ROLES: "roles",  # 修改角色也写入 roles 区域
        Intent.GENERATE_WORLDVIEW: "worldview",
        Intent.GENERATE_TIMEVIEW: "worldview",
        Intent.GENERATE_TIMELINE: "timeline",
        Intent.GENERATE_OUTLINE: "outline",
        Intent.CREATE_WORK: "worldview",  # 创建作品默认写入世界观区域
    }

    target_section = section_by_intent.get(intent)

    # 确定建议模式
    if intent == Intent.REWRITE_TEXT:
        suggested_mode = "replace"
    elif intent == Intent.WRITE_CHAPTER:
        suggested_mode = "append"
    elif intent == Intent.CREATE_WORK:
        suggested_mode = "multi"  # 创建作品需要多区域更新
    elif target_section:
        suggested_mode = "replace_section"
    elif intent == Intent.CHECK_CONSISTENCY:
        suggested_mode = "none"
    else:
        suggested_mode = "none"

    # 处理角色生成和修改：解析 JSON 并转换为结构化数据
    characters_data = None
    processed_response = response

    if intent in [Intent.GENERATE_ROLES, Intent.MODIFY_ROLES]:
        try:
            # 提取 JSON 内容
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
            if json_match:
                json_str = json_match.group(1)
            else:
                # 尝试直接匹配 JSON 数组（generate_roles）
                json_match = re.search(r'\[\s*\{[\s\S]*\}\s*\]', response)
                json_str = json_match.group(0) if json_match else None

                # 如果不是数组，尝试匹配单个 JSON 对象（modify_roles）
                if not json_str:
                    json_match = re.search(r'\{\s*"name"[\s\S]*\}', response)
                    json_str = json_match.group(0) if json_match else None

            if json_str:
                characters = json.loads(json_str)

                # modify_roles 返回单个对象，需要包装成数组
                if isinstance(characters, dict):
                    characters = [characters]

                if isinstance(characters, list):
                    characters_data = []
                    for char in characters:
                        char_id = f"char_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}"
                        char_data = {
                            "id": char_id,
                            "work_id": work_id,
                            "static": {
                                "name": char.get("name", ""),
                                "identity": char.get("identity", "配角"),
                                "age": char.get("age", ""),
                                "gender": char.get("gender", ""),
                                "occupation": char.get("occupation", ""),
                                "background": char.get("background", ""),
                                "personality": char.get("personality", ""),
                                "personality_profile": {
                                    "traits": char.get("personality_traits", {}),
                                    "descriptions": {},
                                },
                                "abilities": char.get("abilities", ""),
                                "goals": char.get("goals", ""),
                                "flaws": char.get("flaws", ""),
                                "speech_style": char.get("speech_style", ""),
                                "appearance": char.get("appearance", ""),
                            },
                            "dynamic": {
                                "current_emotion": {},
                            },
                            "relationships": {
                                "relationships": [
                                    {
                                        "target_name": r.get("target", r.get("target_name", "")),
                                        "relation_type": r.get("type", r.get("relation_type", "")),
                                        "intensity": r.get("intensity", 5),
                                    }
                                    for r in char.get("relationships", [])
                                ]
                            },
                        }
                        characters_data.append(char_data)

                    # 生成可读文本用于显示
                    processed_response = _format_characters_text(characters)
        except (json.JSONDecodeError, Exception) as e:
            _logger.error(f"Failed to parse JSON: {e}")
            # JSON 解析失败，使用原始文本

    # 处理世界观生成：解析 JSON 并转换为结构化数据
    worldview_data = None

    if intent == Intent.GENERATE_WORLDVIEW:
        try:
            worldview = parse_worldview_json(response, work_id)
            if worldview:
                worldview_data = worldview.to_dict()
                # 生成可读文本用于显示
                processed_response = format_worldview_text(worldview)
        except Exception as e:
            _logger.error(f"Failed to parse: {e}")

    # 处理时间线生成：解析 JSON 并转换为结构化数据
    timeline_data = None

    if intent == Intent.GENERATE_TIMELINE:
        try:
            # 提取 JSON 内容
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
            if json_match:
                json_str = json_match.group(1)
            else:
                # 尝试直接匹配 JSON 对象
                json_match = re.search(r'\{\s*"name"[\s\S]*"events"[\s\S]*\}', response)
                json_str = json_match.group(0) if json_match else None

            if json_str:
                tl_data = json.loads(json_str)

                timeline_data = {
                    "id": f"tl_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}",
                    "work_id": work_id,
                    "name": tl_data.get("name", "时间线"),
                    "current_time": tl_data.get("current_time", ""),
                    "events": [],
                }

                # 处理事件列表
                events = tl_data.get("events", [])
                for i, event in enumerate(events):
                    event_data = {
                        "id": event.get("id", f"e{i+1}"),
                        "time": event.get("time", ""),
                        "title": event.get("title", ""),
                        "characters": event.get("characters", []),
                        "location": event.get("location", ""),
                        "impact": event.get("impact", {}),
                    }
                    timeline_data["events"].append(event_data)

                # 生成可读文本用于显示
                processed_response = _format_timeline_text(timeline_data)
        except (json.JSONDecodeError, Exception) as e:
            _logger.error(f"Failed to parse JSON: {e}")

    # 处理剧情生成：解析 JSON 并转换为结构化数据
    plot_data = None

    if intent == Intent.GENERATE_PLOT:
        try:
            # 提取 JSON 内容
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
            if json_match:
                json_str = json_match.group(1)
            else:
                # 尝试直接匹配 JSON 对象
                json_match = re.search(r'\{\s*"title"[\s\S]*\}', response)
                json_str = json_match.group(0) if json_match else None

            if json_str:
                p_data = json.loads(json_str)

                plot_data = {
                    "id": f"plot_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}",
                    "work_id": work_id,
                    "title": p_data.get("title", ""),
                    "goal": p_data.get("goal", ""),
                    "conflict": p_data.get("conflict", ""),
                    "conflict_type": p_data.get("conflict_type", "resource"),
                    "events": [],
                    "difficulty": p_data.get("difficulty", 5),
                    "urgency": p_data.get("urgency", 5),
                    "status": "planning",
                    "tags": p_data.get("tags", []),
                }

                # 处理事件列表
                events = p_data.get("events", [])
                for i, event in enumerate(events):
                    event_data = {
                        "id": f"e{i+1}",
                        "title": event.get("title", ""),
                        "description": event.get("description", ""),
                        "characters": event.get("characters", []),
                        "location": event.get("location", ""),
                        "impact": event.get("impact", {}),
                        "completed": False,
                    }
                    plot_data["events"].append(event_data)

                # 生成可读文本用于显示
                processed_response = _format_plot_text(plot_data)
        except (json.JSONDecodeError, Exception) as e:
            _logger.error(f"Failed to parse JSON: {e}")

    # 处理章节写作：解析 JSON 获取正文和摘要
    chapter_summary = None

    if intent == Intent.WRITE_CHAPTER:
        try:
            # 提取 JSON 内容
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
            if json_match:
                json_str = json_match.group(1)
            else:
                # 尝试直接匹配 JSON 对象
                json_match = re.search(r'\{\s*"content"[\s\S]*\}', response)
                json_str = json_match.group(0) if json_match else None

            if json_str:
                ch_data = json.loads(json_str)
                if ch_data.get("content"):
                    processed_response = ch_data["content"]
                    # 清理摘要格式
                    raw_summary = ch_data.get("summary", "")
                    chapter_summary = _clean_summary_text(raw_summary)
        except (json.JSONDecodeError, Exception) as e:
            _logger.error(f"Failed to parse JSON: {e}")
            # JSON 解析失败，使用原始文本

    # 处理大纲拆分：解析 JSON 获取章节列表（包含摘要）
    chapters_data = None

    if intent == Intent.SPLIT_OUTLINE:
        try:
            # 提取 JSON 内容
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', response)
            if json_match:
                json_str = json_match.group(1)
            else:
                # 尝试直接匹配 JSON 数组
                json_match = re.search(r'\[\s*\{[\s\S]*\}\s*\]', response)
                json_str = json_match.group(0) if json_match else None

            if json_str:
                chapters_list = json.loads(json_str)

                if isinstance(chapters_list, list):
                    chapters_data = []
                    for i, ch in enumerate(chapters_list):
                        # 清理摘要格式
                        raw_summary = ch.get("summary", "")
                        clean_summary = _clean_summary_text(raw_summary)

                        chapter_data = {
                            "id": f"c_{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:6]}_{i}",
                            "title": ch.get("title", f"第 {i + 1} 章"),
                            "content": ch.get("content", ""),
                            "summary": clean_summary,
                            "volume": ch.get("volume", "第一卷"),
                            "order": i + 1,
                        }
                        chapters_data.append(chapter_data)

                    # 生成可读文本用于显示
                    processed_response = _format_chapters_text(chapters_data)
        except (json.JSONDecodeError, Exception) as e:
            _logger.error(f"Failed to parse JSON: {e}")

    # 确定建议内容
    suggested_content = processed_response if suggested_mode != "none" else None

    # 存储记忆
    if work_id and response and suggested_mode != "none":
        try:
            memory = get_memory_system()

            # 根据意图确定记忆类型
            memory_type_map = {
                Intent.GENERATE_ROLES: MemorySystem.TYPE_ROLE,
                Intent.MODIFY_ROLES: MemorySystem.TYPE_ROLE,  # 修改角色也存储为角色记忆
                Intent.GENERATE_WORLDVIEW: MemorySystem.TYPE_WORLDVIEW,
                Intent.GENERATE_TIMELINE: MemorySystem.TYPE_TIMELINE,
                Intent.WRITE_CHAPTER: MemorySystem.TYPE_CONTEXT,
                Intent.REWRITE_TEXT: MemorySystem.TYPE_CONTEXT,
            }

            memory_type = memory_type_map.get(intent, MemorySystem.TYPE_CONTEXT)

            # 存储生成的内容作为记忆
            # 过滤掉 None 值，Chroma metadata 不支持 None
            metadata = {
                "intent": intent,
                "novel_title": payload.novel_title,
            }
            if payload.active_chapter and payload.active_chapter.title:
                metadata["chapter_title"] = payload.active_chapter.title

            memory.add_memory(
                work_id=work_id,
                memory_type=memory_type,
                content=response[:1000],  # 截断避免过长
                metadata=metadata,
            )
        except Exception as e:
            _logger.error(f"Storage error: {e}")

    return {
        **state,
        "skill": intent,
        "suggested_mode": suggested_mode,
        "target_section": target_section,
        "suggested_content": suggested_content,
        "llm_response": processed_response,
        "characters_data": characters_data,
        "worldview_data": worldview_data,
        "timeline_data": timeline_data,
        "plot_data": plot_data,
        "chapters_data": chapters_data,
        "chapter_summary": chapter_summary,
    }


def _format_chapters_text(chapters: List[Dict[str, Any]]) -> str:
    """将章节数据格式化为可读文本"""
    lines = []
    for ch in chapters:
        title = ch.get("title", "未命名章节")
        content = ch.get("content", "")
        summary = ch.get("summary", "")

        lines.append(f"【{title}】")
        if summary:
            lines.append(f"摘要：{summary}")
        if content:
            lines.append(content[:500] + ("..." if len(content) > 500 else ""))
        lines.append("")

    return "\n".join(lines)


def _clean_summary_text(summary: str) -> str:
    """清理摘要文本格式"""
    if not summary:
        return ""

    # 移除 markdown 代码块
    summary = re.sub(r'```[\s\S]*?```', '', summary)

    # 移除常见的开头废话
    summary = re.sub(r'^(摘要：|摘要:|本章摘要：|本章摘要:|章节摘要：|章节摘要:)\s*', '', summary, flags=re.IGNORECASE)

    # 移除 "以下是..." 开头
    summary = re.sub(r'^以下是.*?[:：]\s*', '', summary, flags=re.IGNORECASE)
    summary = re.sub(r'^好的[，,。]?\s*', '', summary, flags=re.IGNORECASE)
    summary = re.sub(r'^这是.*?[:：]\s*', '', summary, flags=re.IGNORECASE)

    # 移除多余的空行和空格
    summary = summary.strip()

    # 限制长度（300字以内）
    if len(summary) > 300:
        summary = summary[:300] + "..."

    return summary


def _format_characters_text(characters: List[Dict[str, Any]]) -> str:
    """将角色数据格式化为可读文本"""
    lines = []
    for char in characters:
        c = char.get("static", {})
        name = c.get("name", "")
        if not name:
            continue

        line = f"【{name}】({c.get('identity', '配角')})"
        if c.get('age'):
            line += f" 年龄:{c['age']}"
        if c.get('occupation'):
            line += f" 职业:{c['occupation']}"
        if c.get('personality'):
            line += f" 性格:{c['personality']}"
        if c.get('goals'):
            line += f" 目标:{c['goals']}"
        if c.get('background'):
            line += f"\n背景: {c['background']}"
        if c.get('abilities'):
            line += f"\n能力: {c['abilities']}"
        if c.get('flaws'):
            line += f" 缺陷: {c['flaws']}"

        # 关系
        rels = char.get("relationships", {}).get("relationships", [])
        if rels:
            rel_text = "、".join([
                f"{r.get('target_name', '')}({r.get('relation_type', '')})"
                for r in rels
            ])
            line += f"\n关系: {rel_text}"

        lines.append(line)

    return "\n\n".join(lines)


def _format_timeline_text(timeline: Dict[str, Any]) -> str:
    """将时间线数据格式化为可读文本"""
    lines = []

    name = timeline.get("name", "时间线")
    current_time = timeline.get("current_time", "")

    lines.append(f"【{name}】")
    if current_time:
        lines.append(f"当前时间: {current_time}")

    events = timeline.get("events", [])
    if events:
        lines.append("\n事件列表:")
        # 按时间排序
        sorted_events = sorted(events, key=lambda e: e.get("time", ""))
        for event in sorted_events:
            time = event.get("time", "未知时间")
            title = event.get("title", "未命名")
            location = event.get("location", "")
            characters = event.get("characters", [])
            impact = event.get("impact", {})

            line = f"  [{time}] {title}"
            if location:
                line += f" @{location}"
            if characters:
                line += f" ({', '.join(characters)})"
            lines.append(line)

            if impact:
                impact_text = "、".join([f"{k}: {v}" for k, v in impact.items()])
                lines.append(f"    影响: {impact_text}")

    return "\n".join(lines)


def _format_plot_text(plot: Dict[str, Any]) -> str:
    """将剧情数据格式化为可读文本"""
    lines = []
    lines.append(f"【剧情：{plot.get('title', '未命名')}】")
    lines.append(f"目标：{plot.get('goal', '')}")
    lines.append(f"冲突：{plot.get('conflict', '')}")
    lines.append(f"类型：{plot.get('conflict_type', 'resource')}")
    lines.append(f"难度：{plot.get('difficulty', 5)}/10")
    lines.append(f"紧迫度：{plot.get('urgency', 5)}/10")

    tags = plot.get("tags", [])
    if tags:
        lines.append(f"标签：{', '.join(tags)}")

    events = plot.get("events", [])
    if events:
        lines.append("\n【事件列表】")
        for i, event in enumerate(events, 1):
            title = event.get("title", "")
            desc = event.get("description", "")
            characters = event.get("characters", [])
            location = event.get("location", "")
            impact = event.get("impact", {})

            lines.append(f"\n{i}. {title}")
            if desc:
                lines.append(f"   {desc}")
            if characters:
                lines.append(f"   角色：{', '.join(characters)}")
            if location:
                lines.append(f"   地点：{location}")
            if impact:
                impact_text = "、".join([f"{k}: {v}" for k, v in impact.items()])
                lines.append(f"   影响：{impact_text}")

    return "\n".join(lines)


async def orchestrator_node(state: LangGraphAgentState) -> LangGraphAgentState:
    """
    Orchestrator 节点 - 多 Agent 协作
    处理所有意图
    """
    from .orchestrator import AgentOrchestrator

    payload = state["payload"]
    intent = state["intent"]
    model_config = payload.model_config or ModelConfig()

    # 只记录非敏感字段：api_key 哪怕只是前缀也不进日志
    _logger.info(
        f"model_config: provider={model_config.provider}, "
        f"model={model_config.model}, api_key={'set' if model_config.api_key else 'missing'}"
    )

    # 构建 model_config 字典
    model_config_dict = {
        "provider": model_config.provider,
        "api_key": model_config.api_key,
        "base_url": model_config.base_url,
        "model": model_config.model,
        "proxy": model_config.proxy,
        "temperature": model_config.temperature,
        "chapter_word_min": model_config.chapter_word_min,
        "chapter_word_max": model_config.chapter_word_max,
        "summary_word_min": model_config.summary_word_min,
        "summary_word_max": model_config.summary_word_max,
    }

    # 创建 Orchestrator
    orchestrator = AgentOrchestrator(
        work_id=payload.work_id,
        model_config=model_config_dict,
    )

    # 加载世界观
    if payload.work_context and payload.work_context.worldview:
        try:
            worldview_data = parse_worldview_json(payload.work_context.worldview, payload.work_id)
            if worldview_data:
                orchestrator.load_worldview(worldview_data.to_dict())
        except Exception as e:
            _logger.error(f"Failed to load worldview: {e}")

    # 加载角色
    if payload.work_context and payload.work_context.roles:
        try:
            roles_text = payload.work_context.roles
            roles_match = re.search(r'\[\s*\{[\s\S]*\}\s*\]', roles_text)
            if roles_match:
                roles_data = json.loads(roles_match.group(0))
                orchestrator.load_characters({"characters": roles_data})
        except Exception as e:
            _logger.error(f"Failed to load characters: {e}")

    # 构建上下文
    recent_chapters = []
    for ch in payload.recent_chapters:
        recent_chapters.append({
            "id": ch.id,
            "title": ch.title,
            "content": ch.content,
            "summary": ch.summary,
        })

    context = {
        "novel_title": payload.novel_title,
        "novel_genre": payload.novel_genre,
        "recent_chapters": recent_chapters,
        "chapter_title": payload.active_chapter.title if payload.active_chapter else "",
        "chapter_excerpt": payload.active_chapter.content if payload.active_chapter else "",
        "chapter_id": payload.active_chapter.id if payload.active_chapter else "",
        "roles": payload.work_context.roles if payload.work_context else "",
        "worldview": payload.work_context.worldview if payload.work_context else "",
        "timeline": payload.work_context.timeline if payload.work_context else "",
        "outline": payload.work_context.outline if payload.work_context else "",
        "memory_context": state.get("memory_context", ""),
        "work_path": payload.work_path,  # 传递作品文件夹路径
    }

    # 调用 Orchestrator
    try:
        result = await orchestrator.process_user_input(
            user_input=payload.user_message,
            context=context,
        )

        if result.success:
            # 根据意图确定输出模式
            suggested_mode = _get_suggested_mode(intent)
            target_section = _get_target_section(intent)

            # 获取输出内容
            output = result.output
            raw_response = output.get("raw_response", "")
            sections = {}  # 初始化

            # 对于 create_work，聚合所有任务结果
            if intent == Intent.CREATE_WORK:
                # 从 metadata 获取所有任务结果
                all_results = result.metadata.get("all_results", {})
                sections = output.get("sections", {})
                _logger.info(f"CREATE_WORK sections: {list(sections.keys())}")
                _logger.info(f"CREATE_WORK all_results: {list(all_results.keys())}")

                # 返回第一个区域作为主内容，同时返回所有区域
                if sections:
                    first_section = next((s for s in ["worldview", "roles", "outline", "timeline"] if s in sections), None)
                    suggested_content = sections.get(first_section, "")
                    suggested_mode = "replace_section"
                    target_section = first_section
                else:
                    suggested_content = _format_multi_task_results(all_results)
                    suggested_mode = "multi"
                    target_section = None
            # 对于 write_chapter，使用 content 和 summary
            elif intent == Intent.WRITE_CHAPTER:
                suggested_content = output.get("content", raw_response)
                chapter_summary = output.get("summary", "")
            else:
                suggested_content = raw_response
                chapter_summary = None

            return {
                **state,
                "llm_response": raw_response,
                "chapter_summary": chapter_summary if intent != Intent.CREATE_WORK else None,
                "skill": intent,
                "suggested_mode": suggested_mode,
                "target_section": target_section,
                "suggested_content": suggested_content if suggested_mode != "none" else None,
                "sections": sections if intent == Intent.CREATE_WORK else None,  # 多区域数据
                "error": None,
            }
        else:
            return {
                **state,
                "error": result.error,
                "skill": intent,
                "suggested_mode": "none",
            }
    except Exception as e:
        _logger.error(f"Error: {e}")
        return {
            **state,
            "error": str(e),
            "skill": intent,
            "suggested_mode": "none",
        }


def _format_multi_task_results(all_results: Dict[str, Any]) -> str:
    """格式化多任务结果"""
    lines = []
    for task_id, task_result in all_results.items():
        if not isinstance(task_result, dict):
            continue
        output = task_result.get("output", {})
        raw = output.get("raw_response", "")
        if raw:
            # 截取前500字符
            lines.append(raw[:500] + ("..." if len(raw) > 500 else ""))
    return "\n\n---\n\n".join(lines)


def _get_suggested_mode(intent: str) -> str:
    """根据意图确定输出模式"""
    if intent == Intent.REWRITE_TEXT or intent == Intent.EXPAND_CONTENT:
        return "replace"
    elif intent == Intent.WRITE_CHAPTER or intent == Intent.GENERATE_DIALOGUE:
        return "append"
    elif intent in [
        Intent.ANALYZE_CHAPTER,
        Intent.GENERATE_TITLE,
    ]:
        return "none"
    elif intent in [
        Intent.GENERATE_ROLES,
        Intent.MODIFY_ROLES,  # 修改角色也使用 replace_section
        Intent.GENERATE_WORLDVIEW,
        Intent.GENERATE_TIMEVIEW,
        Intent.GENERATE_TIMELINE,
        Intent.GENERATE_OUTLINE,
    ]:
        return "replace_section"
    elif intent == Intent.CHECK_CONSISTENCY:
        return "none"
    else:
        return "none"


def _get_target_section(intent: str) -> Optional[str]:
    """根据意图确定目标区域"""
    section_map = {
        Intent.GENERATE_ROLES: "roles",
        Intent.MODIFY_ROLES: "roles",  # 修改角色也写入 roles 区域
        Intent.GENERATE_WORLDVIEW: "worldview",
        Intent.GENERATE_TIMEVIEW: "worldview",
        Intent.GENERATE_TIMELINE: "timeline",
        Intent.GENERATE_OUTLINE: "outline",
    }
    return section_map.get(intent)


async def run_agent_turn(payload: AgentPayload) -> Dict[str, Any]:
    """
    运行一次 Agent 回合
    顺序执行: intent -> memory -> prompt -> orchestrator -> output

    Args:
        payload: 输入负载

    Returns:
        包含 skill, suggested_mode, suggested_content 等的字典
    """
    # 初始状态
    state: LangGraphAgentState = {
        "payload": payload,
        "intent": "",
        "intents": [],
        "intent_detail": "",
        "memory_context": "",
        "system_prompt": "",
        "user_prompt": "",
        "llm_response": "",
        "skill": "",
        "suggested_mode": "none",
        "target_section": None,
        "suggested_content": None,
        "sections": None,
        "characters_data": None,
        "worldview_data": None,
        "timeline_data": None,
        "plot_data": None,
        "chapters_data": None,
        "chapter_summary": None,
        "error": None,
    }

    # 顺序执行各节点
    state = await intent_node(state)
    state = memory_retrieve_node(state)
    state = prompt_node(state)
    state = await orchestrator_node(state)
    state = output_node(state)

    # 返回结构化结果（使用驼峰命名匹配前端期望）
    return {
        "skill": state["skill"],
        "intent": state["intent"],
        "rawReply": state["llm_response"],
        "suggestedMode": state["suggested_mode"],
        "targetSection": state["target_section"],
        "suggestedContent": state["suggested_content"],
        "sectionsData": state.get("sections"),
        "charactersData": state.get("characters_data"),
        "worldviewData": state.get("worldview_data"),
        "timelineData": state.get("timeline_data"),
        "plotData": state.get("plot_data"),
        "chaptersData": state.get("chapters_data"),
        "chapterSummary": state.get("chapter_summary"),
        "error": state.get("error"),
    }


def run_agent_turn_sync(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    同步版本运行 Agent 回合

    Args:
        payload: 字典形式的输入负载

    Returns:
        Agent 运行结果
    """
    # 转换字典为 AgentPayload 对象
    payload_obj = _dict_to_payload(payload)

    import asyncio
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(run_agent_turn(payload_obj))


def _dict_to_payload(payload: Dict[str, Any]) -> AgentPayload:
    """
    将字典转换为 AgentPayload 对象
    """
    from .core.agent_state import AgentPayload, Chapter, WorkContext, ModelConfig

    return AgentPayload(
        user_message=payload.get("userMessage", ""),
        work_id=payload.get("workId", ""),
        work_path=payload.get("workPath", ""),  # 作品文件夹路径
        novel_title=payload.get("novelTitle", "未命名"),
        novel_genre=payload.get("novelGenre", "其他"),
        active_chapter=Chapter(
            title=payload.get("activeChapter", {}).get("title", ""),
            content=payload.get("activeChapter", {}).get("content", ""),
            summary=payload.get("activeChapter", {}).get("summary", ""),
        ) if payload.get("activeChapter") else None,
        work_context=WorkContext(
            roles=payload.get("workContext", {}).get("roles", ""),
            worldview=payload.get("workContext", {}).get("worldview", ""),
            timeline=payload.get("workContext", {}).get("timeline", ""),
            outline=payload.get("workContext", {}).get("outline", ""),
            settings=payload.get("workContext", {}).get("settings", ""),
            background=payload.get("workContext", {}).get("background", ""),
            timeview=payload.get("workContext", {}).get("timeview", ""),
        ) if payload.get("workContext") else None,
        recent_chapters=[
            Chapter(
                title=ch.get("title", ""),
                content=ch.get("content", ""),
                summary=ch.get("summary", ""),
            )
            for ch in payload.get("recentChapters", [])
        ],
        model_config=ModelConfig(
            provider=payload.get("modelConfig", {}).get("provider", "openai_compatible"),
            api_key=payload.get("modelConfig", {}).get("apiKey", ""),
            base_url=payload.get("modelConfig", {}).get("baseUrl", ""),
            model=payload.get("modelConfig", {}).get("model", ""),
            chat_path=payload.get("modelConfig", {}).get("chatPath", ""),
            anthropic_version=payload.get("modelConfig", {}).get("anthropicVersion", "2023-06-01"),
        ) if payload.get("modelConfig") else None,
    )


# 方便直接调用
def run(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    兼容旧接口的运行函数

    Args:
        payload: 字典形式的输入负载

    Returns:
        Agent 运行结果
    """
    return run_agent_turn_sync(payload)

