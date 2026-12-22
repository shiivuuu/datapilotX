import math
from typing import Any

import pandas as pd

from app.verification.source_verifier import resolve_column_name
from app.verification.types import CheckResult

DEFAULT_REL_TOL = 0.005
DEFAULT_ABS_TOL = 1e-4


def _infer_operation(claim_text: str, fields: dict[str, Any]) -> str:
    explicit = str(fields.get("operation") or "").lower()
    lower_text = claim_text.lower()
    if any(k in lower_text for k in ("total", "sum")):
        return "sum"
    if any(k in lower_text for k in ("average", "mean")):
        return "mean"
    if "count" in lower_text:
        return "count"
    if any(k in lower_text for k in ("minimum", "min ")):
        return "min"
    if any(k in lower_text for k in ("maximum", "max ")):
        return "max"
    pct_words = ("grew", "increased", "decreased", "growth", "change")
    if "%" in lower_text or any(k in lower_text for k in pct_words):
        return "percentage_change"
    if explicit in ("sum", "mean", "count", "min", "max", "ratio", "percentage_change"):
        return explicit
    return explicit or "unknown"


def _apply_filters(df: pd.DataFrame, filters: list[Any]) -> pd.DataFrame:
    filtered = df
    for flt in filters:
        if isinstance(flt, dict):
            col = resolve_column_name(filtered, flt.get("column"))
            op = flt.get("op", "==")
            val = flt.get("value")
            if col is None:
                continue
            if op == "==":
                filtered = filtered[filtered[col] == val]
            elif op == "!=":
                filtered = filtered[filtered[col] != val]
            elif op == ">" and val is not None:
                filtered = filtered[pd.to_numeric(filtered[col], errors="coerce") > float(val)]
            elif op == "<" and val is not None:
                filtered = filtered[pd.to_numeric(filtered[col], errors="coerce") < float(val)]
    return filtered


def verify_calculation(
    *,
    df: pd.DataFrame | None,
    claim_text: str,
    extracted_fields: dict[str, Any],
) -> CheckResult:
    """Module 2: Independently recompute aggregations, ratios, and percentage changes."""
    if df is None or df.empty:
        return CheckResult(
            module_name="calculation_verifier",
            check_name="independent_recomputation",
            status="unverifiable",
            details={"reason": "Dataset rows unavailable for recomputation."},
        )

    claimed_val = extracted_fields.get("value")
    if claimed_val is None:
        return CheckResult(
            module_name="calculation_verifier",
            check_name="independent_recomputation",
            status="unverifiable",
            details={"reason": "No numeric claim value extracted to verify."},
        )

    metric = extracted_fields.get("metric")
    col = resolve_column_name(df, metric)
    if col is None:
        return CheckResult(
            module_name="calculation_verifier",
            check_name="independent_recomputation",
            status="unverifiable",
            details={"reason": f"Metric column '{metric}' could not be resolved."},
        )

    filters = extracted_fields.get("filters") or []
    working_df = _apply_filters(df, filters) if isinstance(filters, list) and filters else df
    op = _infer_operation(claim_text, extracted_fields)

    raw_series = working_df[col]
    null_count = int(raw_series.isna().sum())
    numeric_series = pd.to_numeric(raw_series, errors="coerce").dropna()

    if op == "count":
        recomputed = float(len(raw_series.dropna()))
    elif len(numeric_series) == 0:
        return CheckResult(
            module_name="calculation_verifier",
            check_name=f"recompute_{op}",
            status="unverifiable",
            details={"reason": f"Column '{col}' has no non-null numeric values."},
        )
    elif op == "sum":
        recomputed = float(numeric_series.sum())
    elif op == "mean":
        recomputed = float(numeric_series.mean())
    elif op == "min":
        recomputed = float(numeric_series.min())
    elif op == "max":
        recomputed = float(numeric_series.max())
    elif op == "percentage_change":
        # Requires explicit baseline & current values or >=2 ordered observations
        if len(numeric_series) < 2:
            return CheckResult(
                module_name="calculation_verifier",
                check_name="recompute_percentage_change",
                status="unverifiable",
                details={"reason": "At least two observations are required for percentage change."},
            )
        prev_val = float(numeric_series.iloc[0])
        curr_val = float(numeric_series.iloc[-1])
        if prev_val == 0.0:
            return CheckResult(
                module_name="calculation_verifier",
                check_name="recompute_percentage_change",
                status="unverifiable",
                details={"reason": "Baseline value is zero; percentage change is undefined."},
            )
        recomputed = ((curr_val - prev_val) / abs(prev_val)) * 100.0
    elif op == "ratio":
        denom_col = resolve_column_name(working_df, extracted_fields.get("denominator_metric"))
        if denom_col is None:
            return CheckResult(
                module_name="calculation_verifier",
                check_name="recompute_ratio",
                status="unverifiable",
                details={"reason": "Denominator metric column not specified or not found."},
            )
        denom_sum = float(pd.to_numeric(working_df[denom_col], errors="coerce").dropna().sum())
        if denom_sum == 0.0:
            return CheckResult(
                module_name="calculation_verifier",
                check_name="recompute_ratio",
                status="unverifiable",
                details={"reason": "Denominator sum is zero."},
            )
        recomputed = float(numeric_series.sum()) / denom_sum
    else:
        return CheckResult(
            module_name="calculation_verifier",
            check_name="independent_recomputation",
            status="review_required",
            details={"reason": f"Operation '{op}' requires explicit formula specification."},
        )

    rel_tol = float(extracted_fields.get("tolerance", DEFAULT_REL_TOL))
    expected_num = float(claimed_val)
    if op == "percentage_change" and extracted_fields.get("comparison_direction") == "decrease":
        expected_num = -abs(expected_num)

    matches = math.isclose(recomputed, expected_num, rel_tol=rel_tol, abs_tol=DEFAULT_ABS_TOL)
    return CheckResult(
        module_name="calculation_verifier",
        check_name=f"recompute_{op}",
        status="pass" if matches else "fail",
        expected_value={"claimed_value": expected_num, "operation": op},
        actual_value={
            "recomputed_value": round(recomputed, 6),
            "non_null_count": int(len(numeric_series)),
            "null_count": null_count,
        },
        tolerance=rel_tol,
        details={
            "column": col,
            "null_handling": "excluded_nulls",
            "rounding_rule": "6_decimal_places_comparison",
        },
    )
