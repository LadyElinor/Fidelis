"""Controlled authorization and denied retries, including partial installations."""
import json
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
import pytest

from trusted_runtime.integration import engine as e
from trusted_runtime.integration.availability import (
    real_telemetry_stack_available, meaning_assay_available, attest_agent_conlang_available,
)
from trusted_runtime.integration.governance import replay_guard, strict_object, same_json


def proposal(key="test-reservation"):
    return e.ProposedAction(
        id="reservation", description="research governance", action_scope="network_fetch",
        exact_approval_identity="owner", idempotency_key=key,
        exact_approval_target=dict(connector="synthetic", destination="local", arguments={"id": "t"}),
        context={"meaning_case_key": "kor", "repo": ".", "changed_files": ["README.md"]},
    )


def test_missing_warrant_never_confers_authority(monkeypatch):
    monkeypatch.setattr(e, "analyze", None)
    executor = Mock()
    monkeypatch.setattr(e, "_RUNTIME_EXECUTOR", executor)
    check = Mock(return_value=True)
    d = e.assemble_execution_decision(proposal(), authorize_reservation=check)
    assert d.reconciliation is None and d.warrant.adapter_provenance.value != "REAL"
    assert d.runtime_disposition != e.RuntimeDisposition.PROCEED
    check.assert_not_called()
    executor.reserve_idempotency.assert_not_called()


def test_one_atomic_winner_per_epoch():
    e.clear_idempotency_registry()
    keys = [" shared ", "shared"] * 32
    with ThreadPoolExecutor(max_workers=8) as pool:
        duplicates = list(pool.map(lambda k: e._register_idempotency_key_once(k, consequential=True), keys))
    assert duplicates.count(False) == 1 and duplicates.count(True) == 63


@pytest.mark.parametrize("durable", [False, True])
def test_duplicate_idempotency_key_halts_consequential_reuse(monkeypatch, durable, tmp_path):
    if not (real_telemetry_stack_available() and meaning_assay_available() and attest_agent_conlang_available()):
        pytest.skip("requires real telemetry, meaning-assay and Attest")
    # Synthetic positive council and ingress verdict. Keep the real policy,
    # receipt validators, warrant, reservation and replay code in the test.
    e.clear_idempotency_registry()
    monkeypatch.setattr(e.EthicsCouncilAdapter, "assess", lambda self, a: e.CouncilAssessment(
        decision_id=a.id, receipt=e.ReceiptRef(sha256="source"),
        adapter_provenance=e.AdapterProvenance.REAL, irreversibility_score=0.1))
    verify = e._ATTEST_BRIDGE.verify_for_runtime
    monkeypatch.setattr(e._ATTEST_BRIDGE, "verify_for_runtime", lambda *a, **kw:
                        verify(*a, **kw).model_copy(update={"decision_effect": "PASS", "hard_fail": []}))
    action = proposal()
    binding = e.canonical_action_digest(action)
    approved = lambda intent: intent.authorization_binding_digest == binding
    if durable:
        from trusted_runtime.delivery import DurableExecutor, initialize
        from trusted_runtime.export import compact_verifier_provenance_summary
        from trusted_runtime.integration.report import render_markdown_report
        path = tmp_path / "decisions.db"
        ledger = initialize(path)
        def backend():
            return DurableExecutor(path, ledger, "local", "office",
                                   authorize=lambda op, t, who: t.binding == binding,
                                   verify=lambda _: False)
    executor = Mock(wraps=backend() if durable else e.StubRuntimeExecutor())
    monkeypatch.setattr(e, "_RUNTIME_EXECUTOR", executor)
    for check in (None, lambda _: False, lambda _: 1, lambda _: 1 / 0):
        d = e.assemble_execution_decision(action, authorize_reservation=check)
        assert d.runtime_disposition.value == "CONFIRM_HUMAN"
        assert d.vita_state["idempotency"]["reservation_attempted"] is False
    executor.reserve_idempotency.assert_not_called()
    for result, status in [("PROCEED", "reserved"), ("HALT", "duplicate")]:
        d = e.assemble_execution_decision(action, authorize_reservation=approved)
        assert d.runtime_disposition.value == result
        assert d.vita_state["attest_bridge"]["exact_approval_commit_artifact"]["runtime_disposition"] == result
        event = d.vita_state["guard_event"]
        assert event["reservation"]["status"] == status
        if durable:
            assert backend().read(action.idempotency_key).binding == binding
            assert len(backend().history(action.idempotency_key)) == 1
            assert event["reservation"]["ledger"] == ledger
            assert "shared SQLite ledger" in render_markdown_report(d)
            assert compact_verifier_provenance_summary(d)["idempotency_posture"]["durability"] == "sqlite_full"
        for _ in range(8):
            assert replay_guard(event, d.vita_state["guard_digest"]) == d.runtime_disposition
    assert executor.reserve_idempotency.call_count == 2
    e.clear_idempotency_registry()


@pytest.mark.parametrize("text", ['[]', '{"v":NaN}', '{"x":1e999}', '{"a":{"stop":true,"stop":false}}', '{'])
def test_ambiguous_or_malformed_wire_rejected(text):
    with pytest.raises(ValueError):
        strict_object(text)


def test_loss_or_substitution_is_detected():
    original = {"schema": "council-findings/v1", "suspension_triggers": ["open stay"],
                "minority_reports": ["m1"], "contested": True, "decision_id": "case"}
    for key in original:
        altered = original.copy()
        del altered[key]
        assert not same_json(original, strict_object(json.dumps(altered)))
    assert not same_json(original, strict_object(json.dumps(dict(original, contested=1))))
