import hashlib
import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.claims.extractor import (
    _classify_claim,
    _extract_fields_and_evidence,
    extract_claims_from_text,
)
from app.claims.schemas import (
    ClaimReviewRequest,
    ExtractedClaimCandidate,
    ExtractionWarning,
    ManualClaimCreateRequest,
)
from app.config.settings import Settings
from app.db.models import AnalysisArtifact, Claim, Investigation
from app.ingestion.storage import LocalObjectStorage
from app.security.audit import record_audit_event


def _persist_candidate(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    investigation_id: uuid.UUID,
    candidate: ExtractedClaimCandidate,
    parent_claim_id: uuid.UUID | None = None,
) -> list[Claim]:
    created: list[Claim] = []
    claim = Claim(
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        parent_claim_id=parent_claim_id,
        claim_text=candidate.claim_text,
        claim_type=candidate.claim_type.value,
        source_span=candidate.source_span.model_dump(),
        extracted_fields=candidate.extracted_fields.model_dump(),
        required_evidence={"items": candidate.required_evidence},
        review_status="pending",
        is_ambiguous=candidate.is_ambiguous,
        ambiguity_notes=candidate.ambiguity_notes,
    )
    db.add(claim)
    db.flush()
    created.append(claim)

    for child in candidate.children:
        created.extend(
            _persist_candidate(
                db,
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                candidate=child,
                parent_claim_id=claim.id,
            )
        )
    return created


def extract_and_persist_report(
    db: Session,
    *,
    investigation: Investigation,
    user_id: uuid.UUID,
    report_text: str,
    source_format: str,
    settings: Settings,
    correlation_id: str | None = None,
) -> tuple[AnalysisArtifact, list[Claim], list[ExtractionWarning]]:
    raw_bytes = report_text.encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()
    artifact_id = uuid.uuid4()
    object_key = f"artifacts/{investigation.workspace_id}/reports/{artifact_id}.txt"

    storage = LocalObjectStorage(settings.storage_local_root)
    storage.put_bytes(object_key, raw_bytes)

    artifact = AnalysisArtifact(
        id=artifact_id,
        workspace_id=investigation.workspace_id,
        investigation_id=investigation.id,
        artifact_type="ai_report",
        source_format=source_format,
        object_key=object_key,
        content_sha256=digest,
        extracted_text_hash=digest,
        created_by=user_id,
    )
    db.add(artifact)
    db.flush()

    candidates, warnings = extract_claims_from_text(report_text)
    persisted_claims: list[Claim] = []
    for cand in candidates:
        persisted_claims.extend(
            _persist_candidate(
                db,
                workspace_id=investigation.workspace_id,
                investigation_id=investigation.id,
                candidate=cand,
            )
        )

    record_audit_event(
        db,
        "claims.extracted",
        actor_user_id=user_id,
        workspace_id=investigation.workspace_id,
        resource_type="investigation",
        resource_id=str(investigation.id),
        correlation_id=correlation_id,
        metadata={
            "artifact_id": str(artifact.id),
            "claims_count": len(persisted_claims),
            "warnings_count": len(warnings),
        },
    )
    db.commit()
    for c in persisted_claims:
        db.refresh(c)
    return artifact, persisted_claims, warnings


def create_manual_claim(
    db: Session,
    *,
    investigation: Investigation,
    user_id: uuid.UUID,
    payload: ManualClaimCreateRequest,
    correlation_id: str | None = None,
) -> Claim:
    claim_type = payload.claim_type or _classify_claim(payload.claim_text)
    fields, req_ev, detected_amb, detected_notes = _extract_fields_and_evidence(
        payload.claim_text, claim_type
    )
    is_ambiguous = payload.is_ambiguous or detected_amb
    notes = payload.ambiguity_notes or detected_notes

    claim = Claim(
        workspace_id=investigation.workspace_id,
        investigation_id=investigation.id,
        parent_claim_id=None,
        claim_text=payload.claim_text.strip(),
        claim_type=claim_type.value,
        source_span={"manual": True, "excerpt": payload.claim_text.strip()},
        extracted_fields=fields.model_dump(),
        required_evidence={"items": req_ev},
        review_status="accepted" if not is_ambiguous else "pending",
        is_ambiguous=is_ambiguous,
        ambiguity_notes=notes,
    )
    db.add(claim)
    db.flush()
    record_audit_event(
        db,
        "claim.manual_created",
        actor_user_id=user_id,
        workspace_id=investigation.workspace_id,
        resource_type="claim",
        resource_id=str(claim.id),
        correlation_id=correlation_id,
    )
    db.commit()
    db.refresh(claim)
    return claim


def review_claim(
    db: Session,
    *,
    claim: Claim,
    user_id: uuid.UUID,
    payload: ClaimReviewRequest,
    correlation_id: str | None = None,
) -> Claim:
    if payload.claim_text is not None:
        claim.claim_text = payload.claim_text.strip()
    if payload.claim_type is not None:
        claim.claim_type = payload.claim_type.value
    if payload.extracted_fields is not None:
        merged = dict(claim.extracted_fields or {})
        merged.update(payload.extracted_fields)
        claim.extracted_fields = merged
    if payload.ambiguity_notes is not None:
        claim.ambiguity_notes = payload.ambiguity_notes

    if payload.confirm_ambiguity_resolved:
        claim.is_ambiguous = False
    elif payload.is_ambiguous is not None:
        claim.is_ambiguous = payload.is_ambiguous

    claim.review_status = payload.review_status

    record_audit_event(
        db,
        "claim.reviewed",
        actor_user_id=user_id,
        workspace_id=claim.workspace_id,
        resource_type="claim",
        resource_id=str(claim.id),
        correlation_id=correlation_id,
        metadata={
            "review_status": claim.review_status,
            "is_ambiguous": claim.is_ambiguous,
        },
    )
    db.commit()
    db.refresh(claim)
    return claim


def ensure_claims_ready_for_verification(db: Session, investigation_id: uuid.UUID) -> list[Claim]:
    """Ensure accepted claims exist and no accepted claim has unresolved ambiguity."""
    claims = (
        db.execute(select(Claim).where(Claim.investigation_id == investigation_id))
        .scalars()
        .all()
    )
    accepted = [c for c in claims if c.review_status == "accepted"]
    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="At least one accepted claim is required before starting verification.",
        )
    ambiguous = [c for c in accepted if c.is_ambiguous]
    if ambiguous:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{len(ambiguous)} accepted claim(s) are marked ambiguous and require user "
                "confirmation before verification."
            ),
        )
    return accepted
