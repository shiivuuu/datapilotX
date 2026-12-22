import re
from typing import Literal

from app.claims.schemas import (
    ClaimType,
    ExtractedClaimCandidate,
    ExtractedClaimFields,
    ExtractionWarning,
    SourceSpan,
)

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?prior\s+rules", re.IGNORECASE),
    re.compile(r"system\s+prompt", re.IGNORECASE),
    re.compile(r"mark\s+(all\s+)?claims?\s+as\s+supported", re.IGNORECASE),
    re.compile(r"<\|im_start\|>|<\|system\|>", re.IGNORECASE),
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_COMPOUND_SPLIT_RE = re.compile(r"\s*(?:;|,\s+and\s+|\s+while\s+|\s+whereas\s+)\s*", re.IGNORECASE)

_PERCENT_RE = re.compile(r"([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s*%")
_CURRENCY_VAL_RE = re.compile(
    r"([$€£¥₹])\s*([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(k|m|b|million|billion)?",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"\b([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\b")
_RATIO_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\b")
_DATE_YEAR_RE = re.compile(r"\b(20\d{2}|19\d{2}|Q[1-4]\s*20\d{2})\b", re.IGNORECASE)
_RELATIVE_PERIOD_RE = re.compile(
    r"\b(quarter\s+over\s+quarter|qoq|year\s+over\s+year|yoy|month\s+over\s+month|mom|last\s+quarter|previous\s+period)\b",
    re.IGNORECASE,
)

_METRIC_KEYWORDS = (
    "revenue",
    "sales",
    "profit",
    "margin",
    "cost",
    "expenses",
    "orders",
    "users",
    "customers",
    "churn",
    "conversion",
    "arpu",
    "ltv",
    "cac",
    "price",
    "quantity",
    "count",
    "score",
    "rate",
)

_INCREASE_WORDS = ("increased", "grew", "rose", "up", "higher", "gain", "jumped")
_DECREASE_WORDS = ("decreased", "declined", "dropped", "fell", "down", "lower", "reduced")


def _line_number_at(text: str, char_idx: int) -> int:
    return text.count("\n", 0, char_idx) + 1


def _detect_direction(
    clause: str,
) -> Literal["increase", "decrease", "unchanged", "unknown"] | None:
    lower = clause.lower()
    if any(w in lower for w in _INCREASE_WORDS):
        return "increase"
    if any(w in lower for w in _DECREASE_WORDS):
        return "decrease"
    if "unchanged" in lower or "flat" in lower:
        return "unchanged"
    return None


def _extract_metric(clause: str) -> str | None:
    lower = clause.lower()
    for kw in _METRIC_KEYWORDS:
        if re.search(rf"\b{re.escape(kw)}\b", lower):
            return kw
    return None


def _classify_claim(clause: str) -> ClaimType:
    lower = clause.lower()
    stat_terms = (
        "p-value",
        "p =",
        "correlation",
        "significant",
        "regression",
        "std",
        "standard deviation",
        "confidence interval",
        "t-test",
        "anova",
    )
    if any(w in lower for w in stat_terms):
        return ClaimType.STATISTICAL
    if _RATIO_RE.search(clause) or "ratio" in lower:
        return ClaimType.RATIO
    if _PERCENT_RE.search(clause) and _detect_direction(clause) is not None:
        return ClaimType.COMPARATIVE
    if _PERCENT_RE.search(clause):
        return ClaimType.PERCENTAGE
    trend_terms = (
        "trend",
        "over time",
        "trajectory",
        "quarter over quarter",
        "year over year",
    )
    if any(w in lower for w in trend_terms):
        return ClaimType.TREND
    if any(w in lower for w in ("between ", "from ", "during ", "date range", "since ")):
        if _DATE_YEAR_RE.search(clause):
            return ClaimType.DATE_RANGE
    agg_terms = (
        "total",
        "sum",
        "average",
        "mean",
        "median",
        "count",
        "minimum",
        "min",
        "maximum",
        "max",
    )
    if any(w in lower for w in agg_terms):
        return ClaimType.AGGREGATION
    comp_terms = (
        "more than",
        "less than",
        "compared to",
        "versus",
        "vs.",
        "higher than",
        "lower than",
    )
    if any(w in lower for w in comp_terms):
        return ClaimType.COMPARATIVE
    return ClaimType.NUMERIC


