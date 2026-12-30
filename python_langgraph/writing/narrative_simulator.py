"""
Narrative Simulator — P3 of Story Engine v6.
Pre-simulates key scenes before writing to avoid template-driven outcomes.
Input: scene + participants + context
Output: simulation result with action sequence, dialogue turns, surprises
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class SimulationResult:
    """Result of pre-writing simulation for a scene."""
    scene_index: int
    outcome: str = ""
    action_sequence: List[str] = field(default_factory=list)
    dialogue_turns: List[dict] = field(default_factory=list)
    emotion_shifts: Dict[str, str] = field(default_factory=dict)
    surprises: List[str] = field(default_factory=list)
    constraint_violations: List[str] = field(default_factory=list)
    tension_curve: List[float] = field(default_factory=list)
    branch_outcomes: List[str] = field(default_factory=list)


class NarrativeSimulator:
    """
    Simulates key scenes before writing to discover non-obvious outcomes.
    Example: interrogation scene → simulate questions/lies/breakdown → outcome "FAILED"
    Writer then writes based on "failed interrogation" — not template "always succeed".
    """

    SIMULATION_PROMPT = """你是小说场景模拟器。严格基于角色人格和已知信息，模拟场景的可能走向。

模拟原则：
1. 不预设结局 — 角色可能失败、被欺骗、情绪失控
2. 角色行为由其人格驱动，不由剧情需要驱动
3. 信息不对称严格保持 — 角色只使用已知信息做决策
4. 每个行动都有后果，后果驱动下一步行动

返回JSON：
{
  "outcome": "模拟结局的一句话描述",
  "action_sequence": ["行动1", "行动2"],
  "dialogue_turns": [
    {"speaker": "角色名", "says": "说的内容", "intent": "真实意图", "subtext": "潜台词"}
  ],
  "emotion_shifts": {"角色名": "平静→紧张"},
  "surprises": ["模拟中出现的意外发现"],
  "tension_curve": [30, 45, 60, 80, 70]
}"""

    def __init__(self, llm_fn=None):
        self.llm_fn = llm_fn

    def simulate(self, scene: dict,
                 participants: List[dict],
                 context: Optional[dict] = None) -> SimulationResult:
        """Simulate a single scene."""
        if self.llm_fn:
            return self._simulate_with_llm(scene, participants, context)
        return self._simulate_rule_based(scene, participants, context)

    def simulate_chapter(self, scenes: List[dict],
                         participants: List[dict],
                         context: Optional[dict] = None) -> List[SimulationResult]:
        """Simulate all key scenes in a chapter."""
        return [self.simulate(s, participants, context) for s in scenes if self._is_key_scene(s)]

    def to_prompt(self, result: SimulationResult) -> str:
        """Convert simulation result into Writer instructions."""
        lines = [f"【场景{result.scene_index+1} 模拟结果】"]
        lines.append(f"模拟结局: {result.outcome}")
        if result.action_sequence:
            lines.append("行动序列:")
            for a in result.action_sequence:
                lines.append(f"  → {a}")
        if result.dialogue_turns:
            lines.append("对话模拟:")
            for dt in result.dialogue_turns:
                lines.append(f"  {dt.get('speaker','?')}: \"{dt.get('says','')[:80]}\"")
                if dt.get("subtext"):
                    lines.append(f"    [潜台词: {dt['subtext'][:60]}]")
        if result.surprises:
            lines.append("意外发现:")
            for s in result.surprises:
                lines.append(f"  - {s}")
        if result.constraint_violations:
            lines.append("注意事项 (避免):")
            for v in result.constraint_violations:
                lines.append(f"  - {v}")
        if result.tension_curve:
            lines.append(f"张力参考: {' → '.join(str(int(t)) for t in result.tension_curve)}")
        return "\n".join(lines)

    def to_chapter_prompt(self, results: List[SimulationResult]) -> str:
        """Generate a complete simulation prompt block for all scenes."""
        if not results:
            return ""
        parts = ["【叙事模拟 — 按模拟结果写作】"]
        for r in results:
            parts.append(self.to_prompt(r))
            parts.append("---")
        return "\n".join(parts)

    # ================================================================
    # Internal
    # ================================================================

    def _is_key_scene(self, scene: dict) -> bool:
        combined = f"{scene.get('conflict','')} {scene.get('objective','')}".lower()
        key_markers = ["审问","对决","揭示","审讯","真相","背叛","confrontation",
                       "reveal","climax","showdown","interrogation"]
        return any(m in combined for m in key_markers)

    def _simulate_with_llm(self, scene: dict,
                           participants: List[dict],
                           context: Optional[dict]) -> SimulationResult:
        scene_text = f"场景: {scene.get('title','')} — {scene.get('objective','')}\n冲突: {scene.get('conflict','')}"
        if context:
            scene_text += f"\n地点: {context.get('location','')}\n时间: {context.get('time','')}"

        parts_text = "\n\n".join(
            f"角色: {p.get('name','?')}\n  价值观: {p.get('values',[])}\n  恐惧: {p.get('fears',[])}\n"
            f"  欲望: {p.get('desires',[])}\n  弱点: {p.get('weaknesses',[])}\n  已知: {p.get('known_facts',[])}"
            for p in participants[:4]
        )

        user = f"""{scene_text}

