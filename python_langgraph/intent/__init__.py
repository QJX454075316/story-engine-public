"""intent subpackage — user message → writing-intent routing.

Modules and their responsibilities:
- intent_router: single-intent classification (IntentRouter/IntentResult/IntentDomain)
  plus multi-intent ordering & conflict resolution (IntentConflictResolver/IntentPlan).
  OPT-06 merged the former intent_orchestrator.py into this module.
- context_aware_router: routes based on current project state (kept separate — reads
  project state before routing, a distinct responsibility).
- goal_analyzer / project_state_analyzer / intent_decision: supporting analysis and
  decision value types.
- goal_runner: backward-compat shim (production code must not import it; see
  tests/test_goal_runner.py and tests/test_agent_os.py).
"""

from .context_aware_router import *  # noqa: F401, F403
from .capability_registry import *  # noqa: F401, F403
from .conversation_state import *  # noqa: F401, F403
from .decision_packet import *  # noqa: F401, F403
from .goal_analyzer import *  # noqa: F401, F403
from .intent_router import *  # noqa: F401, F403
from .project_state_analyzer import *  # noqa: F401, F403
from .semantic_frame import *  # noqa: F401, F403
