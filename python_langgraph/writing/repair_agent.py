"""
RepairAgent — V4.0 修复代理.
Targeted fix between Critic and Refine for timeline/setting/OOC/foreshadow issues.
"""

from typing import List, Optional, Any


class RepairAgent:
    def __init__(self, llm_fn=None):
        self.llm_fn = llm_fn

    REPAIR_PROMPT = """你是小说编辑。请修复以下文本中的具体问题。

【需要修复的问题】
{issues}

【原文】
{original}

【修复规则】
- 只修复列出的问题，不改动其他内容
- 保持原文风格和节奏
- 时间线: 调整事件顺序使因果合理
- 设定: 移除或替换违反世界观的元素
- OOC: 让角色行为符合性格设定
- 伏笔: 补充遗漏的伏笔回收
- 剧情: 填补逻辑断层

只返回修复后的完整文本。"""

    def build_repair_prompt(self, draft: str, issues: List[str]) -> str:
        return self.REPAIR_PROMPT.format(
            issues="\n".join(f"- {i}" for i in issues[:8]), original=draft)

    def needs_repair(self, critic_result: Any) -> bool:
        score = getattr(critic_result, 'overall_score', getattr(critic_result, 'score', 100))
        if score < 70: return True
        for i in getattr(critic_result, 'issues', []):
            if getattr(i, 'severity', '') == 'critical': return True
        return False

    def extract_issues(self, critic_result: Any) -> List[str]:
        issues = []
        for i in getattr(critic_result, 'issues', []):
            desc = getattr(i, 'description', str(i))
            dim = getattr(i, 'dimension', '')
            issues.append(f"[{dim}] {desc}" if dim else desc)
        return issues
