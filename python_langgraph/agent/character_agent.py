"""CharacterAgent V6 — 角色行为/长期计划."""

class CharacterAgent:
    def plan(self, chapter: int, chars: list = None) -> dict:
        plans = []
        for c in (chars or [])[:5]:
            try:
                from ..character.character_mind import CharacterMind
                m = CharacterMind(character_id=c.get("id",""), name=c.get("name",""))
                d = m.decide("当前章节"); plans.append({"name":c.get("name",""),"intent":d.get("intent","")})
            except Exception: pass
        return {"characters":plans}

    def build_context(self, p: dict) -> str:
        ch = p.get("characters",[])
        return ("【CharacterAgent】\n"+"\n".join(f"  {c['name']}:{c['intent']}" for c in ch[:5])) if ch else ""
