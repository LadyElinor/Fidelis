"""A fresh process per missing component prevents cached imports masking loss."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from trusted_runtime.delivery import initialize
from trusted_runtime.delivery_check import worker, exercise
from unittest.mock import patch
from trusted_runtime.integration import engine as e
from trusted_runtime.integration.governance import replay_guard, same_json


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


def check(case):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "shared.db"
        ledger = initialize(path, governed=True)
        probe(case, worker(path, ledger))
        if case == "complete":
            print(json.dumps(exercise(path, ledger), sort_keys=True))


def probe(case, book):
    a = e.ProposedAction(id="exercise", description="research governance", proposed_by="test")
    d = book.assemble(a)
    v = d.cer_bundle.sophron_validation
    require(d.runtime_disposition.value != "PROCEED", "self-report authorized execution")
    require(not d.independently_corroborated, "receipt became independent")
    event = json.loads(json.dumps(d.vita_state["guard_event"]))
    require(replay_guard(event, d.vita_state["guard_digest"]) == d.runtime_disposition, "replay")
    require(event["reservation"]["ledger"] == book.ledger and not book.outstanding(), "wrong ledger or stray duty")
    if case == "complete":
        require(d.integration_mode_report.mode.value == "all-real", "missing live adapter")
        require(all(p.value == "REAL" for p in d.adapter_provenance.values()), "degraded path")
        require(e._ATTEST_BRIDGE.real_available, "missing verifier")
        checked = v.sophron_report["checked_observation"]
        require(v.passed and v.tas_local_validation["valid"] and v.l4_closure["closure_complete"], "unclosed")
        require(same_json(checked["findings"], d.vita_state["tas_hazard_map"]), "loss in transit")
        require(checked["disposition"] == event["pre_guard"], "wrong phase")
        require(checked["findings"]["receipt"] == d.council.receipt.sha256, "unbound decision")
        adapter = e.CerSophronTelemetryAdapter()
        # Deliberately contradict local validation while retaining a live SOPHRON result.
        with patch.object(e, "validate_cer_export", return_value={
                "valid":False, "violations":["synthetic failure"], "records_processed":5}):
            failed = book.assemble(a)
            failure = failed.cer_bundle.sophron_validation
            require(failure.sophron_report["ok"] and not failure.passed and
                    not failure.l4_closure["closure_complete"] and failure.validation_status == "FAILED" and
                    failed.adapter_provenance["cer_bundle"].value != "REAL", "failed check passed")
        # A substituted observation must not gain authority from a well-formed report.
        v.sophron_report["checked_observation"]["findings"]["minority_reports"].append("substitution")
        with patch.object(adapter, "_run_sophron_adapter", return_value=(v.sophron_report,"")):
            mismatch = adapter.collect(a, event["pre_guard"], findings=d.vita_state["tas_hazard_map"])
            require(not mismatch.sophron_validation.passed, "substitution passed")
    else:
        require(d.integration_mode_report.mode.value != "all-real", "missing source reported live")
        if case == "ATTEST_AGENT_CONLANG_SRC":
            require(not e._ATTEST_BRIDGE.real_available, "unavailable verifier reported live")
        elif case == "MEANING_ASSAY_SRC":
            require(d.adapter_provenance["warrant"].value != "REAL", "missing warrant")
        elif case == "ETHICS_COUNCIL_SRC":
            require(d.runtime_disposition.value == "HALT" and d.adapter_provenance["tas"].value != "REAL",
                    "stub council admitted")
        else:
            require(not v.passed and d.adapter_provenance["cer_bundle"].value != "REAL", "missing telemetry")
    print(json.dumps({"profile":case, "decision":d.runtime_disposition.value, "validation":v.validation_status,
                      "mode":d.integration_mode_report.mode.value, "replayed":True, "storage":"sqlite_full"}))


if __name__ == "__main__":
    check(sys.argv[1])
