import math
from typing import Any

import pandas as pd

from app.verification.calculation_verifier import verify_calculation
from app.verification.types import CheckResult


def verify_reproducibility(
    *,
    normalized_rows: list[dict[str, Any]] | None,
    claim_text: str,
    extracted_fields: dict[str, Any],
    primary_calc_result: CheckResult,
) -> CheckResult:
    """Module 6: Recreate bounded deterministic computation in a clean DataFrame pass."""
    if normalized_rows is None:
        return CheckResult(
            module_name="reproducibility_verifier",
            check_name="clean_reproduction",
            status="unverifiable",
            details={"reason": "Normalized artifact unavailable for clean reproduction."},
        )

    if primary_calc_result.status in ("unverifiable", "review_required"):
        return CheckResult(
            module_name="reproducibility_verifier",
            check_name="clean_reproduction",
            status=primary_calc_result.status,
            details={"reason": "Primary calculation could not be deterministically executed."},
        )

    # Reconstruct fresh DataFrame from immutable normalized artifact (no user code executed)
    fresh_df = pd.DataFrame(normalized_rows)
    reproduced = verify_calculation(
        df=fresh_df,
        claim_text=claim_text,
        extracted_fields=extracted_fields,
    )

    primary_val = (primary_calc_result.actual_value or {}).get("recomputed_value")
    repro_val = (reproduced.actual_value or {}).get("recomputed_value")
    if primary_val is None or repro_val is None:
        return CheckResult(
            module_name="reproducibility_verifier",
            check_name="clean_reproduction",
            status="unverifiable",
            details={"reason": "Reproduction produced no numeric output."},
        )

    identical = math.isclose(float(primary_val), float(repro_val), rel_tol=1e-9, abs_tol=1e-9)
    return CheckResult(
        module_name="reproducibility_verifier",
        check_name="clean_reproduction",
        status="pass" if identical else "fail",
        expected_value={"primary_recomputed": primary_val},
        actual_value={"reproduced_value": repro_val, "row_count": len(fresh_df)},
        details={"mode": "bounded_deterministic_dataframe_pass"},
    )
