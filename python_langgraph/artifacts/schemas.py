"""Schema registry for engine artifact payloads."""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


DEFAULT_SCHEMA_VERSION = "1.0"


MigrationFn = Callable[[Dict[str, Any]], Dict[str, Any]]


@dataclass
class ArtifactSchema:
    """Versioned payload contract for one artifact type."""

    artifact_type: str
    version: str = DEFAULT_SCHEMA_VERSION
    required: List[str] = field(default_factory=list)
    description: str = ""

    def to_legacy_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "required": list(self.required),
            "description": self.description,
        }


_SCHEMA_REGISTRY: Dict[str, ArtifactSchema] = {}
_MIGRATIONS: Dict[Tuple[str, str, str], MigrationFn] = {}


def register_artifact_schema(schema: ArtifactSchema) -> ArtifactSchema:
    _SCHEMA_REGISTRY[schema.artifact_type] = schema
    _refresh_legacy_schemas()
    return schema


def get_artifact_schema(artifact_type: str) -> Optional[ArtifactSchema]:
    return _SCHEMA_REGISTRY.get(artifact_type)


def get_artifact_schema_version(artifact_type: str) -> str:
    schema = get_artifact_schema(artifact_type)
    return schema.version if schema else DEFAULT_SCHEMA_VERSION


def register_artifact_migration(
    artifact_type: str,
    from_version: str,
    to_version: str,
    migration: MigrationFn,
) -> None:
    _MIGRATIONS[(artifact_type, from_version, to_version)] = migration


def migrate_artifact(artifact: Dict[str, Any]) -> Dict[str, Any]:
    """Return an artifact migrated to the current schema when a direct path exists."""
    if not isinstance(artifact, dict):
        return artifact
    artifact_type = str(artifact.get("artifact_type", ""))
    schema = get_artifact_schema(artifact_type)
    if not schema:
        return artifact
    current_version = str(artifact.get("schema_version") or DEFAULT_SCHEMA_VERSION)
    target_version = schema.version
    if current_version == target_version:
        return artifact
    migration = _MIGRATIONS.get((artifact_type, current_version, target_version))
    if not migration:
        return artifact
    migrated = dict(artifact)
    payload = migrated.get("payload")
    migrated["payload"] = migration(dict(payload or {}))
    migrated["schema_version"] = target_version
    migrated["producer_version"] = target_version
    migrated["migrated_from_schema_version"] = current_version
    return migrated


def _refresh_legacy_schemas() -> None:
    ARTIFACT_SCHEMAS.clear()
    ARTIFACT_SCHEMAS.update({
        key: schema.to_legacy_dict()
        for key, schema in _SCHEMA_REGISTRY.items()
    })


ARTIFACT_SCHEMAS: Dict[str, Dict[str, Any]] = {}


for _schema in (
    ArtifactSchema("chapter_preparation", required=["chapter_id"]),
    ArtifactSchema("chapter_planning", required=["scene_count"]),
    ArtifactSchema("chapter_context", required=["optimized_context_type"]),
    ArtifactSchema("chapter_writing", required=["content_chars"]),
    ArtifactSchema("chapter_postprocess", required=["success", "steps"]),
    ArtifactSchema("chapter_pipeline_error", required=["failed_stage", "error_type", "error"]),
    ArtifactSchema("pipeline_issues", required=["issue_count", "issues"]),
    ArtifactSchema("pipeline_metrics", required=["stage_count", "stages", "total_duration_ms"]),
    ArtifactSchema("pipeline_summary", required=["success", "stage_count", "issue_count", "artifacts"]),
    ArtifactSchema("memory_router", required=["query", "chapter"]),
    ArtifactSchema("genre_profile"),
    ArtifactSchema("chapter_goal", required=["content"]),
    ArtifactSchema("story_graph", required=["content"]),
    ArtifactSchema("character_mind", required=["content"]),
    ArtifactSchema("world_snapshot", required=["content"]),
    ArtifactSchema("scene_plan", required=["scene_count"]),
    ArtifactSchema("dialogue_plan", required=["plans"]),
    ArtifactSchema("optimized_context", required=["layers"]),
    ArtifactSchema("narrative_check", required=["score", "passed"]),
    ArtifactSchema("chapter_quality", required=["chapter_id", "score", "grade"]),
    ArtifactSchema("critic_score"),
    ArtifactSchema("analytics"),
    ArtifactSchema("character_destiny", required=["destinies"]),
    ArtifactSchema("relationship_evolution", required=["results"]),
    ArtifactSchema("planning_bundle", required=["scene_count"]),
    ArtifactSchema("postprocess_bundle", required=["event_count", "fact_count"]),
    ArtifactSchema("canon_context", required=["canon_plan"]),
    ArtifactSchema("canon_health", required=["chapter_id", "phase", "health"]),
    ArtifactSchema("canon_postprocess", required=["chapter_id", "update", "validation"]),
):
    register_artifact_schema(_schema)
