"""Factory for versioned engine artifacts."""

from datetime import datetime
from typing import Any, Dict, Optional

from .schemas import get_artifact_schema_version


class ArtifactFactory:
    """Build versioned artifact envelopes."""

    @staticmethod
    def create(
        artifact_type: str,
        payload: Dict[str, Any],
        producer: str = "",
        stage: str = "",
        schema_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        if ArtifactFactory.is_enveloped(payload):
            return payload
        version = schema_version or get_artifact_schema_version(artifact_type)
        return {
            "schema_version": version,
            "artifact_type": artifact_type,
            "producer": producer or "",
            "producer_version": version,
            "stage": stage or "",
            "created_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "payload": payload or {},
        }

    @staticmethod
    def is_enveloped(data: Any) -> bool:
        return (
            isinstance(data, dict)
            and "schema_version" in data
            and "artifact_type" in data
            and "payload" in data
        )


def create_artifact(
    artifact_type: str,
    payload: Dict[str, Any],
    producer: str = "",
    stage: str = "",
    schema_version: Optional[str] = None,
) -> Dict[str, Any]:
    return ArtifactFactory.create(
        artifact_type=artifact_type,
        payload=payload,
        producer=producer,
        stage=stage,
        schema_version=schema_version,
    )
