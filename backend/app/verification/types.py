from dataclasses import dataclass, field
from typing import Any, Literal

CheckStatus = Literal["pass", "fail", "review_required", "unverifiable"]


@dataclass
class CheckResult:
    module_name: str
    check_name: str
    status: CheckStatus
    expected_value: dict[str, Any] | None = None
    actual_value: dict[str, Any] | None = None
    tolerance: float | None = None
    details: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
