import json
from itertools import product

import pytest

from trusted_runtime.integration import engine as e
from trusted_runtime.integration.governance import replay_guard, same_json
from trusted_runtime.integration.l4_closure import evaluate_l4_closure
from trusted_runtime.integration.l4_evidence import build_sophron_validation_envelope
from trusted_runtime.shared.enums import AdapterProvenance as Source
from trusted_runtime.shared.models import CouncilAssessment, ProposedAction, ReceiptRef
from trusted_runtime.shared.receipts import sha256_hex


def test_routes_and_gate_minimum(monkeypatch):
    adapter = e.TrustworthyAgentStackAdapter()
    original = e.council_gates
    for task, cutoff in [("research", 0), ("reminder", 1), ("production", 2)]:
        for score, stop, dispute, minority, dense, real in product(
                [.69, .70, .71], *[(False, True)] * 5):
            findings = CouncilAssessment(
                decision_id="r", receipt=ReceiptRef(sha256="source"), irreversibility_score=score,
                suspension_triggers=["stop"] if stop else [], contested=dispute,
                hazards=["a","b","c"] if dense else [], minority_reports=["dissent"] if minority else [],
                adapter_provenance=Source.REAL if real else Source.STUB)
            action = ProposedAction(id="r", description=task)
            floor = 2 if stop or score > .7 else int(score == .7 or dispute or minority or dense)
            for gates in (None, original):
                monkeypatch.setattr(e, "council_gates", gates)
                _, verdict, state, source = adapter.assess(action, findings)
                available = bool(gates and e.tas_classify_task and real)
                expected = max(floor, cutoff if e.tas_classify_task else 1, int(not available))
                assert verdict.value == ("PROCEED", "CONFIRM_HUMAN", "HALT")[expected]
                assert (source is Source.REAL) == available
                assert state["tas_hazard_map"]["minority_reports"] == findings.minority_reports


def test_required_check_failures():
    for local, invariant, adapter, report, linked in product([False, True], repeat=5):
        result = {"valid": local, "violations": [] if local else ["bad"], "records_processed": 4}
        reason = None if adapter else "failure"
        args = dict(tas_local_validation=result, sophron_report={"ok":report}, sophron_report_valid=report)
        closure = evaluate_l4_closure(**args, adapter_error=reason, provenance_hashes=["a"],
                                      state_vectors=[{"t":1}], invariants_checked=[
                                          {"status":"PASSED"}, {"status":"PASSED" if invariant else "FAILED"}])
        envelope = build_sophron_validation_envelope(
            **args, sophron_signals={}, sophron_stdout="", l4_closure=closure,
            degradation_reason=reason, receipt_linkage=linked, tas_closure_referenced=True)
        assert closure["closure_complete"] == (local and invariant and adapter and report)
        assert envelope.passed == (local and invariant and adapter and report and linked)
        assert (envelope.validation_status == "VALIDATED") == envelope.passed
        if not local or not invariant:
            assert envelope.validation_status == "FAILED"


def test_strict_comparison():
    assert same_json({"s":[0.0]}, {"s":[0]})
    assert not same_json({"s":[False]}, {"s":[0]})
    assert not same_json({"s":[]}, {})


def test_round_trip_and_substitution():
    d = e.assemble_execution_decision(ProposedAction(id="case", description="research governance"))
    event = json.loads(json.dumps(d.vita_state["guard_event"]))
    digest = d.vita_state["guard_digest"]
    assert replay_guard(event, digest) == d.runtime_disposition
    event["final"] = "HALT" if event["final"] != "HALT" else "PROCEED"
    for fingerprint in (digest, sha256_hex(event)):
        with pytest.raises(ValueError):
            replay_guard(event, fingerprint)
    event["policy"] = "unrecognized"
    with pytest.raises(ValueError):
        replay_guard(event, sha256_hex(event))


def test_weaker_adapter_cannot_erase_a_stop(monkeypatch):
    def weak(findings):
        findings["suspension_triggers"].clear()
        return dict.fromkeys(("suspension","irreversibility","contested","minority","hazards"), "pass")
    monkeypatch.setattr(e, "council_gates", weak)
    a = ProposedAction(id="test", description="research")
    c = CouncilAssessment(decision_id=a.id, receipt=ReceiptRef(sha256="original"),
                          suspension_triggers=["open stay"], adapter_provenance=Source.REAL)
    _, result, state, provenance = e.TrustworthyAgentStackAdapter().assess(a,c)
    assert result.value == "HALT"
    assert state["tas_hazard_map"]["suspension_triggers"] == ["open stay"]
    assert provenance is not Source.REAL
