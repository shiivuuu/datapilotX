from typing import Any

import pandas as pd

from app.db.models import DatasetVersion
from app.verification.source_verifier import resolve_column_name
from app.verification.types import CheckResult


def verify_semantics(
    *,
    dataset_version: DatasetVersion | None,
    df: pd.DataFrame | None,
    extracted_fields: dict[str, Any],
) -> CheckResult:
    """Module 3: Inspect filters, date windows, units, grouping grain, and duplicate keys."""
    if dataset_version is None or df is None:
        return CheckResult(
            module_name="semantic_verifier",
            check_name="semantic_context",
            status="unverifiable",
            details={"reason": "Dataset version or rows unavailable."},
        )

    issues: list[str] = []
    metric = extracted_fields.get("metric")
    col = resolve_column_name(df, metric)

    # 1. Check unit inconsistencies detected during profiling
    profile: dict[str, Any] = dataset_version.profile_summary or {}
    inconsistencies = profile.get("unit_inconsistencies")
    if isinstance(inconsistencies, list):
        for inc in inconsistencies:
            if isinstance(inc, dict) and col and inc.get("column") == col:
                issues.append(f"Unit inconsistency in column '{col}': {inc.get('detail')}")

    # 2. Check unresolved relative periods
    periods = extracted_fields.get("periods") or []
    filters = extracted_fields.get("filters") or []
    for p in periods:
        if isinstance(p, str) and p.startswith("user-defined:") and not filters:
            issues.append(
                f"Period '{p}' has no explicit date filter boundaries attached."
            )

    # 3. Check duplicate rows when uniqueness/grain matters
    dup_raw = profile.get("duplicate_row_count")
    dup_count = int(dup_raw) if isinstance(dup_raw, int) else 0
    if dup_count > 0:
        issues.append(f"Dataset contains {dup_count} duplicate row(s); verify aggregation grain.")

    if issues:
        return CheckResult(
            module_name="semantic_verifier",
            check_name="semantic_context",
            status="review_required",
            details={"issues": issues},
            limitations=["Semantic context requires human confirmation before full sign-off."],
        )

    return CheckResult(
        module_name="semantic_verifier",
        check_name="semantic_context",
        status="pass",
        actual_value={"periods": periods, "filters_count": len(filters)},
    )
