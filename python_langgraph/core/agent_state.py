"""
AI Novel Agent - LangGraph State Definitions
定义 LangGraph 的状态结构
"""

from typing import TypedDict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class Chapter:
    """章节数据结构"""
    id: str = ""
    title: str = ""
    content: str = ""
    summary: str = ""  # 章节摘要


@dataclass
class WorkContext:
    """作品上下文"""
    roles: str = ""
    worldview: str = ""
    timeview: str = ""
    timeline: str = ""
    outline: str = ""
    settings: str = ""
    background: str = ""


@dataclass
class ModelConfig:
    """模型配置"""
    provider: str = "openai_compatible"
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    chat_path: str = ""
    anthropic_version: str = "2023-06-01"
    temperature: float = 0.75
    proxy: str = ""  # 代理地址，如 http://127.0.0.1:7890
    # 写作配置（区间）
    chapter_word_min: int = 600   # 章节最小字数
    chapter_word_max: int = 1200  # 章节最大字数
    summary_word_min: int = 100   # 摘要最小字数
    summary_word_max: int = 200   # 摘要最大字数


@dataclass
class AgentPayload:
    """Agent 输入负载"""
    user_message: str = ""
    work_id: str = ""
    work_path: str = ""  # 作品文件夹路径，用于直接保存
    novel_title: str = "未命名"
    novel_genre: str = "其他"
    active_chapter: Optional[Chapter] = None
    work_context: Optional[WorkContext] = None
    recent_chapters: List[Chapter] = field(default_factory=list)
    model_config: Optional[ModelConfig] = None


class Intent:
    """意图类型常量"""
    CREATE_WORK = "create_work"                # 创建新作品（复合意图）
    GENERATE_ROLES = "generate_roles"          # 创建/生成新角色
    MODIFY_ROLES = "modify_roles"              # 修改现有角色
    GENERATE_WORLDVIEW = "generate_worldview"
    GENERATE_TIMEVIEW = "generate_timeview"
    GENERATE_TIMELINE = "generate_timeline"
    GENERATE_OUTLINE = "generate_outline"
    SPLIT_OUTLINE = "split_outline"
    WRITE_CHAPTER = "write_chapter"
    REWRITE_TEXT = "rewrite_text"
    SUMMARIZE_CHAPTER = "summarize_chapter"
    CHECK_CONSISTENCY = "check_consistency"
    GENERATE_PLOT = "generate_plot"        # 生成剧情
    EXPAND_CONTENT = "expand_content"      # 扩写/丰富内容
    GENERATE_DIALOGUE = "generate_dialogue"  # 生成角色对话
    GENERATE_TITLE = "generate_title"      # 生成标题/命名
    ANALYZE_CHAPTER = "analyze_chapter"    # 分析章节
    CHAT = "chat"


class AgentState(TypedDict):
    """LangGraph 状态"""
    # 输入
    payload: AgentPayload

    # 意图识别结果
    intent: str
    intent_detail: str

    # 提示词
    system_prompt: str
    user_prompt: str

    # LLM 响应
    llm_response: str
    raw_reply: str

    # 输出结构化结果
    skill: str
    suggested_mode: str  # append, replace, replace_section, none
    target_section: Optional[str]
    suggested_content: Optional[str]

    # 错误处理
    error: Optional[str]