参与角色:
{parts_text}

请模拟这个场景的可能走向。"""

        try:
            response = self.llm_fn(self.SIMULATION_PROMPT, user)
            from ..core.json_utils import extract_json
            data = extract_json(response)
            if isinstance(data, dict):
                return SimulationResult(
                    scene_index=scene.get("index", 0),
                    outcome=data.get("outcome", ""),
                    action_sequence=data.get("action_sequence", []),
                    dialogue_turns=data.get("dialogue_turns", []),
                    emotion_shifts=data.get("emotion_shifts", {}),
                    surprises=data.get("surprises", []),
                    tension_curve=data.get("tension_curve", []),
                )
        except Exception:
            pass

        return self._simulate_rule_based(scene, participants, context)

    def _simulate_rule_based(self, scene: dict,
                             participants: List[dict],
                             context: Optional[dict]) -> SimulationResult:
        scene_index = scene.get("index", 0)
        conflict = scene.get("conflict", "")
        objective = scene.get("objective", "")

        actions = []
        surprises = []
        dialogue = []
        tension = [30]

        for i, p in enumerate(participants[:4]):
            name = p.get("name", f"角色{i}")
            weaknesses = [w.lower() for w in p.get("weaknesses", [])]
            values = [v.lower() for v in p.get("values", [])]

            if any(w in weaknesses for w in ["懦弱","胆小","逃避"]):
                tendency = "avoid"
            elif any(w in weaknesses for w in ["冲动","鲁莽"]):
                tendency = "confront"
            elif any(w in values for w in ["正义","勇气"]):
                tendency = "confront"
            elif any(w in weaknesses for w in ["狡诈","欺骗"]):
                tendency = "manipulate"
            else:
                tendency = "observe"

            if tendency == "confront":
                actions.append(f"{name}直接面对'{conflict}'")
                dialogue.append({"speaker": name, "says": "我不会退让。", "intent": "表明立场", "subtext": ""})
                tension.append(tension[-1] + 15)
            elif tendency == "avoid":
                actions.append(f"{name}回避'{conflict}'")
                dialogue.append({"speaker": name, "says": "我们需要另想办法。", "intent": "缓和局势", "subtext": "不想正面冲突"})
                tension.append(tension[-1] - 5)
            elif tendency == "manipulate":
                actions.append(f"{name}试图操控'{objective}'的走向")
                surprises.append(f"发现{name}在暗中操纵")
                dialogue.append({"speaker": name, "says": "你有没有想过...另一种可能？", "intent": "引导方向", "subtext": "不说破真相"})
                tension.append(tension[-1] + 10)
            else:
                actions.append(f"{name}保持观察")
                tension.append(tension[-1] + 5)

        num_confront = sum(1 for a in actions if "直接面对" in a)
        if num_confront >= 2:
            outcome = "冲突升级，局面趋于对抗"
        elif any("操纵" in a for a in actions):
            outcome = "暗中博弈，有人试图操控局面"
        elif any("回避" in a for a in actions):
            outcome = "冲突被暂时回避，但根本问题未解决"
        else:
            outcome = "各方保持观望，局面暂时平衡"

        return SimulationResult(
            scene_index=scene_index, outcome=outcome,
            action_sequence=actions, dialogue_turns=dialogue,
            surprises=surprises, tension_curve=tension,
        )


