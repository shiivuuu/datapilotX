import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.claims.service import ensure_claims_ready_for_verification
from app.config.settings import Settings
from app.db.models import (
    Claim,
    DatasetVersion,
    Decision,
    Investigation,
    VerificationCheck,
    VerificationRun,
)
from app.decisions.engine import evaluate_decision
from app.evidence.graph_builder import build_claim_evidence_graph
from app.ingestion.storage import LocalObjectStorage
from app.security.audit import record_audit_event
from app.verification.calculation_verifier import verify_calculation
from app.verification.provenance_verifier import verify_provenance
from app.verification.reproducibility_verifier import verify_reproducibility
from app.verification.semantic_verifier import verify_semantics
from app.verification.source_verifier import verify_source
from app.verification.statistical_verifier import verify_statistics
from app.verification.types import CheckResult

ENGINE_VERSION = "0.5.0"


def _load_normalized_rows(
    dataset_version: DatasetVersion | None,
    settings: Settings,
) -> tuple[list[dict[str, Any]] | None, pd.DataFrame | None, bool]:
    if dataset_version is None or not dataset_version.object_key:
        return None, None, False
    storage = LocalObjectStorage(settings.storage_local_root)
    if not storage.exists(dataset_version.object_key):
        return None, None, False
    raw = storage.get_bytes(dataset_version.object_key)
    rows: list[dict[str, Any]] = json.loads(raw.decode("utf-8"))
    return rows, pd.DataFrame(rows), True


def run_verification_for_investigation(
    db: Session,
    *,
    investigation: Investigation,
    user_id: uuid.UUID,
    dataset_version_id: uuid.UUID | None,
    settings: Settings,
    correlation_id: str | None = None,
) -> tuple[VerificationRun, list[VerificationCheck], list[Decision]]:
    accepted_claims = ensure_claims_ready_for_verification(db, investigation.id)

    # Verify atomic claims (skip compound parents that have child claims)
    parent_ids = {c.parent_claim_id for c in accepted_claims if c.parent_claim_id is not None}
    target_claims: list[Claim] = [c for c in accepted_claims if c.id not in parent_ids]
    if not target_claims:
        target_claims = accepted_claims

    resolved_dv_id = dataset_version_id or investigation.dataset_version_id
    dataset_version: DatasetVersion | None = None
    if resolved_dv_id is not None:
        dataset_version = db.execute(
            select(DatasetVersion).where(
                DatasetVersion.id == resolved_dv_id,
                DatasetVersion.workspace_id == investigation.workspace_id,
            )
        ).scalar_one_or_none()
        if dataset_version is not None:
            investigation.dataset_version_id = dataset_version.id

    run = VerificationRun(
        workspace_id=investigation.workspace_id,
        investigation_id=investigation.id,
        dataset_version_id=dataset_version.id if dataset_version else None,
        status="running",
        engine_version=ENGINE_VERSION,
        started_at=datetime.now(UTC),
        created_by=user_id,
    )
    db.add(run)
    db.flush()

    normalized_rows, df, artifact_exists = _load_normalized_rows(dataset_version, settings)

    all_checks: list[VerificationCheck] = []
    all_decisions: list[Decision] = []

    for claim in target_claims:
        fields: dict[str, Any] = claim.extracted_fields or {}
        metric = fields.get("metric")

        checks: list[CheckResult] = []
        checks.append(
            verify_source(
                dataset_version=dataset_version,
                df=df,
                metric=metric,
                artifact_exists=artifact_exists,
            )
        )
        calc_res = verify_calculation(
            df=df,
            claim_text=claim.claim_text,
            extracted_fields=fields,
        )
        checks.append(calc_res)
        checks.append(
            verify_semantics(
                dataset_version=dataset_version,
                df=df,
                extracted_fields=fields,
            )
        )
        stat_res = verify_statistics(
            df=df,
            claim_text=claim.claim_text,
            extracted_fields=fields,
        )
        if stat_res is not None:
            checks.append(stat_res)

        checks.append(
            verify_provenance(
                claim=claim,
                dataset_version=dataset_version,
                verification_run_id=run.id,
                engine_version=ENGINE_VERSION,
            )
        )
        checks.append(
            verify_reproducibility(
                normalized_rows=normalized_rows,
                claim_text=claim.claim_text,
                extracted_fields=fields,
                primary_calc_result=calc_res,
            )
        )

        outcome = evaluate_decision(checks)

        check_ids: list[str] = []
        for chk in checks:
            chk_row = VerificationCheck(
                workspace_id=investigation.workspace_id,
                verification_run_id=run.id,
                claim_id=claim.id,
                module_name=chk.module_name,
                check_name=chk.check_name,
                status=chk.status,
                expected_value=chk.expected_value,
                actual_value=chk.actual_value,
                tolerance=chk.tolerance,
                details=chk.details,
            )
            db.add(chk_row)
            db.flush()
            check_ids.append(str(chk_row.id))
            all_checks.append(chk_row)

        node_ids = build_claim_evidence_graph(
            db,
            workspace_id=investigation.workspace_id,
            investigation_id=investigation.id,
            claim=claim,
            dataset_version=dataset_version,
            checks=checks,
            decision_status=outcome.status,
        )

        decision_row = Decision(
            workspace_id=investigation.workspace_id,
            verification_run_id=run.id,
            claim_id=claim.id,
            status=outcome.status,
            reason_code=outcome.reason_code,
            reason_summary=outcome.reason_summary,
            limitations={"items": outcome.limitations},
            evidence_refs={
                "verification_run_id": str(run.id),
                "check_ids": check_ids,
                "evidence_node_ids": node_ids,
                "dataset_version_id": str(dataset_version.id) if dataset_version else None,
            },
            method_version=f"datapilotx-engine-{ENGINE_VERSION}",
        )
        db.add(decision_row)
        db.flush()
        all_decisions.append(decision_row)

    run.status = "completed"
    run.completed_at = datetime.now(UTC)
    investigation.status = "verified"

    record_audit_event(
        db,
        "verification.completed",
        actor_user_id=user_id,
        workspace_id=investigation.workspace_id,
        resource_type="verification_run",
        resource_id=str(run.id),
        correlation_id=correlation_id,
        metadata={
            "investigation_id": str(investigation.id),
            "decisions_count": len(all_decisions),
        },
    )
    db.commit()
    db.refresh(run)
    return run, all_checks, all_decisions
