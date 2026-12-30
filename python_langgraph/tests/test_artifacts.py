#!/usr/bin/env python3
"""Tests for versioned engine artifact helpers."""

import unittest

from python_langgraph.artifacts import (
    ArtifactSchema,
    create_artifact,
    get_artifact_schema,
    get_artifact_schema_version,
    migrate_artifact,
    register_artifact_migration,
    register_artifact_schema,
    validate_artifact,
)


class ArtifactSchemaTest(unittest.TestCase):
    def test_create_artifact_envelope(self):
        artifact = create_artifact(
            "chapter_postprocess",
            {"success": True, "steps": []},
            producer="test",
            stage="chapter_postprocess",
        )

        self.assertEqual(artifact["schema_version"], "1.0")
        self.assertEqual(artifact["artifact_type"], "chapter_postprocess")
        self.assertEqual(artifact["producer"], "test")
        self.assertEqual(artifact["stage"], "chapter_postprocess")
        self.assertEqual(artifact["payload"], {"success": True, "steps": []})
        self.assertEqual(validate_artifact(artifact), [])

    def test_validate_required_fields(self):
        artifact = create_artifact("chapter_pipeline_error", {"failed_stage": "writing"})

        errors = validate_artifact(artifact)

        self.assertIn("missing payload.error_type", errors)
        self.assertIn("missing payload.error", errors)

    def test_schema_registry_exposes_artifact_versions(self):
        schema = get_artifact_schema("canon_postprocess")

        self.assertIsNotNone(schema)
        self.assertEqual(schema.version, "1.0")
        self.assertEqual(get_artifact_schema_version("canon_context"), "1.0")
        self.assertIn("update", schema.required)

    def test_pipeline_issues_artifact_schema(self):
        artifact = create_artifact(
            "pipeline_issues",
            {
                "issue_count": 1,
                "by_severity": {"warning": 1},
                "issues": [
                    {
                        "stage": "chapter_postprocess",
                        "code": "analytics_failed",
                        "message": "boom",
                        "severity": "warning",
                        "details": {},
                    }
                ],
            },
        )

        self.assertEqual(validate_artifact(artifact), [])

    def test_pipeline_metrics_artifact_schema(self):
        artifact = create_artifact(
            "pipeline_metrics",
            {
                "stage_count": 1,
                "success_count": 1,
                "failure_count": 0,
                "total_duration_ms": 12.3,
                "slowest_stage": "chapter_writing",
                "slowest_duration_ms": 12.3,
                "stages": [
                    {"stage": "chapter_writing", "success": True, "duration_ms": 12.3}
                ],
            },
        )

        self.assertEqual(validate_artifact(artifact), [])

    def test_pipeline_summary_artifact_schema(self):
        artifact = create_artifact(
            "pipeline_summary",
            {
                "success": True,
                "chapter_id": 1,
                "generation_mode": "fast",
                "stage_count": 5,
                "total_duration_ms": 100.0,
                "slowest_stage": "chapter_writing",
                "slowest_duration_ms": 80.0,
                "issue_count": 0,
                "issues_by_severity": {},
                "artifact_count": 2,
                "artifacts": ["chapter_writing", "pipeline_metrics"],
            },
        )

        self.assertEqual(validate_artifact(artifact), [])

    def test_create_artifact_uses_registered_schema_version(self):
        register_artifact_schema(
            ArtifactSchema("unit_test_custom_artifact", version="2.0", required=["value"])
        )

        artifact = create_artifact("unit_test_custom_artifact", {"value": 7})

        self.assertEqual(artifact["schema_version"], "2.0")
        self.assertEqual(validate_artifact(artifact), [])

    def test_validate_reports_unsupported_schema_version(self):
        register_artifact_schema(
            ArtifactSchema("unit_test_versioned_artifact", version="2.0", required=["value"])
        )
        artifact = create_artifact(
            "unit_test_versioned_artifact",
            {"value": 7},
            schema_version="1.0",
        )

        errors = validate_artifact(artifact)

        self.assertIn("unsupported schema_version 1.0 for unit_test_versioned_artifact; expected 2.0", errors)

    def test_migrate_artifact_updates_payload_and_version(self):
        register_artifact_schema(
            ArtifactSchema("unit_test_migrated_artifact", version="2.0", required=["new_value"])
        )
        register_artifact_migration(
            "unit_test_migrated_artifact",
            "1.0",
            "2.0",
            lambda payload: {"new_value": payload.get("old_value", 0)},
        )
        old = create_artifact(
            "unit_test_migrated_artifact",
            {"old_value": 9},
            schema_version="1.0",
        )

        migrated = migrate_artifact(old)

        self.assertEqual(migrated["schema_version"], "2.0")
        self.assertEqual(migrated["migrated_from_schema_version"], "1.0")
        self.assertEqual(migrated["payload"], {"new_value": 9})
        self.assertEqual(validate_artifact(old), [])

    def test_canon_artifacts_have_schema_validation(self):
        valid = create_artifact(
            "canon_context",
            {"canon_plan": {}, "writer_context": "", "planner_context": ""},
        )
        health = create_artifact(
            "canon_health",
            {
                "chapter_id": 1,
                "phase": "pre_write",
                "health": {"issues": [], "debt": {"debt_score": 0}},
            },
        )
        invalid = create_artifact("canon_postprocess", {"chapter_id": 1, "update": {}})

        self.assertEqual(validate_artifact(valid), [])
        self.assertEqual(validate_artifact(health), [])
        self.assertIn("missing payload.validation", validate_artifact(invalid))


if __name__ == "__main__":
    unittest.main()
