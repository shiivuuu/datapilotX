from dataclasses import dataclass

from app.verification.types import CheckResult


@dataclass
class DecisionOutcome:
    status: str  # Supported | Contradicted | Review required | Unverifiable
    reason_code: str
    reason_summary: str
    limitations: list[str]


def evaluate_decision(checks: list[CheckResult]) -> DecisionOutcome:
    """Deterministic decision engine: missing evidence never becomes Supported."""
    all_limitations: list[str] = []
    for c in checks:
        for lim in c.limitations:
            if lim not in all_limitations:
                all_limitations.append(lim)

    if not checks:
        return DecisionOutcome(
            status="Unverifiable",
            reason_code="NO_CHECKS_EXECUTED",
            reason_summary="No verification checks were executed.",
            limitations=all_limitations,
        )

    failed = [c for c in checks if c.status == "fail"]
    if failed:
        names = ", ".join(f"{c.module_name}.{c.check_name}" for c in failed)
        return DecisionOutcome(
            status="Contradicted",
            reason_code="CHECK_CONTRADICTION",
            reason_summary=f"Independent verification conflicted with claim in: {names}.",
            limitations=all_limitations,
        )

    unverifiable = [c for c in checks if c.status == "unverifiable"]
    if unverifiable:
        names = ", ".join(f"{c.module_name}.{c.check_name}" for c in unverifiable)
        return DecisionOutcome(
            status="Unverifiable",
            reason_code="MISSING_OR_UNREPRODUCIBLE_EVIDENCE",
            reason_summary=f"Required evidence unavailable or cannot be reproduced: {names}.",
            limitations=all_limitations,
        )

    review_req = [c for c in checks if c.status == "review_required"]
    if review_req:
        names = ", ".join(f"{c.module_name}.{c.check_name}" for c in review_req)
        return DecisionOutcome(
            status="Review required",
            reason_code="SEMANTIC_OR_ASSUMPTION_REVIEW",
            reason_summary=f"Human clarification required for: {names}.",
            limitations=all_limitations,
        )

    modules_passed = {c.module_name for c in checks if c.status == "pass"}
    required_modules = {"source_verifier", "provenance_verifier"}
    has_analytical = bool(modules_passed & {"calculation_verifier", "statistical_verifier"})
    if required_modules.issubset(modules_passed) and has_analytical:
        return DecisionOutcome(
            status="Supported",
            reason_code="EVIDENCE_AND_CHECKS_PASSED",
            reason_summary=(
                "Mandatory source, provenance, semantic, and analytical checks passed."
            ),
            limitations=all_limitations,
        )

    return DecisionOutcome(
        status="Unverifiable",
        reason_code="INSUFFICIENT_VERIFICATION_COVERAGE",
        reason_summary="Mandatory verification modules did not all produce passing evidence.",
        limitations=all_limitations,
    )
