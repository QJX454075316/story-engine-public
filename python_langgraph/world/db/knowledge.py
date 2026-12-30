"""Fact and character knowledge table-domain helpers for WorldStateDB."""

from typing import List


class KnowledgeDBMixin:
    """CRUD helpers for story_facts and character_knowledge tables."""

    def create_fact(self, fact_data: dict) -> str:
        from ..world_state_db import _now, _uid

        fid = fact_data.get("fact_id") or _uid("fact")
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO story_facts
                   (id, work_id, fact_type, content, source_chapter, confidence,
                    importance, visibility, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (fid, fact_data.get("work_id", ""), fact_data.get("fact_type", "EVENT_FACT"),
                 fact_data.get("content", ""), fact_data.get("source_chapter", 0),
                 fact_data.get("confidence", 1.0), fact_data.get("importance", 5),
                 fact_data.get("visibility", "all"),
                 fact_data.get("created_at") or _now()),
            )
        return fid

    def get_all_facts(self, work_id: str = "") -> List[dict]:
        conn = self.get_conn()
        if work_id:
            rows = conn.execute(
                "SELECT * FROM story_facts WHERE work_id=? ORDER BY source_chapter",
                (work_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM story_facts ORDER BY source_chapter"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_facts_by_character(self, character_name: str, knowledge_state: str = "known") -> List[dict]:
        conn = self.get_conn()
        rows = conn.execute(
            """SELECT sf.* FROM story_facts sf
               INNER JOIN character_knowledge ck ON sf.id = ck.fact_id
               WHERE ck.character_name=? AND ck.knowledge_state=?
               ORDER BY sf.source_chapter""",
            (character_name, knowledge_state),
        ).fetchall()
        return [dict(r) for r in rows]

    def upsert_knowledge(self, fact_id: str, character_name: str,
                         knowledge_state: str, revealed_chapter: int = None,
                         work_id: str = "") -> str:
        from ..world_state_db import _now, _uid

        with self.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM character_knowledge WHERE fact_id=? AND character_name=?",
                (fact_id, character_name),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE character_knowledge SET knowledge_state=?, revealed_chapter=?, updated_at=? WHERE id=?",
                    (knowledge_state, revealed_chapter, _now(), existing["id"]),
                )
                kid = existing["id"]
            else:
                kid = _uid("ck")
                conn.execute(
                    """INSERT INTO character_knowledge
                       (id, work_id, fact_id, character_name, knowledge_state, revealed_chapter, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (kid, work_id, fact_id, character_name, knowledge_state, revealed_chapter, _now()),
                )
        return kid

    def get_character_knowledge(self, work_id: str, character_name: str) -> List[dict]:
        conn = self.get_conn()
        rows = conn.execute(
            "SELECT * FROM character_knowledge WHERE work_id=? AND character_name=?",
            (work_id, character_name),
        ).fetchall()
        return [dict(r) for r in rows]