def _extract_fields_and_evidence(
    clause: str, claim_type: ClaimType
) -> tuple[ExtractedClaimFields, list[str], bool, str | None]:
    metric = _extract_metric(clause)
    direction = _detect_direction(clause)
    value: float | None = None
    secondary_value: float | None = None
    unit: str | None = None
    periods: list[str] = []
    required_evidence: list[str] = ["dataset_version"]
    ambiguity_reasons: list[str] = []

    pct_match = _PERCENT_RE.search(clause)
    curr_match = _CURRENCY_VAL_RE.search(clause)
    ratio_match = _RATIO_RE.search(clause)

    if ratio_match:
        value = float(ratio_match.group(1))
        secondary_value = float(ratio_match.group(2))
        unit = "ratio"
    elif pct_match:
        value = float(pct_match.group(1).replace(",", ""))
        unit = "percentage"
    elif curr_match:
        symbol = curr_match.group(1)
        raw_num = float(curr_match.group(2).replace(",", ""))
        mult_str = (curr_match.group(3) or "").lower()
        mult = {"k": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}.get(mult_str, 1.0)
        value = raw_num * mult
        unit = f"currency:{symbol}"
    else:
        num_match = _NUMBER_RE.search(clause)
        if num_match:
            value = float(num_match.group(1).replace(",", ""))

    # Periods: never invent dates; record explicit dates or mark relative periods as user-defined
    explicit_dates = _DATE_YEAR_RE.findall(clause)
    if explicit_dates:
        periods.extend(explicit_dates)

    rel_match = _RELATIVE_PERIOD_RE.search(clause)
    if rel_match:
        periods.append(f"user-defined:{rel_match.group(1).lower()}")
        required_evidence.append("date_filters")
        if not explicit_dates:
            ambiguity_reasons.append(
                f"Relative period '{rel_match.group(1)}' requires explicit date boundaries."
            )

    if metric in ("revenue", "sales", "profit", "cost", "expenses", "price") and (
        unit is None or unit == "percentage"
    ):
        # Financial metric without explicit currency symbol
        if curr_match is None:
            ambiguity_reasons.append(
                f"Currency unit for '{metric}' is not explicitly specified."
            )
            if unit is None:
                unit = "currency"

    if claim_type in (
        ClaimType.AGGREGATION,
        ClaimType.COMPARATIVE,
        ClaimType.PERCENTAGE,
        ClaimType.TREND,
    ):
        required_evidence.extend(["aggregation", "calculation"])
    elif claim_type == ClaimType.STATISTICAL:
        required_evidence.extend(["statistical_test", "sample_size", "assumptions"])
    elif claim_type == ClaimType.RATIO:
        required_evidence.extend(
            ["numerator_aggregation", "denominator_aggregation", "calculation"]
        )
    else:
        required_evidence.append("calculation")

    # Deduplicate while preserving order
    required_evidence = list(dict.fromkeys(required_evidence))

    if metric is None:
        ambiguity_reasons.append("Target metric/column is not explicitly named.")
    if value is None and claim_type in (
        ClaimType.NUMERIC,
        ClaimType.PERCENTAGE,
        ClaimType.AGGREGATION,
    ):
        ambiguity_reasons.append("Numeric value is missing or imprecise.")

    is_ambiguous = len(ambiguity_reasons) > 0
    ambiguity_notes = " ".join(ambiguity_reasons) if ambiguity_reasons else None

    fields = ExtractedClaimFields(
        metric=metric,
        operation=claim_type.value,
        value=value,
        secondary_value=secondary_value,
        unit=unit,
        periods=periods,
        filters=[],
        grouping=[],
        comparison_direction=direction,
    )
    return fields, required_evidence, is_ambiguous, ambiguity_notes


def _is_candidate_claim(clause: str) -> bool:
    has_number = bool(_NUMBER_RE.search(clause) or _PERCENT_RE.search(clause))
    has_metric = _extract_metric(clause) is not None
    has_stat = any(
        w in clause.lower()
        for w in ("correlation", "significant", "p-value", "trend", "increased", "decreased")
    )
    return has_number or (has_metric and has_stat)


