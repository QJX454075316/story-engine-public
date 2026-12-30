"""Critic score table-domain helpers for WorldStateDB."""

import json
from typing import List


class CriticScoreDBMixin:
    """CRUD helpers for the critic_scores table."""

    def save_critic_score(self, work_id: str, chapter_id: int, score_data: dict) -> str:
        from ..world_state_db import _now, _uid

        sid = _uid("cs")
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT INTO critic_scores
                   (id, work_id, chapter_id, overall_score, consistency, character_fidelity,
                    scene_completeness, pacing, emotion, issues_data, passed, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (sid, work_id, chapter_id, score_data.get("overall_score", 70),
                 score_data.get("consistency", 70), score_data.get("character_fidelity", 70),
                 score_data.get("scene_completeness", 70), score_data.get("pacing", 70),
                 score_data.get("emotion", 70),
                 json.dumps(score_data.get("issues", []), ensure_ascii=False),
                 1 if score_data.get("passed", True) else 0, _now()),
            )
        return sid

    def get_critic_scores(self, work_id: str, chapter_id: int = None) -> List[dict]:
        conn = self.get_conn()
        if chapter_id is not None:
            rows = conn.execute(
                "SELECT * FROM critic_scores WHERE work_id=? AND chapter_id=? ORDER BY created_at DESC",
                (work_id, chapter_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM critic_scores WHERE work_id=? ORDER BY chapter_id DESC",
                (work_id,),
            ).fetchall()
        return [dict(r) for r in rows]
