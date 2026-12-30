"""Semantic and asset-level verification for Agent OS."""

from __future__ import annotations

from .models import GoalRequest, VerificationIssue, VerificationResult
from .state_snapshot import ProjectStateSnapshot


class SemanticVerifier:
    """Verify that execution respected the user's goal constraints."""

    FORBIDDEN_ASSET_MAP = {
        "modify_public_worldview": ("worldviews", "worldviews.json"),
        "regenerate_characters": ("characters", "characters.json"),
    }

    def verify(
        self,
        request: GoalRequest,
        before: ProjectStateSnapshot,
        after: ProjectStateSnapshot,
    ) -> VerificationResult:
        issues = []
        changed = set(before.changed_assets(after))

        for action in request.forbidden_actions:
            mapped = self.FORBIDDEN_ASSET_MAP.get(action)
            if not mapped:
                continue
            asset_key, filename = mapped
            if asset_key in changed:
                issues.append(VerificationIssue(
                    code="forbidden_asset_changed",
                    asset=asset_key,
                    message=f"禁止修改的资产发生变化：{filename}",
                ))

        if "canon_os" in request.target_assets and not after.has_canon_os:
            issues.append(VerificationIssue(
                code="target_asset_not_updated",
                asset="canon_os",
                message="目标要求更新隐藏设定，但 canon_os.json 仍为空",
            ))

        if issues:
            return VerificationResult(status="failed", issues=issues)
        return VerificationResult(status="passed", issues=[])