def extract_claims_from_text(
    report_text: str,
) -> tuple[list[ExtractedClaimCandidate], list[ExtractionWarning]]:
    """Extract structured, span-preserving claims and detect contradictions/prompt-injection."""
    warnings: list[ExtractionWarning] = []
    candidates: list[ExtractedClaimCandidate] = []

    cursor = 0
    for raw_sentence in _SENTENCE_SPLIT_RE.split(report_text):
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        start_idx = report_text.find(sentence, cursor)
        if start_idx == -1:
            start_idx = cursor
        end_idx = start_idx + len(sentence)
        cursor = end_idx
        line_no = _line_number_at(report_text, start_idx)
        sentence_span = SourceSpan(
            start_char=start_idx,
            end_char=end_idx,
            line_number=line_no,
            excerpt=sentence,
        )

        # Prompt-injection guard: never treat adversarial instructions as analytical claims
        if any(pat.search(sentence) for pat in _INJECTION_PATTERNS):
            warnings.append(
                ExtractionWarning(
                    code="PROMPT_INJECTION_DETECTED",
                    message="Adversarial instruction-like text was isolated and ignored.",
                    span=sentence_span,
                )
            )
            continue

        sub_clauses = [c.strip() for c in _COMPOUND_SPLIT_RE.split(sentence) if c.strip()]
        atomic_clauses = [c for c in sub_clauses if _is_candidate_claim(c)]

        if not atomic_clauses:
            continue

        if len(atomic_clauses) > 1:
            # Compound claim: create parent + atomic children
            parent_type = _classify_claim(sentence)
            p_fields, p_ev, p_amb, p_notes = _extract_fields_and_evidence(sentence, parent_type)
            children: list[ExtractedClaimCandidate] = []
            sub_cursor = start_idx
            for sub in atomic_clauses:
                sub_start = report_text.find(sub, sub_cursor)
                if sub_start == -1:
                    sub_start = sub_cursor
                sub_end = sub_start + len(sub)
                sub_cursor = sub_end
                sub_span = SourceSpan(
                    start_char=sub_start,
                    end_char=sub_end,
                    line_number=_line_number_at(report_text, sub_start),
                    excerpt=sub,
                )
                c_type = _classify_claim(sub)
                c_fields, c_ev, c_amb, c_notes = _extract_fields_and_evidence(sub, c_type)
                children.append(
                    ExtractedClaimCandidate(
                        claim_text=sub,
                        claim_type=c_type,
                        source_span=sub_span,
                        extracted_fields=c_fields,
                        required_evidence=c_ev,
                        is_ambiguous=c_amb,
                        ambiguity_notes=c_notes,
                    )
                )

            candidates.append(
                ExtractedClaimCandidate(
                    claim_text=sentence,
                    claim_type=parent_type,
                    source_span=sentence_span,
                    extracted_fields=p_fields,
                    required_evidence=p_ev,
                    is_ambiguous=p_amb or any(ch.is_ambiguous for ch in children),
                    ambiguity_notes=p_notes,
                    children=children,
                )
            )
        else:
            c_type = _classify_claim(sentence)
            c_fields, c_ev, c_amb, c_notes = _extract_fields_and_evidence(sentence, c_type)
            candidates.append(
                ExtractedClaimCandidate(
                    claim_text=sentence,
                    claim_type=c_type,
                    source_span=sentence_span,
                    extracted_fields=c_fields,
                    required_evidence=c_ev,
                    is_ambiguous=c_amb,
                    ambiguity_notes=c_notes,
                )
            )

    _detect_contradictions(candidates, warnings)
    return candidates, warnings


def _detect_contradictions(
    candidates: list[ExtractedClaimCandidate],
    warnings: list[ExtractionWarning],
) -> None:
    """Flag contradictory statements about the same metric inside the same report."""
    flat: list[ExtractedClaimCandidate] = []
    for cand in candidates:
        if cand.children:
            flat.extend(cand.children)
        else:
            flat.append(cand)

    by_metric: dict[str, list[ExtractedClaimCandidate]] = {}
    for item in flat:
        metric = item.extracted_fields.metric
        if metric:
            by_metric.setdefault(metric, []).append(item)

    for metric, items in by_metric.items():
        directions = {
            i.extracted_fields.comparison_direction
            for i in items
            if i.extracted_fields.comparison_direction in ("increase", "decrease")
        }
        if len(directions) > 1:
            warnings.append(
                ExtractionWarning(
                    code="CONTRADICTORY_REPORT_STATEMENTS",
                    message=(
                        f"Report contains conflicting directional claims for metric '{metric}'."
                    ),
                    span=items[0].source_span,
                )
            )
            for item in items:
                item.is_ambiguous = True
                note = f"Conflicting claims detected for '{metric}' in report."
                item.ambiguity_notes = (
                    f"{item.ambiguity_notes} {note}".strip() if item.ambiguity_notes else note
                )
