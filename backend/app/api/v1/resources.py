import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.db.models import Claim, Dataset, Investigation, User
from app.db.session import get_db
from app.security.audit import record_audit_event
from app.workspaces.policies import (
    Permission,
    authorize_resource,
    require_workspace_permission,
)
from app.workspaces.schemas import (
    ClaimResponse,
    DatasetCreateRequest,
    DatasetResponse,
    InvestigationCreateRequest,
    InvestigationResponse,
)

router = APIRouter(tags=["resources"])


def _corr(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


@router.post(
    "/workspaces/{workspace_id}/datasets",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_dataset(
    workspace_id: uuid.UUID,
    payload: DatasetCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    require_workspace_permission(
        db,
        workspace_id,
        current_user.id,
        Permission.DATASET_WRITE,
        correlation_id=_corr(request),
    )
    dataset = Dataset(
        workspace_id=workspace_id,
        name=payload.name.strip(),
        description=payload.description,
        created_by=current_user.id,
    )
    db.add(dataset)
    db.flush()
    record_audit_event(
        db,
        "dataset.created",
        actor_user_id=current_user.id,
        workspace_id=workspace_id,
        resource_type="dataset",
        resource_id=str(dataset.id),
        correlation_id=_corr(request),
    )
    db.commit()
    db.refresh(dataset)
    return DatasetResponse(
        id=dataset.id,
        workspace_id=dataset.workspace_id,
        name=dataset.name,
        description=dataset.description,
        created_by=dataset.created_by,
        created_at=dataset.created_at,
    )


@router.get("/datasets/{dataset_id}", response_model=DatasetResponse)
def get_dataset(
    dataset_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DatasetResponse:
    dataset, _ = authorize_resource(
        db,
        Dataset,
        dataset_id,
        current_user.id,
        Permission.DATASET_READ,
        correlation_id=_corr(request),
    )
    return DatasetResponse(
        id=dataset.id,
        workspace_id=dataset.workspace_id,
        name=dataset.name,
        description=dataset.description,
        created_by=dataset.created_by,
        created_at=dataset.created_at,
    )


@router.post(
    "/workspaces/{workspace_id}/investigations",
    response_model=InvestigationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_investigation(
    workspace_id: uuid.UUID,
    payload: InvestigationCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvestigationResponse:
    require_workspace_permission(
        db,
        workspace_id,
        current_user.id,
        Permission.INVESTIGATION_WRITE,
        correlation_id=_corr(request),
    )
    inv = Investigation(
        workspace_id=workspace_id,
        title=payload.title.strip(),
        description=payload.description,
        status="draft",
        created_by=current_user.id,
    )
    db.add(inv)
    db.flush()
    record_audit_event(
        db,
        "investigation.created",
        actor_user_id=current_user.id,
        workspace_id=workspace_id,
        resource_type="investigation",
        resource_id=str(inv.id),
        correlation_id=_corr(request),
    )
    db.commit()
    db.refresh(inv)
    return InvestigationResponse(
        id=inv.id,
        workspace_id=inv.workspace_id,
        title=inv.title,
        description=inv.description,
        status=inv.status,
        created_by=inv.created_by,
        created_at=inv.created_at,
    )


@router.get("/investigations/{investigation_id}", response_model=InvestigationResponse)
def get_investigation(
    investigation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvestigationResponse:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.INVESTIGATION_READ,
        correlation_id=_corr(request),
    )
    return InvestigationResponse(
        id=inv.id,
        workspace_id=inv.workspace_id,
        title=inv.title,
        description=inv.description,
        status=inv.status,
        created_by=inv.created_by,
        created_at=inv.created_at,
    )


@router.get("/investigations/{investigation_id}/report")
def get_investigation_report(
    investigation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.REPORT_READ,
        correlation_id=_corr(request),
    )
    claims = (
        db.execute(
            select(Claim).where(
                Claim.investigation_id == inv.id,
                Claim.workspace_id == inv.workspace_id,
            )
        )
        .scalars()
        .all()
    )
    return {
        "investigation_id": str(inv.id),
        "workspace_id": str(inv.workspace_id),
        "title": inv.title,
        "status": inv.status,
        "claims_count": len(claims),
    }


@router.get("/claims/{claim_id}", response_model=ClaimResponse)
def get_claim(
    claim_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimResponse:
    claim, _ = authorize_resource(
        db,
        Claim,
        claim_id,
        current_user.id,
        Permission.CLAIM_READ,
        correlation_id=_corr(request),
    )
    return ClaimResponse(
        id=claim.id,
        workspace_id=claim.workspace_id,
        investigation_id=claim.investigation_id,
        claim_text=claim.claim_text,
        claim_type=claim.claim_type,
        review_status=claim.review_status,
        created_at=claim.created_at,
    )
