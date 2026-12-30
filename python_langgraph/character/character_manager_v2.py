"""
CharacterManagerV2 — SQLite-backed character CRUD.
Uses WorldStateDB as the primary storage for character profiles.

Provides full CRUD operations plus relationship management,
replacing the old JSON-based CharacterManager.
"""

import uuid
from datetime import datetime
from typing import Dict, List, Optional, Any


def _uid(prefix: str = "") -> str:
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    r = uuid.uuid4().hex[:6]
    return f"{prefix}_{ts}_{r}" if prefix else f"{ts}_{r}"


class CharacterManagerV2:
    """Character CRUD backed by WorldStateDB."""

    def __init__(self, db):
        """
        Args:
            db: WorldStateDB instance
        """
        self.db = db

    # ================================================================
    # Character CRUD
    # ================================================================

    def create_character(self, work_id: str, profile: dict) -> dict:
        """Create a new character. Returns the profile with DB id."""
        name = profile.get("name", "未命名角色")
        pid = self.db.save_character_profile(work_id, name, profile)
        # Also create a world entity for relationship support
        try:
            self.db.create_entity(work_id, "character", name, profile)
        except Exception:
            pass  # Entity may already exist
        # Also create character state
        try:
            self.db.upsert_character_state(work_id, name)
        except Exception:
            pass
        result = dict(profile)
        result["id"] = pid
        result["name"] = name
        return result

    def get_character(self, work_id: str, character_id: str) -> Optional[dict]:
        """Get a single character by name or ID."""
        # Try by name first
        profile = self.db.get_character_profile(work_id, character_id)
        if profile:
            return profile["profile_data"]
        # Try by entity ID
        entity = self.db.get_entity(character_id)
        if entity and entity.entity_type == "character":
            return {
                "id": entity.id,
                "name": entity.name,
                "properties": entity.properties,
            }
        # Try by name in entities
        entity = self.db.get_entity_by_name(work_id, character_id)
        if entity and entity.entity_type == "character":
            return {
                "id": entity.id,
                "name": entity.name,
                "properties": entity.properties,
            }
        return None

    def list_characters(self, work_id: str) -> List[dict]:
        """List all characters for a work."""
        profiles = self.db.get_character_profiles(work_id)
        entities = self.db.get_entities_by_type(work_id, "character")

        # Merge profiles and entities
        result = []
        seen_names = set()

        for p in profiles:
            data = p["profile_data"]
            if isinstance(data, dict):
                data["_db_id"] = p["id"]
                data["_version"] = p["version"]
                if "name" in data:
                    seen_names.add(data["name"])
            result.append(data)

        for e in entities:
            if e.name not in seen_names:
                char_data = e.properties.copy()
                char_data["id"] = e.id
                char_data["name"] = e.name
                char_data["_entity_id"] = e.id
                result.append(char_data)

        return result

    def update_character(self, work_id: str, character_id: str, updates: dict) -> Optional[dict]:
        """Update a character. character_id can be name or DB id."""
        existing = self.get_character(work_id, character_id)
        if existing is None:
            return None

        name = updates.get("name") or existing.get("name", character_id)
        merged = {**existing, **updates}
        self.db.save_character_profile(work_id, name, merged)

        # Also update entity
        entity = self.db.get_entity_by_name(work_id, name)
        if entity:
            self.db.update_entity(entity.id, merged)
        else:
            self.db.create_entity(work_id, "character", name, merged)

        return merged

    def delete_character(self, work_id: str, character_id: str) -> bool:
        """Delete a character by name or ID."""
        existing = self.get_character(work_id, character_id)
        if existing is None:
            return False

        name = existing.get("name", character_id)
        self.db.delete_character_profile(work_id, name)

        # Also delete entity
        entity = self.db.get_entity_by_name(work_id, name)
        if entity:
            self.db.delete_entity(entity.id)

        return True

    def search_characters(self, work_id: str, query: str) -> List[dict]:
        """Search characters by name or properties."""
        all_chars = self.list_characters(work_id)
        query_lower = query.lower()
        results = []
        for c in all_chars:
            name = c.get("name", "").lower()
            identity = c.get("identity", "").lower()
            personality = c.get("personality", "")
            if isinstance(personality, list):
                personality = " ".join(personality)
            personality = personality.lower()
            if query_lower in name or query_lower in identity or query_lower in personality:
                results.append(c)
        return results

    # ================================================================
    # Relationships
    # ================================================================

    def get_character_relationships(self, work_id: str, character_id: str) -> List[dict]:
        """Get all relationships for a character."""
        entity = self.db.get_entity_by_name(work_id, character_id)
        entity_id = entity.id if entity else character_id
        rels = self.db.get_relationships_for(entity_id)
        return [r.to_dict() for r in rels]

    def add_relationship(self, work_id: str, source_name: str, target_name: str,
                        rel_type: str, intensity: int = 5) -> Optional[dict]:
        """Add a relationship between two characters."""
        source = self.db.get_entity_by_name(work_id, source_name)
        target = self.db.get_entity_by_name(work_id, target_name)

        if not source:
            source = self.db.create_entity(work_id, "character", source_name)
        if not target:
            target = self.db.create_entity(work_id, "character", target_name)

        rel = self.db.create_relationship(
            work_id=work_id,
            source_id=source.id,
            target_id=target.id,
            relation_type=rel_type,
            intensity=intensity,
        )
        return rel.to_dict()

    def get_relationship_between(self, work_id: str, name_a: str, name_b: str) -> Optional[dict]:
        """Get the relationship between two characters."""
        a = self.db.get_entity_by_name(work_id, name_a)
        b = self.db.get_entity_by_name(work_id, name_b)
        if not a or not b:
            return None
        rel = self.db.get_relationship_between(a.id, b.id)
        return rel.to_dict() if rel else None

    # ================================================================
    # Character state
    # ================================================================

    def get_character_state(self, work_id: str, character_id: str) -> Optional[dict]:
        """Get runtime state for a character."""
        state = self.db.get_character_state(work_id, character_id)
        return state.to_dict() if state else None

    def update_character_state(self, work_id: str, character_id: str, **kwargs) -> dict:
        """Update runtime state for a character."""
        state = self.db.upsert_character_state(work_id, character_id, **kwargs)
        return state.to_dict()

    # ================================================================
    # V2.2: Lifecycle metadata helpers
    # ================================================================

    def update_character_metadata(self, work_id: str, character_id: str,
                                  **kwargs) -> Optional[dict]:
        """Update lifecycle metadata fields (tier, status, appearance_count, etc.)."""
        existing = self.get_character(work_id, character_id)
        if existing is None:
            return None
        for key, value in kwargs.items():
            existing[key] = value
        name = existing.get("name", character_id)
        self.db.save_character_profile(work_id, name, existing)
        return existing

    def get_characters_by_tier(self, work_id: str, tier: str) -> List[dict]:
        """List all characters of a given tier (S/A/B/C/D/E)."""
        all_chars = self.list_characters(work_id)
        return [c for c in all_chars if c.get("tier", "E") == tier]

    def get_characters_by_status(self, work_id: str, status: str) -> List[dict]:
        """List all characters with a given status (active/dormant/retired/dead)."""
        all_chars = self.list_characters(work_id)
        return [c for c in all_chars if c.get("status", "active") == status]

    def get_reusable_characters(self, work_id: str,
                                 role: str = "",
                                 location: str = "") -> List[dict]:
        """Find dormant/retired characters that can be reused for a given role."""
        dormant = self.get_characters_by_status(work_id, "dormant")
        retired = self.get_characters_by_status(work_id, "retired")
        candidates = dormant + retired
        if not role:
            return candidates
        role_lower = role.lower()
        results = []
        for c in candidates:
            identity = str(c.get("identity", "")).lower()
            if role_lower in identity or identity in role_lower:
                results.append(c)
        return results

    def bulk_update_characters(self, work_id: str,
                               characters: List[dict]) -> int:
        """Persist multiple character updates at once. Returns count updated."""
        count = 0
        for char in characters:
            name = char.get("name", "")
            if name:
                self.db.save_character_profile(work_id, name, char)
                count += 1
        return count
