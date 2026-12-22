import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.config.settings import Settings, get_settings
from app.db.models import (
    Decision,
    EvidenceEdge,
    EvidenceNode,
    Investigation,
    User,
    VerificationCheck,
    VerificationRun,
)
from app.db.session import get_db
from app.verification.schemas import (
    DecisionResponse,
    EvidenceEdgeResponse,
    EvidenceGraphResponse,
    EvidenceNodeResponse,
    VerificationCheckResponse,
    VerificationRunResponse,
    VerifyInvestigationRequest,
)
from app.verification.service import run_verification_for_investigation
from app.workspaces.policies import Permission, authorize_resource

router = APIRouter(tags=["verification"])


def _corr(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None)


def _to_run_response(
    run: VerificationRun,
    checks: list[VerificationCheck],
    decisions: list[Decision],
) -> VerificationRunResponse:
    return VerificationRunResponse(
        id=run.id,
        workspace_id=run.workspace_id,
        investigation_id=run.investigation_id,
        dataset_version_id=run.dataset_version_id,
        status=run.status,
        engine_version=run.engine_version,
        started_at=run.started_at,
        completed_at=run.completed_at,
        checks=[
            VerificationCheckResponse(
                id=c.id,
                claim_id=c.claim_id,
                module_name=c.module_name,
                check_name=c.check_name,
                status=c.status,
                expected_value=c.expected_value,
                actual_value=c.actual_value,
                tolerance=c.tolerance,
                details=c.details,
            )
            for c in checks
        ],
        decisions=[
            DecisionResponse(
                id=d.id,
                verification_run_id=d.verification_run_id,
                claim_id=d.claim_id,
                status=d.status,
                reason_code=d.reason_code,
                reason_summary=d.reason_summary,
                limitations=d.limitations,
                evidence_refs=d.evidence_refs,
                method_version=d.method_version,
                created_at=d.created_at,
            )
            for d in decisions
        ],
    )


@router.post(
    "/investigations/{investigation_id}/verify",
    response_model=VerificationRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def verify_investigation(
    investigation_id: uuid.UUID,
    payload: VerifyInvestigationRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VerificationRunResponse:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.VERIFICATION_RUN,
        correlation_id=_corr(request),
    )
    run, checks, decisions = run_verification_for_investigation(
        db,
        investigation=inv,
        user_id=current_user.id,
        dataset_version_id=payload.dataset_version_id,
        settings=settings,
        correlation_id=_corr(request),
    )
    return _to_run_response(run, checks, decisions)


@router.get("/verification-runs/{run_id}", response_model=VerificationRunResponse)
def get_verification_run(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerificationRunResponse:
    run, _ = authorize_resource(
        db,
        VerificationRun,
        run_id,
        current_user.id,
        Permission.REPORT_READ,
        correlation_id=_corr(request),
    )
    checks = (
        db.execute(
            select(VerificationCheck).where(VerificationCheck.verification_run_id == run.id)
        )
        .scalars()
        .all()
    )
    decisions = (
        db.execute(select(Decision).where(Decision.verification_run_id == run.id))
        .scalars()
        .all()
    )
    return _to_run_response(run, list(checks), list(decisions))


@router.get(
    "/investigations/{investigation_id}/evidence-graph",
    response_model=EvidenceGraphResponse,
)
def get_evidence_graph(
    investigation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvidenceGraphResponse:
    inv, _ = authorize_resource(
        db,
        Investigation,
        investigation_id,
        current_user.id,
        Permission.REPORT_READ,
        correlation_id=_corr(request),
    )
    nodes = (
        db.execute(select(EvidenceNode).where(EvidenceNode.investigation_id == inv.id))
        .scalars()
        .all()
    )
    edges = (
        db.execute(select(EvidenceEdge).where(EvidenceEdge.investigation_id == inv.id))
        .scalars()
        .all()
    )
    return EvidenceGraphResponse(
        investigation_id=inv.id,
        nodes=[
            EvidenceNodeResponse(
                id=n.id,
                node_type=n.node_type,
                label=n.label,
                reference_id=n.reference_id,
                metadata_json=n.metadata_json,
            )
            for n in nodes
        ],
        edges=[
            EvidenceEdgeResponse(
                id=e.id,
                source_node_id=e.source_node_id,
                target_node_id=e.target_node_id,
                edge_type=e.edge_type,
            )
            for e in edges
        ],
    )
