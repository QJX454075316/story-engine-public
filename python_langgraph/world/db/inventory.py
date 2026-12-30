"""Item, location, and world-history helpers for WorldStateDB."""

import json
from typing import List


class InventoryDBMixin:
    """CRUD helpers for items, locations, and world history tables."""

    def create_item(self, work_id: str, name: str, item_type: str = "misc",
                    owner_id: str = "", location: str = "", **props) -> "ItemInstance":
        """Create and store an ItemInstance."""
        from ..world_state_db import ItemInstance

        item = ItemInstance.create(work_id, name, item_type, owner_id, **props)
        if location:
            item.location = location
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO items (id, work_id, name, item_type, owner_id,
                   location, status, properties, history, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (item.id, work_id, name, item_type, owner_id, item.location,
                 item.status, json.dumps(item.properties, ensure_ascii=False),
                 json.dumps(item.history, ensure_ascii=False),
                 item.created_at, item.updated_at),
            )
        return item

    def get_item_inventory(self, work_id: str, owner_id: str = None,
                           location: str = None) -> List[dict]:
        """List items by owner or location."""
        if owner_id:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE work_id=? AND owner_id=? AND status='active'",
                (work_id, owner_id),
            ).fetchall()
        elif location:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE work_id=? AND location=? AND status='active'",
                (work_id, location),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE work_id=? AND status='active'",
                (work_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def create_location(self, work_id: str, name: str, description: str = "",
                        properties: dict = None) -> str:
        """Create a location entity and return its ID."""
        from ..world_state_db import _now, _uid

        loc_id = _uid("loc")
        now = _now()
        props = json.dumps({"description": description, **(properties or {})}, ensure_ascii=False)
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO world_entities (id, work_id, entity_type, name,
                   properties, importance, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (loc_id, work_id, "location", name, props, 0.3, now, now),
            )
        return loc_id

    def get_location_connections(self, work_id: str, location_name: str) -> List["LocationConnection"]:
        """Get all connections from a location."""
        from ..world_state_db import LocationConnection

        rows = self._conn.execute(
            "SELECT * FROM location_connections WHERE work_id=? AND from_location=?",
            (work_id, location_name),
        ).fetchall()
        results = []
        for r in rows:
            results.append(LocationConnection(
                from_location=r["from_location"],
                to_location=r["to_location"],
                distance=r["distance"] or 1.0,
                travel_method=r["travel_method"] or "",
                travel_time=r["travel_time"] or "",
                path_description=r["path_description"] or "",
                danger_level=r["danger_level"] or 0,
                requires_key=bool(r["requires_key"]),
                properties=json.loads(r["properties"]) if r["properties"] else {},
            ))
        return results

    def create_history_event(self, work_id: str, title: str, description: str = "",
                             era: str = "", impact_score: float = 0.5,
                             affected_entities: List[str] = None) -> "WorldHistoryEvent":
        """Create and store a WorldHistoryEvent."""
        from ..world_state_db import WorldHistoryEvent, _now, _uid

        event = WorldHistoryEvent(
            id=_uid("hist"), work_id=work_id, title=title,
            description=description, era=era, impact_score=impact_score,
            affected_entities=affected_entities or [],
            created_at=_now(),
        )
        with self.write_transaction() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO world_history_events
                   (id, work_id, title, description, era, relative_time,
                    impact_score, affected_entities, related_events, properties, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (event.id, work_id, title, description, era, "",
                 impact_score,
                 json.dumps(event.affected_entities, ensure_ascii=False),
                 json.dumps(event.related_events, ensure_ascii=False),
                 json.dumps(event.properties, ensure_ascii=False),
                 event.created_at),
            )
        return event

    def get_world_history(self, work_id: str, era: str = None) -> List[dict]:
        """List historical events, optionally filtered by era."""
        if era:
            rows = self._conn.execute(
                "SELECT * FROM world_history_events WHERE work_id=? AND era=? ORDER BY created_at",
                (work_id, era),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM world_history_events WHERE work_id=? ORDER BY created_at",
                (work_id,),
            ).fetchall()
        return [dict(r) for r in rows]
