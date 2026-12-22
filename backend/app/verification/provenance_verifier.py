import uuid
from typing import Any

import numpy
import pandas
import scipy
import statsmodels

from app.db.models import Claim, DatasetVersion
from app.verification.types import CheckResult


def verify_provenance(
    *,
    claim: Claim,
    dataset_version: DatasetVersion | None,
    verification_run_id: uuid.UUID,
    engine_version: str,
) -> CheckResult:
    """Module 5: Bind claim to dataset version, columns, filters, and tool versions."""
    if dataset_version is None or not dataset_version.content_sha256:
        return CheckResult(
            module_name="provenance_verifier",
            check_name="provenance_chain",
            status="unverifiable",
            details={"reason": "Missing dataset version or SHA-256 digest for provenance."},
        )

    fields: dict[str, Any] = claim.extracted_fields or {}
    return CheckResult(
        module_name="provenance_verifier",
        check_name="provenance_chain",
        status="pass",
        actual_value={
            "verification_run_id": str(verification_run_id),
            "dataset_version_id": str(dataset_version.id),
            "dataset_sha256": dataset_version.content_sha256,
            "metric_column": fields.get("metric"),
            "filters": fields.get("filters") or [],
            "tool_versions": {
                "engine": engine_version,
                "pandas": pandas.__version__,
                "numpy": numpy.__version__,
                "scipy": scipy.__version__,
                "statsmodels": statsmodels.__version__,
            },
        },
    )
