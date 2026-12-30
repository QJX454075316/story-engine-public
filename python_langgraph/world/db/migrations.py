"""Migration helpers for WorldStateDB."""

import json
from pathlib import Path


class MigrationDBMixin:
    """Import helpers from legacy JSON and StoryState sources."""

    def migrate_from_json(self, work_path: str) -> dict:
        """Migrate existing work folder JSON files into SQLite. Non-destructive."""
        from ..world_state_db import _logger, _now, _uid

        stats = {"works": 0, "entities": 0, "relationships": 0, "events": 0,
                 "chapters": 0, "char_state": 0}

        p = Path(work_path)
        meta_path = p / ".novel" / "meta.json"
        if not meta_path.exists():
            _logger.warning(f"No meta.json found at {work_path}, skipping migration")
            return stats

        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)

        work_id = meta.get("id", _uid("work"))
        title = meta.get("title", "未命名")
        genre = meta.get("genre", "其他")

        # Create or update work
        existing = self.get_work(work_id)
        if existing:
            self.update_work(work_id, title=title, genre=genre)
        else:
            now = _now()
            with self.write_transaction() as conn:
                conn.execute(
                    "INSERT INTO works (id, title, genre, metadata, created_at, updated_at) VALUES (?, ?, ?, '{}', ?, ?)",
                    (work_id, title, genre, now, now),
                )
        stats["works"] = 1

        # Migrate characters
        chars_path = p / "characters.json"
        if chars_path.exists():
            try:
                with open(chars_path, "r", encoding="utf-8") as f:
                    characters = json.load(f)
                if isinstance(characters, dict):
                    for name, data in characters.items():
                        existing_ent = self.get_entity_by_name(work_id, name)
                        if not existing_ent:
                            props = data if isinstance(data, dict) else {"raw": str(data)}
                            self.create_entity(work_id, "character", name, props)
                            stats["entities"] += 1
            except Exception as e:
                _logger.error(f"migrate characters error: {e}")

        # Migrate chapters
        chapters_dir = p / "chapters"
        if chapters_dir.exists():
            for ch_file in sorted(chapters_dir.glob("*.json")):
                try:
                    with open(ch_file, "r", encoding="utf-8") as f:
                        ch = json.load(f)
                    ch_id = ch.get("id", "")
                    ch_title = ch.get("title", "")
                    ch_summary = ch.get("summary", "")
                    ch_content = ch.get("content", "")
                    ch_order = ch.get("order", 0)
                    # 必须用 upsert：record_chapter 是纯 INSERT，重跑一次迁移
                    # 就把每一章又灌一遍（(work_id, chapter_order) 没有唯一约束）
                    self.upsert_chapter_record(
                        work_id=work_id, title=ch_title,
                        summary=ch_summary,
                        content_preview=ch_content[:500] if ch_content else "",
                        word_count=len(ch_content) if ch_content else 0,
                        chapter_order=ch_order,
                    )
                    stats["chapters"] += 1
                except Exception as e:
                    _logger.error(f"migrate chapter {ch_file} error: {e}")

        _logger.info(f"Migration complete: {stats}")
        return stats

    def migrate_from_story_state(self, story_state) -> None:
        """Import data from an existing StoryState object."""
        from ..world_state_db import _now

        if story_state is None:
            return
        work_id = story_state.work_id

        # Ensure work exists
        existing = self.get_work(work_id)
        if not existing:
            now = _now()
            with self.write_transaction() as conn:
                conn.execute(
                    "INSERT INTO works (id, title, genre, metadata, created_at, updated_at) VALUES (?, '未命名', '其他', '{}', ?, ?)",
                    (work_id, now, now),
                )

        # Migrate character states
        for name, cs in story_state.character_states.items():
            self.upsert_character_state(
                work_id=work_id, character_id=name,
                power_level=cs.power_level,
                emotional_state=cs.emotional_state,
                location=cs.location,
                active_goals=cs.active_goals,
                last_seen_chapter=story_state.last_chapter_id,
            )

        # Create arc from current story state
        if story_state.current_arc:
            existing_arcs = self.get_arcs_by_level(work_id, "main")
            if not existing_arcs:
                self.create_arc(
                    work_id=work_id, level="main",
                    title=story_state.current_arc,
                    description=f"Stage: {story_state.arc_stage}, Progress: {story_state.plot_progress}",
                )
