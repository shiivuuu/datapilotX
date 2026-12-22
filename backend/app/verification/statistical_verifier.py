from typing import Any

import pandas as pd
from scipy import stats
from statsmodels.stats.weightstats import DescrStatsW

from app.verification.source_verifier import resolve_column_name
from app.verification.types import CheckResult

CAUSATION_LIMITATION = "Statistical association does not establish causation."
MULTIPLE_TESTING_LIMITATION = (
    "Single-test p-values are unadjusted for multiple comparisons unless stated."
)


def verify_statistics(
    *,
    df: pd.DataFrame | None,
    claim_text: str,
    extracted_fields: dict[str, Any],
) -> CheckResult | None:
    """Module 4: Validate statistical claims using SciPy & Statsmodels."""
    method = str(extracted_fields.get("statistical_method") or "").lower()
    lower_text = claim_text.lower()
    if not method:
        if "correlation" in lower_text:
            method = "pearson"
        elif "t-test" in lower_text:
            method = "ttest_ind"
        elif any(w in lower_text for w in ("confidence interval", "standard deviation", "std")):
            method = "descriptive_ci"
        else:
            return None  # Not a statistical claim

    if df is None or df.empty:
        return CheckResult(
            module_name="statistical_verifier",
            check_name=f"stat_{method}",
            status="unverifiable",
            details={"reason": "Dataset unavailable for statistical test."},
            limitations=[CAUSATION_LIMITATION],
        )

    col_a = resolve_column_name(df, extracted_fields.get("metric"))
    if col_a is None:
        return CheckResult(
            module_name="statistical_verifier",
            check_name=f"stat_{method}",
            status="unverifiable",
            details={"reason": "Primary numeric column not resolved."},
            limitations=[CAUSATION_LIMITATION],
        )

    s_a = pd.to_numeric(df[col_a], errors="coerce").dropna()
    if len(s_a) < 3 or float(s_a.std(ddof=1)) == 0.0:
        return CheckResult(
            module_name="statistical_verifier",
            check_name=f"stat_{method}",
            status="review_required",
            details={
                "reason": "Sample size < 3 or zero variance violates test assumptions.",
                "sample_size": int(len(s_a)),
            },
            limitations=[CAUSATION_LIMITATION],
        )

    if method in ("pearson", "spearman"):
        col_b = resolve_column_name(df, extracted_fields.get("secondary_metric"))
        if col_b is None:
            return CheckResult(
                module_name="statistical_verifier",
                check_name=f"stat_{method}",
                status="unverifiable",
                details={"reason": "Secondary column required for correlation test."},
                limitations=[CAUSATION_LIMITATION],
            )
        paired = df[[col_a, col_b]].apply(pd.to_numeric, errors="coerce").dropna()
        if len(paired) < 3 or float(paired[col_b].std(ddof=1)) == 0.0:
            return CheckResult(
                module_name="statistical_verifier",
                check_name=f"stat_{method}",
                status="review_required",
                details={"reason": "Insufficient paired samples or zero variance."},
                limitations=[CAUSATION_LIMITATION],
            )
        if method == "pearson":
            r_val, p_val = stats.pearsonr(paired[col_a], paired[col_b])
        else:
            r_val, p_val = stats.spearmanr(paired[col_a], paired[col_b])

        claimed_r = extracted_fields.get("value")
        matches = True
        if claimed_r is not None:
            matches = abs(float(r_val) - float(claimed_r)) <= 0.02
        return CheckResult(
            module_name="statistical_verifier",
            check_name=f"stat_{method}",
            status="pass" if matches else "fail",
            expected_value={"claimed_r": claimed_r} if claimed_r is not None else None,
            actual_value={
                "effect_size_r": round(float(r_val), 6),
                "p_value": round(float(p_val), 6),
                "sample_size": int(len(paired)),
            },
            tolerance=0.02,
            limitations=[CAUSATION_LIMITATION, MULTIPLE_TESTING_LIMITATION],
        )

    # Descriptive CI via statsmodels
    descr = DescrStatsW(s_a.to_numpy())
    ci_low, ci_high = descr.tconfint_mean()
    return CheckResult(
        module_name="statistical_verifier",
        check_name="stat_descriptive_ci",
        status="pass",
        actual_value={
            "mean": round(float(descr.mean), 6),
            "std": round(float(descr.std), 6),
            "ci_95_low": round(float(ci_low), 6),
            "ci_95_high": round(float(ci_high), 6),
            "sample_size": int(len(s_a)),
        },
        limitations=[CAUSATION_LIMITATION, MULTIPLE_TESTING_LIMITATION],
    )
