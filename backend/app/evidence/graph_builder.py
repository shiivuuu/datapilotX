import uuid

from sqlalchemy.orm import Session

from app.db.models import Claim, DatasetVersion, EvidenceEdge, EvidenceNode
from app.verification.types import CheckResult


def build_claim_evidence_graph(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    investigation_id: uuid.UUID,
    claim: Claim,
    dataset_version: DatasetVersion | None,
    checks: list[CheckResult],
    decision_status: str,
) -> list[str]:
    """Module 7: Persist directed evidence graph nodes & edges and return node IDs."""
    created_node_ids: list[str] = []

    claim_node = EvidenceNode(
        workspace_id=workspace_id,
        investigation_id=investigation_id,
        node_type="Claim",
        label=claim.claim_text[:250],
        reference_id=str(claim.id),
        metadata_json={"claim_type": claim.claim_type},
    )
    db.add(claim_node)
    db.flush()
    created_node_ids.append(str(claim_node.id))

    version_node: EvidenceNode | None = None
    if dataset_version is not None:
        ds_node = EvidenceNode(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            node_type="Dataset",
            label=f"Dataset {dataset_version.dataset_id}",
            reference_id=str(dataset_version.dataset_id),
        )
        version_node = EvidenceNode(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            node_type="Dataset version",
            label=f"v{dataset_version.version_number}",
            reference_id=str(dataset_version.id),
            metadata_json={"content_sha256": dataset_version.content_sha256},
        )
        db.add_all([ds_node, version_node])
        db.flush()
        created_node_ids.extend([str(ds_node.id), str(version_node.id)])
        db.add(
            EvidenceEdge(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                source_node_id=version_node.id,
                target_node_id=ds_node.id,
                edge_type="derived_from",
            )
        )

    metric = (claim.extracted_fields or {}).get("metric")
    if metric and version_node is not None:
        col_node = EvidenceNode(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            node_type="Column",
            label=str(metric),
            reference_id=str(metric),
        )
        db.add(col_node)
        db.flush()
        created_node_ids.append(str(col_node.id))
        db.add(
            EvidenceEdge(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                source_node_id=col_node.id,
                target_node_id=version_node.id,
                edge_type="derived_from",
            )
        )

    for chk in checks:
        res_node = EvidenceNode(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            node_type="Statistic" if chk.module_name == "statistical_verifier" else "Result",
            label=f"{chk.module_name}:{chk.check_name}",
            metadata_json={
                "status": chk.status,
                "actual_value": chk.actual_value,
            },
        )
        db.add(res_node)
        db.flush()
        created_node_ids.append(str(res_node.id))

        edge_type = "computed_by"
        if chk.status == "pass" and decision_status == "Supported":
            edge_type = "supports"
        elif chk.status == "fail":
            edge_type = "contradicts"
        elif chk.module_name == "statistical_verifier":
            edge_type = "tested_with"

        db.add(
            EvidenceEdge(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                source_node_id=res_node.id,
                target_node_id=claim_node.id,
                edge_type=edge_type,
            )
        )

    return created_node_ids
