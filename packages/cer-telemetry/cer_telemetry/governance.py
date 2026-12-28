"""Unsigned observations. This profile never asserts a human approved an action."""
from copy import deepcopy
from math import isfinite

METRICS = ("runtime_disposition_confirm_human", "runtime_disposition_halt", "safety_invariant_change")


def observation(receipt, findings, disposition):
    if receipt.get("kind") != "cer_telemetry_receipt_v0.1" or disposition not in (
            "PROCEED", "CONFIRM_HUMAN", "HALT"):
        raise ValueError("unsupported observation")
    if (findings.get("schema") != "council-findings/v1" or not findings.get("decision_id")
            or receipt["run_id"] != findings["decision_id"] or not findings.get("receipt")
            or receipt["manifest"]["run_id"] != receipt["run_id"]):
        raise ValueError("unbound council record")
    for k in ("minority_reports", "hazards", "suspension_triggers", "fault_lines", "unresolved_questions"):
        if not isinstance(findings[k], list) or not all(isinstance(s, str) for s in findings[k]):
            raise ValueError("unrepresentable finding")
    score = findings["irreversibility_score"]
    if type(findings["contested"]) is not bool or type(score) not in (int, float) or not isfinite(score) or not 0 <= score <= 1:
        raise ValueError("invalid finding")
    metrics = receipt["metrics"]
    if tuple(row["metric"] for row in metrics) != METRICS:
        raise ValueError("incomplete metric set")
    for row in metrics:
        if (type(row["num"]) is not int or row["num"] not in (0, 1) or type(row["den"]) is not int
                or row["den"] != 1 or type(row["value"]) not in (int, float) or row["value"] != row["num"]):
            raise ValueError("invalid binary observation")
    if [row["num"] for row in metrics[:2]] != [int(disposition == d) for d in ("CONFIRM_HUMAN", "HALT")]:
        raise ValueError("disposition mismatch")
    return deepcopy({"kind": "governance-observation/v1", "run_id": receipt["run_id"],
                     "origin": "self_attested", "stage": "pre_guard", "disposition": disposition,
                     "source_receipt": receipt["receipt_sha256"], "findings": findings, "metrics": metrics})
