import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.claims.schemas import (
    ClaimDetailResponse,
    ClaimReviewRequest,
    ExtractionResultResponse,
    ManualClaimCreateRequest,
    ReportExtractRequest,
)
from app.claims.service import (
    create_manual_claim,
    ensure_claims_ready_for_verification,
    extract_and_persist_report,
    review_claim,
)
from app.config.settings import Settings, get_settings
from app.db.models import Claim, Investigation, User
from app.db.session import get_db
from app.workspaces.policies import Permission, authorize_resource

router = APIRouter(tags=["claims"])


def _corr(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


def _to_claim_detail(c: Claim) -> ClaimDetailResponse:
    return ClaimDetailResponse(
        id=c.id,
        workspace_id=c.workspace_id,
        investigation_id=c.investigation_id,
        parent_claim_id=c.parent_claim_id,
        claim_text=c.claim_text,
        claim_type=c.claim_type,
        source_span=c.source_span,
        extracted_fields=c.extracted_fields,
        required_evidence=c.required_evidence,
        review_status=c.review_status,
        is_ambiguous=c.is_ambiguous,
        ambiguity_notes=c.ambiguity_notes,
        created_at=c.created_at,
    )


@router.post(
    "/investigations/{investigation_id}/reports/extract",
    response_model=ExtractionResultResponse,
    status_code=status.HTTP_201_CREATED,
)
def extract_report_claims(
    investigation_id: uuid.UUID,
    payload: ReportExtractRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExtractionResultResponse:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.CLAIM_WRITE,
        correlation_id=_corr(request),
    )
    artifact, claims, warnings = extract_and_persist_report(
        db,
        investigation=inv,
        user_id=current_user.id,
        report_text=payload.report_text,
        source_format=payload.source_format,
        settings=settings,
        correlation_id=_corr(request),
    )
    return ExtractionResultResponse(
        artifact_id=artifact.id,
        investigation_id=inv.id,
        claims=[_to_claim_detail(c) for c in claims],
        warnings=warnings,
    )


@router.get(
    "/investigations/{investigation_id}/claims",
    response_model=list[ClaimDetailResponse],
)
def list_investigation_claims(
    investigation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ClaimDetailResponse]:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.CLAIM_READ,
        correlation_id=_corr(request),
    )
    rows = (
        db.execute(
            select(Claim)
            .where(Claim.investigation_id == inv.id, Claim.workspace_id == inv.workspace_id)
            .order_by(Claim.created_at.asc())
        )
        .scalars()
        .all()
    )
    return [_to_claim_detail(c) for c in rows]


@router.post(
    "/investigations/{investigation_id}/claims",
    response_model=ClaimDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_manual_claim(
    investigation_id: uuid.UUID,
    payload: ManualClaimCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimDetailResponse:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.CLAIM_WRITE,
        correlation_id=_corr(request),
    )
    claim = create_manual_claim(
        db,
        investigation=inv,
        user_id=current_user.id,
        payload=payload,
        correlation_id=_corr(request),
    )
    return _to_claim_detail(claim)


@router.patch("/claims/{claim_id}/review", response_model=ClaimDetailResponse)
def review_claim_endpoint(
    claim_id: uuid.UUID,
    payload: ClaimReviewRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimDetailResponse:
    claim, _ = authorize_resource(
        db,
        Claim,
        claim_id,
        current_user.id,
        Permission.CLAIM_WRITE,
        correlation_id=_corr(request),
    )
    updated = review_claim(
        db,
        claim=claim,
        user_id=current_user.id,
        payload=payload,
        correlation_id=_corr(request),
    )
    return _to_claim_detail(updated)


@router.get("/investigations/{investigation_id}/claims/readiness")
def check_claims_readiness(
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
        Permission.CLAIM_READ,
        correlation_id=_corr(request),
    )
    accepted = ensure_claims_ready_for_verification(db, inv.id)
    return {"ready": True, "accepted_claims_count": len(accepted)}
