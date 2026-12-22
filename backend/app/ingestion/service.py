import json
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config.logging import get_logger
from app.config.settings import Settings, get_settings
from app.db.models import DatasetVersion
from app.db.session import SessionLocal
from app.ingestion.profiler import parse_and_profile
from app.ingestion.storage import (
    LocalObjectStorage,
    build_artifact_key,
)
from app.ingestion.validator import IngestionValidationError, validate_raw_upload
from app.security.audit import record_audit_event
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


def get_workspace_storage_usage(db: Session, workspace_id: uuid.UUID) -> int:
    total = db.execute(
        select(func.coalesce(func.sum(DatasetVersion.byte_size), 0)).where(
            DatasetVersion.workspace_id == workspace_id
        )
    ).scalar_one()
    return int(total or 0)


def process_dataset_version(
    db: Session,
    version_id: uuid.UUID,
    settings: Settings,
    *,
    correlation_id: str | None = None,
) -> DatasetVersion:
    """Validate, hash, parse, normalize, and profile a quarantined dataset upload."""
    version = db.execute(
        select(DatasetVersion).where(DatasetVersion.id == version_id)
    ).scalar_one_or_none()
    if version is None:
        raise ValueError(f"DatasetVersion {version_id} not found.")

    storage = LocalObjectStorage(settings.storage_local_root)
    quarantine_key = version.object_key

    try:
        raw_bytes = storage.get_bytes(quarantine_key)
        sha256 = validate_raw_upload(raw_bytes, version.format, settings)
        normalized_rows, profile = parse_and_profile(raw_bytes, version.format, settings)

        artifact_key = build_artifact_key(version.workspace_id, version.id)
        artifact_payload = json.dumps(normalized_rows, default=str).encode("utf-8")
        storage.put_bytes(artifact_key, artifact_payload)

        version.object_key = artifact_key
        version.content_sha256 = sha256
        version.byte_size = len(raw_bytes)
        version.row_count = int(profile["row_count"])
        version.column_count = int(profile["column_count"])
        version.profile_summary = profile
        version.status = "profiled"

        record_audit_event(
            db,
            "dataset_version.profiled",
            actor_user_id=version.created_by,
            workspace_id=version.workspace_id,
            resource_type="dataset_version",
            resource_id=str(version.id),
            correlation_id=correlation_id,
            metadata={"sha256": sha256, "row_count": version.row_count},
        )
    except IngestionValidationError as exc:
        logger.warning(
            "dataset_ingestion_rejected",
            version_id=str(version.id),
            code=exc.code,
        )
        version.status = "failed"
        version.profile_summary = {"error": {"code": exc.code, "message": exc.message}}
        record_audit_event(
            db,
            "dataset_version.failed",
            actor_user_id=version.created_by,
            workspace_id=version.workspace_id,
            resource_type="dataset_version",
            resource_id=str(version.id),
            correlation_id=correlation_id,
            metadata={"error_code": exc.code},
        )
    except Exception as exc:
        logger.exception("dataset_ingestion_unexpected_error", version_id=str(version.id))
        version.status = "failed"
        version.profile_summary = {
            "error": {
                "code": "PROCESSING_ERROR",
                "message": "Dataset processing failed safely.",
            }
        }
        record_audit_event(
            db,
            "dataset_version.failed",
            actor_user_id=version.created_by,
            workspace_id=version.workspace_id,
            resource_type="dataset_version",
            resource_id=str(version.id),
            correlation_id=correlation_id,
            metadata={"error_code": "PROCESSING_ERROR", "detail_type": type(exc).__name__},
        )
    finally:
        storage.delete(quarantine_key)

    db.commit()
    db.refresh(version)
    return version


@celery_app.task(name="datapilotx.process_dataset_version")  # type: ignore[misc]
def process_dataset_version_task(version_id_str: str, correlation_id: str | None = None) -> str:
    """Celery worker entrypoint for isolated dataset parsing and profiling."""
    settings = get_settings()
    db = SessionLocal()
    try:
        version = process_dataset_version(
            db, uuid.UUID(version_id_str), settings, correlation_id=correlation_id
        )
        return version.status
    finally:
        db.close()
