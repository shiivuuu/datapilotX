import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.config.settings import Settings, get_settings
from app.db.models import Dataset, DatasetVersion, User
from app.db.session import get_db
from app.ingestion.schemas import (
    DatasetProfileResponse,
    DatasetVersionResponse,
    UploadCompleteResponse,
    UploadInitiateRequest,
    UploadInitiateResponse,
)
from app.ingestion.service import (
    get_workspace_storage_usage,
    process_dataset_version,
    process_dataset_version_task,
)
from app.ingestion.storage import (
    LocalObjectStorage,
    UploadTokenError,
    build_quarantine_key,
    create_upload_token,
    verify_upload_token,
)
from app.security.audit import record_audit_event
from app.workspaces.policies import (
    Permission,
    authorize_resource,
    require_workspace_permission,
)
from app.workspaces.schemas import DatasetResponse

router = APIRouter(tags=["datasets"])


def _corr(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


def _to_version_response(v: DatasetVersion) -> DatasetVersionResponse:
    return DatasetVersionResponse(
        id=v.id,
        workspace_id=v.workspace_id,
        dataset_id=v.dataset_id,
        version_number=v.version_number,
        status=v.status,
        format=v.format,
        content_sha256=v.content_sha256,
        byte_size=v.byte_size,
        row_count=v.row_count,
        column_count=v.column_count,
        created_at=v.created_at,
    )


@router.get("/workspaces/{workspace_id}/datasets", response_model=list[DatasetResponse])
def list_workspace_datasets(
    workspace_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DatasetResponse]:
    require_workspace_permission(
        db, workspace_id, current_user.id, Permission.DATASET_READ, correlation_id=_corr(request)
    )
    rows = (
        db.execute(
            select(Dataset)
            .where(Dataset.workspace_id == workspace_id)
            .order_by(Dataset.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [
        DatasetResponse(
            id=d.id,
            workspace_id=d.workspace_id,
            name=d.name,
            description=d.description,
            created_by=d.created_by,
            created_at=d.created_at,
        )
        for d in rows
    ]


@router.post(
    "/workspaces/{workspace_id}/datasets/{dataset_id}/uploads/initiate",
    response_model=UploadInitiateResponse,
    status_code=status.HTTP_201_CREATED,
)
def initiate_dataset_upload(
    workspace_id: uuid.UUID,
    dataset_id: uuid.UUID,
    payload: UploadInitiateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UploadInitiateResponse:
    require_workspace_permission(
        db, workspace_id, current_user.id, Permission.DATASET_WRITE, correlation_id=_corr(request)
    )
    dataset = db.execute(
        select(Dataset).where(Dataset.id == dataset_id, Dataset.workspace_id == workspace_id)
    ).scalar_one_or_none()
    if dataset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found.")

    if payload.expected_bytes > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum upload limit of {settings.max_upload_bytes} bytes.",
        )

    current_usage = get_workspace_storage_usage(db, workspace_id)
    if current_usage + payload.expected_bytes > settings.workspace_storage_quota_bytes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace storage quota exceeded.",
        )

    max_ver = db.execute(
        select(func.coalesce(func.max(DatasetVersion.version_number), 0)).where(
            DatasetVersion.dataset_id == dataset.id
        )
    ).scalar_one()
    next_version = int(max_ver or 0) + 1
    version_id = uuid.uuid4()
    quarantine_key = build_quarantine_key(workspace_id, version_id)

    version = DatasetVersion(
        id=version_id,
        workspace_id=workspace_id,
        dataset_id=dataset.id,
        version_number=next_version,
        status="pending_upload",
        format=payload.format,
        object_key=quarantine_key,
        created_by=current_user.id,
    )
    db.add(version)

    upload_token, expires_at = create_upload_token(
        version_id=version_id,
        workspace_id=workspace_id,
        expected_format=payload.format,
        max_bytes=settings.max_upload_bytes,
        settings=settings,
    )

    record_audit_event(
        db,
        "dataset_upload.initiated",
        actor_user_id=current_user.id,
        workspace_id=workspace_id,
        resource_type="dataset_version",
        resource_id=str(version_id),
        correlation_id=_corr(request),
        metadata={"format": payload.format, "expected_bytes": payload.expected_bytes},
    )
    db.commit()

    return UploadInitiateResponse(
        dataset_id=dataset.id,
        version_id=version_id,
        version_number=next_version,
        status=version.status,
        upload_url=f"{settings.api_v1_prefix}/uploads/{upload_token}",
        upload_token=upload_token,
        expires_at=expires_at,
        max_bytes=settings.max_upload_bytes,
    )


@router.put("/uploads/{upload_token}", status_code=status.HTTP_200_OK)
async def upload_to_quarantine(
    upload_token: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    try:
        token_data = verify_upload_token(upload_token, settings)
        version_id = uuid.UUID(str(token_data["version_id"]))
        workspace_id = uuid.UUID(str(token_data["workspace_id"]))
        max_bytes = int(token_data["max_bytes"])
    except (UploadTokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired upload permission.",
        ) from exc

    version = db.execute(
        select(DatasetVersion).where(
            DatasetVersion.id == version_id,
            DatasetVersion.workspace_id == workspace_id,
        )
    ).scalar_one_or_none()
    if version is None or version.status != "pending_upload":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload permission has already been used or is invalid.",
        )

    raw_bytes = await request.body()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Empty upload body.")
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds permitted byte limit.",
        )

    storage = LocalObjectStorage(settings.storage_local_root)
    storage.put_bytes(version.object_key, raw_bytes)
    version.status = "uploaded"
    version.byte_size = len(raw_bytes)
    db.commit()
    return {"version_id": str(version.id), "status": version.status}


@router.post(
    "/dataset-versions/{version_id}/complete",
    response_model=UploadCompleteResponse,
)
def complete_dataset_upload(
    version_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> UploadCompleteResponse:
    version, _ = authorize_resource(
        db,
        DatasetVersion,
        version_id,
        current_user.id,
        Permission.DATASET_WRITE,
        correlation_id=_corr(request),
    )
    if version.status != "uploaded":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Dataset version is in state '{version.status}', expected 'uploaded'.",
        )

    storage = LocalObjectStorage(settings.storage_local_root)
    if not storage.exists(version.object_key):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Quarantined upload payload not found.",
        )

    version.status = "processing"
    db.commit()

    if settings.ingestion_inline_fallback:
        version = process_dataset_version(
            db, version.id, settings, correlation_id=_corr(request)
        )
    else:
        process_dataset_version_task.delay(str(version.id), _corr(request))

    return UploadCompleteResponse(
        version_id=version.id,
        status=version.status,
        content_sha256=version.content_sha256,
        row_count=version.row_count,
        column_count=version.column_count,
    )


@router.get("/dataset-versions/{version_id}", response_model=DatasetVersionResponse)
def get_dataset_version(
    version_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetVersionResponse:
    version, _ = authorize_resource(
        db,
        DatasetVersion,
        version_id,
        current_user.id,
        Permission.DATASET_READ,
        correlation_id=_corr(request),
    )
    return _to_version_response(version)


@router.get("/dataset-versions/{version_id}/profile", response_model=DatasetProfileResponse)
def get_dataset_version_profile(
    version_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetProfileResponse:
    version, _ = authorize_resource(
        db,
        DatasetVersion,
        version_id,
        current_user.id,
        Permission.DATASET_READ,
        correlation_id=_corr(request),
    )
    return DatasetProfileResponse(
        version_id=version.id,
        dataset_id=version.dataset_id,
        workspace_id=version.workspace_id,
        status=version.status,
        content_sha256=version.content_sha256,
        profile_summary=version.profile_summary,
    )
