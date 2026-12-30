"""Summary and export helpers for WorldStateDB."""


class ExportDBMixin:
    """Bulk summary and JSON export helpers."""

    def get_world_summary(self, work_id: str) -> dict:
        """Return a summary of all world state for context assembly."""
        entities = self.get_all_entities(work_id)
        chars = [e for e in entities if e.entity_type == "character"]
        factions = [e for e in entities if e.entity_type == "faction"]
        locations = [e for e in entities if e.entity_type == "location"]

        pending_events = self.get_pending_events(work_id)
        chapters = self.get_recent_chapters(work_id, n=3)
        arcs = self.get_arcs_by_level(work_id, "chapter")
        active_arcs = [a for a in arcs if a.status in ("active", "planned")]

        return {
            "work_id": work_id,
            "entity_counts": {
                "characters": len(chars),
                "factions": len(factions),
                "locations": len(locations),
                "total": len(entities),
            },
            "character_names": [c.name for c in chars],
            "faction_names": [f.name for f in factions],
            "location_names": [l.name for l in locations],
            "pending_events": len(pending_events),
            "chapter_count": self.get_chapter_count(work_id),
            "recent_chapters": chapters,
            "active_arcs": [a.to_dict() for a in active_arcs],
        }

    def export_to_dict(self, work_id: str) -> dict:
        """Export entire world state as a JSON-serializable dict."""
        return {
            "work": self.get_work(work_id),
            "entities": [e.to_dict() for e in self.get_all_entities(work_id)],
            "events": [e.to_dict() for e in self.get_events(work_id)],
            "chapters": self.get_chapters(work_id),
            "arcs": self.get_arc_tree(work_id),
        }
