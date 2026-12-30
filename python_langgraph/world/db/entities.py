"""Entity and relationship table-domain helpers for WorldStateDB."""

import json
from typing import Any, List, Optional


class EntityDBMixin:
    """CRUD helpers for world_entities and entity_relationships."""

    def create_entity(self, work_id: str, entity_type: str, name: str,
                      properties: Optional[dict] = None,
                      parent_id: Optional[str] = None,
                      importance: float = 0.5) -> "WorldEntity":
        from ..world_state_db import WorldEntity, _now, _uid

        eid = _uid("ent")
        now = _now()
        props = json.dumps(properties or {}, ensure_ascii=False)
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO world_entities (id, work_id, entity_type, name, properties, parent_id, importance, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (eid, work_id, entity_type, name, props, parent_id, importance, now, now),
            )
        return WorldEntity(
            id=eid, work_id=work_id, entity_type=entity_type, name=name,
            properties=properties or {}, parent_id=parent_id,
            importance=importance, created_at=now, updated_at=now,
        )

    def get_entity(self, entity_id: str) -> Optional["WorldEntity"]:
        from ..world_state_db import WorldEntity

        row = self.get_conn().execute(
            "SELECT * FROM world_entities WHERE id = ?", (entity_id,)
        ).fetchone()
        return WorldEntity.from_row(row) if row else None

    def get_entity_by_name(self, work_id: str, name: str) -> Optional["WorldEntity"]:
        from ..world_state_db import WorldEntity

        row = self.get_conn().execute(
            "SELECT * FROM world_entities WHERE work_id = ? AND name = ?",
            (work_id, name),
        ).fetchone()
        return WorldEntity.from_row(row) if row else None

    def get_entities_by_type(self, work_id: str, entity_type: str) -> List["WorldEntity"]:
        from ..world_state_db import WorldEntity

        rows = self.get_conn().execute(
            "SELECT * FROM world_entities WHERE work_id = ? AND entity_type = ? ORDER BY importance DESC",
            (work_id, entity_type),
        ).fetchall()
        return [WorldEntity.from_row(r) for r in rows]

    def query_entities(self, work_id: str, filters: Optional[dict] = None) -> List["WorldEntity"]:
        from ..world_state_db import WorldEntity

        query = "SELECT * FROM world_entities WHERE work_id = ?"
        params: List[Any] = [work_id]
        if filters:
            if "entity_type" in filters:
                query += " AND entity_type = ?"
                params.append(filters["entity_type"])
            if "name_like" in filters:
                query += " AND name LIKE ?"
                params.append(f"%{filters['name_like']}%")
            if "min_importance" in filters:
                query += " AND importance >= ?"
                params.append(filters["min_importance"])
        query += " ORDER BY importance DESC"
        rows = self.get_conn().execute(query, params).fetchall()
        return [WorldEntity.from_row(r) for r in rows]

    def update_entity(self, entity_id: str, properties: dict) -> bool:
        from ..world_state_db import _now

        now = _now()
        with self.write_transaction() as conn:
            conn.execute(
                "UPDATE world_entities SET properties = ?, updated_at = ? WHERE id = ?",
                (json.dumps(properties, ensure_ascii=False), now, entity_id),
            )
        return True

    def delete_entity(self, entity_id: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute("DELETE FROM entity_relationships WHERE source_id = ? OR target_id = ?",
                         (entity_id, entity_id))
            conn.execute("DELETE FROM world_entities WHERE id = ?", (entity_id,))
        return True

    def get_all_entities(self, work_id: str) -> List["WorldEntity"]:
        from ..world_state_db import WorldEntity

        rows = self.get_conn().execute(
            "SELECT * FROM world_entities WHERE work_id = ? ORDER BY entity_type, importance DESC",
            (work_id,),
        ).fetchall()
        return [WorldEntity.from_row(r) for r in rows]

    def create_relationship(self, work_id: str, source_id: str, target_id: str,
                            relation_type: str, intensity: int = 5,
                            properties: Optional[dict] = None) -> "RelationshipEntry":
        from ..world_state_db import RelationshipEntry, _now, _uid

        rid = _uid("rel")
        now = _now()
        props = json.dumps(properties or {}, ensure_ascii=False)
        with self.write_transaction() as conn:
            conn.execute(
                "INSERT INTO entity_relationships (id, work_id, source_id, target_id, relation_type, intensity, properties, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (rid, work_id, source_id, target_id, relation_type, intensity, props, now),
            )
        return RelationshipEntry(
            id=rid, work_id=work_id, source_id=source_id, target_id=target_id,
            relation_type=relation_type, intensity=intensity,
            properties=properties or {}, created_at=now,
        )

    def get_relationships_for(self, entity_id: str) -> List["RelationshipEntry"]:
        from ..world_state_db import RelationshipEntry

        rows = self.get_conn().execute(
            "SELECT * FROM entity_relationships WHERE source_id = ? OR target_id = ?",
            (entity_id, entity_id),
        ).fetchall()
        return [RelationshipEntry.from_row(r) for r in rows]

    def get_relationship_between(self, source_id: str, target_id: str) -> Optional["RelationshipEntry"]:
        from ..world_state_db import RelationshipEntry

        row = self.get_conn().execute(
            "SELECT * FROM entity_relationships WHERE (source_id = ? AND target_id = ?) OR (source_id = ? AND target_id = ?)",
            (source_id, target_id, target_id, source_id),
        ).fetchone()
        return RelationshipEntry.from_row(row) if row else None

    def update_relationship(self, rel_id: str, **kwargs) -> bool:
        if not kwargs:
            return False
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        with self.write_transaction() as conn:
            conn.execute(f"UPDATE entity_relationships SET {sets} WHERE id = ?",
                         list(kwargs.values()) + [rel_id])
        return True

    def delete_relationship(self, rel_id: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute("DELETE FROM entity_relationships WHERE id = ?", (rel_id,))
        return True
