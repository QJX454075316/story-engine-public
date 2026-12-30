"""Lightweight artifact validators."""

from typing import Any, Dict, List

from .factory import ArtifactFactory
from .schemas import get_artifact_schema, migrate_artifact


def validate_artifact(artifact: Dict[str, Any]) -> List[str]:
    """Return validation errors. Empty list means valid enough to persist."""
    errors: List[str] = []
    if not ArtifactFactory.is_enveloped(artifact):
        return ["artifact is not enveloped"]

    artifact = migrate_artifact(artifact)
    artifact_type = artifact.get("artifact_type", "")
    payload = artifact.get("payload")
    if not isinstance(payload, dict):
        errors.append("payload must be a dict")
        return errors

    schema = get_artifact_schema(artifact_type)
    if not schema:
        return errors

    if artifact.get("schema_version") != schema.version:
        errors.append(
            f"unsupported schema_version {artifact.get('schema_version')} "
            f"for {artifact_type}; expected {schema.version}"
        )

    for field in schema.required:
        if field not in payload:
            errors.append(f"missing payload.{field}")
    return errors
