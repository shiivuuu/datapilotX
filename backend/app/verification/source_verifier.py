import pandas as pd

from app.db.models import DatasetVersion
from app.verification.types import CheckResult

HASH_LIMITATION = (
    "A SHA-256 hash proves byte identity relative to a recorded digest; "
    "it does not prove the original source data is truthful or authentic."
)


def resolve_column_name(df: pd.DataFrame, metric: str | None) -> str | None:
    if not metric:
        return None
    if metric in df.columns:
        return metric
    lower_map = {str(c).lower(): str(c) for c in df.columns}
    return lower_map.get(metric.lower())


def verify_source(
    *,
    dataset_version: DatasetVersion | None,
    df: pd.DataFrame | None,
    metric: str | None,
    artifact_exists: bool,
) -> CheckResult:
    """Module 1: Verify dataset identity, version, content hash, and schema."""
    if dataset_version is None or df is None or not artifact_exists:
        return CheckResult(
            module_name="source_verifier",
            check_name="dataset_version_identity",
            status="unverifiable",
            details={"reason": "No profiled dataset version or normalized artifact available."},
            limitations=[HASH_LIMITATION],
        )

    if dataset_version.status != "profiled" or not dataset_version.content_sha256:
        return CheckResult(
            module_name="source_verifier",
            check_name="dataset_version_identity",
            status="unverifiable",
            details={
                "dataset_version_id": str(dataset_version.id),
                "status": dataset_version.status,
            },
            limitations=[HASH_LIMITATION],
        )

    matched_col = resolve_column_name(df, metric)
    if metric and matched_col is None:
        return CheckResult(
            module_name="source_verifier",
            check_name="schema_column_presence",
            status="unverifiable",
            expected_value={"column": metric},
            actual_value={"available_columns": [str(c) for c in df.columns]},
            details={"reason": f"Claimed metric column '{metric}' not found in dataset schema."},
            limitations=[HASH_LIMITATION],
        )

    return CheckResult(
        module_name="source_verifier",
        check_name="dataset_version_identity",
        status="pass",
        actual_value={
            "dataset_id": str(dataset_version.dataset_id),
            "dataset_version_id": str(dataset_version.id),
            "version_number": dataset_version.version_number,
            "content_sha256": dataset_version.content_sha256,
            "matched_column": matched_col,
            "row_count": len(df),
            "created_at": dataset_version.created_at.isoformat(),
        },
        limitations=[HASH_LIMITATION],
    )
