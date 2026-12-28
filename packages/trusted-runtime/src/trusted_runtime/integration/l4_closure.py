from __future__ import annotations

from typing import Any


def local_passed(result):
    return (isinstance(result, dict) and result.get("valid") is True
            and result.get("violations") == [] and type(result.get("records_processed")) is int
            and result["records_processed"] > 0)


def evaluate_l4_closure(
    *,
    tas_local_validation: dict[str, Any] | None,
    sophron_report: dict[str, Any] | None,
    sophron_report_valid: bool,
    provenance_hashes: list[str],
    state_vectors: list[dict[str, Any]],
    invariants_checked: list[dict[str, Any]],
    adapter_error: str | None = None,
) -> dict[str, Any]:
    checks = {
        "tas_local_validation": local_passed(tas_local_validation),
        "sophron_report": bool(sophron_report),
        "sophron_report_valid": (sophron_report_valid is True and isinstance(sophron_report, dict)
                                  and sophron_report.get("ok") is True),
        "provenance_hashes": bool(provenance_hashes),
        "state_vectors": bool(state_vectors),
        "invariants_checked": bool(invariants_checked) and all(
            isinstance(i, dict) and i.get("status") == "PASSED" for i in invariants_checked),
        "adapter_succeeded": adapter_error is None,
    }
    missing = [name for name, ok in checks.items() if not ok]
    return {
        "closure_bar_version": "phase3-v1",
        "closure_requirements": list(checks.keys()),
        "closure_checks": checks,
        "closure_missing": missing,
        "closure_complete": not missing,
        "degradation_reason": adapter_error,
        "reporting_axes": {
            "tas_local_only": local_passed(tas_local_validation) and not sophron_report_valid,
            "sophron_validated": not missing,
            "adapter_failed": adapter_error is not None,
        },
    }
