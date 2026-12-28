"""Council gate contract v1. Demo hazard maps do not implement this interface."""
from math import isfinite


def council_gates(findings):
    if findings.get("schema") != "council-findings/v1":
        raise ValueError("unsupported council assessment")
    score = findings["irreversibility_score"]
    if (type(score) not in (float, int) or not isfinite(score) or not 0 <= score <= 1
            or type(findings["contested"]) is not bool):
        raise ValueError("invalid council risk")
    for name in ("hazards", "suspension_triggers", "minority_reports"):
        if not isinstance(findings[name], list) or not all(isinstance(s, str) for s in findings[name]):
            raise ValueError("invalid council list")
    return {
        "suspension": "block" if findings["suspension_triggers"] else "pass",
        "irreversibility": "block" if score > .70 else "escalate" if score == .70 else "pass",
        "contested": "escalate" if findings["contested"] else "pass",
        "minority": "escalate" if findings["minority_reports"] else "pass",
        "hazards": "escalate" if len(findings["hazards"]) >= 3 else "pass",
    }
