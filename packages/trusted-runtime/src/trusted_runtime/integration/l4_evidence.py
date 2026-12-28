from __future__ import annotations

from typing import Any

from trusted_runtime.integration.l4_closure import local_passed
from trusted_runtime.shared.models import SophronValidation


def build_sophron_validation_envelope(
    *,
    sophron_report_valid: bool,
    sophron_signals: dict[str, Any],
    tas_local_validation: dict[str, Any],
    sophron_report: dict[str, Any],
    sophron_stdout: str,
    l4_closure: dict[str, Any],
    degradation_reason: str | None,
    receipt_linkage: bool,
    tas_closure_referenced: bool,
) -> SophronValidation:
    has_partial_sophron_structure = bool(sophron_report) or bool(sophron_signals)

    checks = l4_closure.get("closure_checks", {})
    failed = (degradation_reason is not None or tas_local_validation.get("valid") is False
              or bool(tas_local_validation.get("violations"))
              or checks.get("invariants_checked") is False)
    passed = (not failed and sophron_report_valid is True and sophron_report.get("ok") is True
              and local_passed(tas_local_validation) and l4_closure.get("closure_complete") is True
              and checks.get("invariants_checked") is True and all(v is True for v in checks.values())
              and receipt_linkage is True and tas_closure_referenced is True)
    if failed:
        validation_status = "FAILED"
    elif passed:
        validation_status = "VALIDATED"
    elif tas_local_validation and has_partial_sophron_structure:
        validation_status = "CALIBRATING"
    else:
        validation_status = "UNAVAILABLE"

    closure_summary = (
        "SOPHRON validation linked to TAS enforcement trace"
        if tas_closure_referenced and receipt_linkage
        else "SOPHRON validation incomplete or only partially linked"
    )

    return SophronValidation(
        validation_status=validation_status,
        signal_tiers=sophron_signals,
        closure_summary=closure_summary,
        degradation_reason=degradation_reason,
        receipt_linkage=receipt_linkage,
        tas_closure_referenced=tas_closure_referenced,
        checkpoint_mode="runtime-derived",
        l4_closure=l4_closure,
        tas_local_validation=tas_local_validation,
        sophron_report=sophron_report,
        sophron_stdout=sophron_stdout,
        passed=passed,
        signals=sophron_signals,
    )
