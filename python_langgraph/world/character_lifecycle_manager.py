"""
CharacterLifecycleManager — V2.2 角色生命周期管理.
Handles promotion, dormancy, recycling, and retirement of characters
across the S/A/B/C/D/E tier system.
"""

from typing import Dict, List, Optional, Any


class CharacterLifecycleManager:
    """Manages character tier promotion, dormancy, recovery, and recycling.

    Tier system:
      S = 主角 (protagonist)
      A = 核心角色 (core character)
      B = 重要配角 (major supporting)
      C = 卷配角 (volume supporting)
      D = 临时NPC (temporary NPC)
      E = 路人 (extra)

    Promotion rules:
      D→C: appearance_count >= 3
      C→B: appearance_count >= 10
      B→A: appearance_count >= 30 AND importance_score >= 0.6
      A→S: requires manual promotion (no auto-promotion)

    Dormancy:
      (current_chapter - last_appearance_chapter) > 50 → status = "dormant"

    Status transitions:
      active ↔ dormant (revive via recycling)
      active → retired (manual or auto if dead/irrelevant)
      active → dead (narrative event)
    """

    PROMOTION_THRESHOLDS = [
        ("D", "C", 3),
        ("C", "B", 10),
        ("B", "A", 30),
    ]

    DORMANCY_THRESHOLD = 50

    def __init__(self):
        pass

    # ================================================================
    # Promotion
    # ================================================================

    def evaluate_promotions(self, characters: List[Dict[str, Any]],
                            current_chapter: int) -> List[Dict[str, Any]]:
        """Evaluate and apply promotions for all characters.

        Returns list of promotion events: {char_name, old_tier, new_tier, reason}
        """
        events = []
        for char in characters:
            result = self.check_promotion(char, current_chapter)
            if result:
                events.append(result)
        return events

    def check_promotion(self, char: Dict[str, Any],
                        current_chapter: int) -> Optional[Dict[str, Any]]:
        """Check if a single character qualifies for promotion."""
        name = char.get("name", "unknown")
        tier = char.get("tier", "E")
        appearance_count = char.get("appearance_count", 0)
        importance_score = char.get("importance_score", 0.0)

        if tier in ("S",):
            return None  # S-tier cannot auto-promote further

        for from_tier, to_tier, threshold in self.PROMOTION_THRESHOLDS:
            if tier == from_tier and appearance_count >= threshold:
                # B→A also requires importance threshold
                if from_tier == "B" and importance_score < 0.6:
                    continue
                return {
                    "char_name": name,
                    "old_tier": from_tier,
                    "new_tier": to_tier,
                    "reason": f"出场 {appearance_count} 次，自动晋升 {from_tier}→{to_tier}",
                    "current_chapter": current_chapter,
                }

        return None

    def apply_promotion(self, char: Dict[str, Any],
                        promotion: Dict[str, Any]) -> Dict[str, Any]:
        """Apply a promotion to a character dict (mutates and returns)."""
        char["tier"] = promotion["new_tier"]
        char["_promotion_history"] = char.get("_promotion_history", [])
        char["_promotion_history"].append(promotion)
        return char

    # ================================================================
    # Dormancy
    # ================================================================

    def evaluate_dormancy(self, characters: List[Dict[str, Any]],
                          current_chapter: int) -> List[Dict[str, Any]]:
        """Evaluate dormancy for all characters.

        Returns list of dormancy events.
        """
        events = []
        for char in characters:
            result = self.check_dormancy(char, current_chapter)
            if result:
                events.append(result)
        return events

    def check_dormancy(self, char: Dict[str, Any],
                       current_chapter: int) -> Optional[Dict[str, Any]]:
        """Check if a character should go dormant."""
        name = char.get("name", "unknown")
        status = char.get("status", "active")
        tier = char.get("tier", "E")
        last_appearance = char.get("last_appearance_chapter", 0)

        if status != "active":
            return None
        if tier in ("S", "A"):
            return None  # Core characters never go dormant automatically
        if last_appearance <= 0:
            return None

        chapters_since = current_chapter - last_appearance
        if chapters_since > self.DORMANCY_THRESHOLD:
            return {
                "char_name": name,
                "tier": tier,
                "chapters_since_last_appearance": chapters_since,
                "action": "dormant",
                "reason": f"已 {chapters_since} 章未出场，自动休眠",
                "current_chapter": current_chapter,
            }

        return None

    def apply_dormancy(self, char: Dict[str, Any],
                       event: Dict[str, Any]) -> Dict[str, Any]:
        """Mark a character as dormant."""
        char["status"] = "dormant"
        return char

    # ================================================================
    # Recycling (wake dormant characters instead of creating new NPCs)
    # ================================================================

    def find_reusable(self, characters: List[Dict[str, Any]],
                      role: str, location: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Find an existing dormant/retired character that matches the needed role.

        Priority:
          1. dormant character with matching identity at location
          2. dormant character with matching identity anywhere
          3. retired character with matching identity
          4. None (create new)

        Args:
            characters: list of all character dicts
            role: desired role type (e.g. "店小二", "船夫", "守卫")
            location: optional location filter
        """
        role_lower = role.lower()

        # Pass 1: dormant + identity match + location match
        for char in characters:
            if char.get("status") not in ("dormant",):
                continue
            identity = str(char.get("identity", "")).lower()
            char_location = str(char.get("location", "")).lower()
            if self._text_overlap(role_lower, identity):
                if not location or self._text_overlap(location.lower(), char_location):
                    return char

        # Pass 2: dormant + identity match
        for char in characters:
            if char.get("status") not in ("dormant",):
                continue
            identity = str(char.get("identity", "")).lower()
            if self._text_overlap(role_lower, identity):
                return char

        # Pass 3: retired + identity match
        for char in characters:
            if char.get("status") not in ("retired",):
                continue
            identity = str(char.get("identity", "")).lower()
            if self._text_overlap(role_lower, identity):
                return char

        return None

    def find_reusable_by_tier(self, characters: List[Dict[str, Any]],
                              tier: str = "D", status: str = "dormant") -> List[Dict[str, Any]]:
        """List all reusable characters of a given tier and status."""
        results = []
        for char in characters:
            if char.get("tier") == tier and char.get("status") == status:
                results.append(char)
        return results

    def revive_character(self, char: Dict[str, Any],
                         current_chapter: int) -> Dict[str, Any]:
        """Revive a dormant character for reuse."""
        char["status"] = "active"
        char["last_appearance_chapter"] = current_chapter
        char["appearance_count"] = char.get("appearance_count", 0) + 1
        return char

    # ================================================================
    # Status transitions
    # ================================================================

    def mark_dead(self, char: Dict[str, Any]) -> Dict[str, Any]:
        """Mark a character as dead (narrative event)."""
        char["status"] = "dead"
        char["reusable"] = False
        return char

    def mark_retired(self, char: Dict[str, Any]) -> Dict[str, Any]:
        """Mark a character as retired (left the story)."""
        char["status"] = "retired"
        return char

    def update_appearance(self, char: Dict[str, Any],
                          chapter_number: int) -> Dict[str, Any]:
        """Record a chapter appearance for a character."""
        char["appearance_count"] = char.get("appearance_count", 0) + 1
        first = char.get("first_appearance_chapter", 0)
        if first <= 0:
            char["first_appearance_chapter"] = chapter_number
        char["last_appearance_chapter"] = chapter_number
        if char.get("status") == "dormant":
            char["status"] = "active"
        return char

    # ================================================================
    # Full evaluation (run after each chapter)
    # ================================================================

    def evaluate_all(self, characters: List[Dict[str, Any]],
                     current_chapter: int) -> Dict[str, Any]:
        """Full lifecycle evaluation: promotions + dormancy + stats.

        Returns summary dict with events and counts.
        """
        promotions = self.evaluate_promotions(characters, current_chapter)
        dormancies = self.evaluate_dormancy(characters, current_chapter)

        # Apply promotions
        for promo in promotions:
            for char in characters:
                if char.get("name") == promo["char_name"]:
                    self.apply_promotion(char, promo)
                    break

        # Apply dormancy
        for dorm in dormancies:
            for char in characters:
                if char.get("name") == dorm["char_name"]:
                    self.apply_dormancy(char, dorm)
                    break

        tier_counts = {}
        status_counts = {}
        for char in characters:
            t = char.get("tier", "E")
            tier_counts[t] = tier_counts.get(t, 0) + 1
            s = char.get("status", "active")
            status_counts[s] = status_counts.get(s, 0) + 1

        return {
            "promotions": promotions,
            "dormancies": dormancies,
            "tier_distribution": tier_counts,
            "status_distribution": status_counts,
            "total_characters": len(characters),
            "current_chapter": current_chapter,
        }

    # ================================================================
    # Helpers
    # ================================================================

    @staticmethod
    def _text_overlap(a: str, b: str) -> bool:
        """Check if one text contains the other or shares significant keywords."""
        if not a or not b:
            return False
        if a in b or b in a:
            return True
        for i in range(len(a) - 1):
            if a[i:i + 2] in b:
                return True
        return False
