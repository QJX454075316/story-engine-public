"""
UnifiedCharacterState — backward compatibility re-export.
Content moved to character_state.py for Story Engine v6 consolidation.
"""

from .character_state import (
    UnifiedCharacterState,
    StateManager,
    PhysicalState,
    EmotionalVector,
    MentalState,
    SocialState,
    GoalSnapshot,
)

__all__ = [
    "UnifiedCharacterState",
    "StateManager",
    "PhysicalState",
    "EmotionalVector",
    "MentalState",
    "SocialState",
    "GoalSnapshot",
]

