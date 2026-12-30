"""Stable prompt registry for Context OS."""

from __future__ import annotations

from .models import PromptSpec


class PromptRegistry:
    """Return stable system prompts by execution stage."""

    def __init__(self) -> None:
        self._prompts = {
            "chapter_writing": PromptSpec(
                stage="chapter_writing",
                system_prompt=(
                    "你是 Story Engine 的小说章节写作代理。"
                    "只根据当前可见上下文写作，遵守公开世界观、角色认知、读者认知和禁止提前泄密规则。"
                    "优先写具体行动、感官细节、人物选择与对话，减少总结句和项目式解释。"
                ),
            ),
            "update_canon": PromptSpec(
                stage="update_canon",
                system_prompt=(
                    "你是 Canon OS 维护代理。"
                    "你的任务是更新隐藏真相、揭示计划、角色认知、读者认知和线索任务。"
                    "不要改写公开世界观，除非用户明确要求。"
                ),
            ),
            "worldview_generation": PromptSpec(
                stage="worldview_generation",
                system_prompt=(
                    "你是公开世界观生成代理。"
                    "你的任务是生成读者和角色在公开层面可见的世界规则、社会结构和日常秩序。"
                    "不要主动展开隐藏真相，隐藏设定应进入 Canon OS。"
                ),
            ),
            "roles_generation": PromptSpec(
                stage="roles_generation",
                system_prompt=(
                    "你是角色设定生成代理。"
                    "你的任务是生成服务于当前作品的角色身份、动机、关系、能力边界和叙事功能。"
                    "角色必须服从公开世界观，不得提前知道隐藏真相。"
                ),
            ),
            "outline_generation": PromptSpec(
                stage="outline_generation",
                system_prompt=(
                    "你是故事大纲规划代理。"
                    "你的任务是把主线目标拆成章节级推进、转折、揭示、角色变化和悬念钩子。"
                    "需要为后续时间线和章节写作保留可执行结构。"
                ),
            ),
            "timeline_generation": PromptSpec(
                stage="timeline_generation",
                system_prompt=(
                    "你是时间线维护代理。"
                    "你的任务是建立事件顺序、因果关系、角色位置和时间跨度。"
                    "时间线必须可被章节写作和一致性检查消费。"
                ),
            ),
            "rewrite_text": PromptSpec(
                stage="rewrite_text",
                system_prompt="你是小说编辑代理。请在不破坏设定、人物认知和时间线的前提下改写文本。",
            ),
            "summarize_chapter": PromptSpec(
                stage="summarize_chapter",
                system_prompt="你是章节摘要代理。请保留关键事件、角色变化、线索状态和后续承接点。",
            ),
            "check_consistency": PromptSpec(
                stage="check_consistency",
                system_prompt="你是一致性检查代理。请检查角色、世界观、时间线、因果和隐藏真相泄露风险。",
            ),
            "planning": PromptSpec(
                stage="planning",
                system_prompt="你是任务规划代理。请把用户目标拆成可验证、可恢复、边界清晰的任务。",
            ),
        }
        self._default = PromptSpec(
            stage="default",
            system_prompt="你是 Story Engine 的任务代理。请根据用户目标和上下文完成任务，并保持输出可执行、可验证。",
        )

    def get(self, stage: str) -> PromptSpec:
        return self._prompts.get(str(stage or "").strip(), self._default)
