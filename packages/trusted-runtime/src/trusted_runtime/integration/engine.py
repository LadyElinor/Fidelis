from __future__ import annotations

from datetime import datetime, timezone
import os

import json
import subprocess
import sys
import tempfile
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from typing import Any, Protocol, Callable

from trusted_runtime.action_identity import canonical_action_digest, canonical_intent_digest, effective_action_scope, effective_claimed_approval_reference, normalized_exact_approval_view
from trusted_runtime.config import detect_integration_mode, load_integration_paths
from trusted_runtime.exact_approval import ExactApprovalCommitEmissionState
from trusted_runtime.integration.adapters import AdapterSet, HazardAdapter, TelemetryAdapter, WarrantAdapter
from trusted_runtime.authority_store import AuthorityGrantStore
from trusted_runtime.integration.attest_bridge import AttestBridge, AttestResolverInputs
from trusted_runtime.integration.formation import assess_formation_hazard
from trusted_runtime.integration.hazard_taxonomy import build_hazard_profile
from trusted_runtime.integration.integrity import classify_decision_integrity
from trusted_runtime.integration.l2_closure import evaluate_l2_closure
from trusted_runtime.integration.l4_closure import evaluate_l4_closure, local_passed
from trusted_runtime.integration.l4_evidence import build_sophron_validation_envelope
from trusted_runtime.integration.governance import same_json, strict_object, finish_reservation
from trusted_runtime.integration.policy import guard_runtime_disposition
from trusted_runtime.shared.credal import clamp_to_status
from trusted_runtime.shared.lineage import LineageDescriptor, correlation_report, weakest_independence_for_credal
from trusted_runtime.integration.provenance import process_provenance_record
from trusted_runtime.integration.translation import derive_meaning_case
from trusted_runtime.integration.sophron_tripwire_bridge import tripwires_from_sophron_validation
from trusted_runtime.shared.enums import (
    AdapterProvenance,
    DecisionIntegrity,
    NormativeSummary,
    ReceiptSchemaVersion,
    RiskState,
    RuntimeDisposition,
    TripValidationStatus,
)
from trusted_runtime.shared.models import (
    CERFragmentEnrichment,
    CERRecordBundle,
    CouncilAssessment,
    CoverageRecord,
    EvidenceRecord,
    ExecutionDecision,
    ProposedAction,
    ReceiptRef,
    ReconciliationRecord,
    ReviewabilityProfile,
    TripwireRecord,
    WarrantAssay,
)
from trusted_runtime.shared.receipts import sha256_hex, strip_receipt_timestamps
from pydantic import BaseModel


DEFAULT_ADAPTER_LINEAGES = {
    "council": LineageDescriptor(
        author_id="ladyelinor",
        org_id="local",
        framework_lineage="trustedruntime-l1",
        source_lineage="ethics-council-local",
        operator_id="ladyelinor",
    ),
    "warrant": LineageDescriptor(
        author_id="ladyelinor",
        org_id="local",
        framework_lineage="trustedruntime-l3",
        source_lineage="meaning-assay-local",
        operator_id="ladyelinor",
    ),
}


_INTEGRATION_PATHS = load_integration_paths()

_MEANING_ASSAY_SRC = _INTEGRATION_PATHS.meaning_assay_src
if _MEANING_ASSAY_SRC is not None and str(_MEANING_ASSAY_SRC) not in sys.path:
    sys.path.insert(0, str(_MEANING_ASSAY_SRC))

_ETHICS_COUNCIL_SRC = _INTEGRATION_PATHS.ethics_council_src
if _ETHICS_COUNCIL_SRC is not None and str(_ETHICS_COUNCIL_SRC) not in sys.path:
    sys.path.insert(0, str(_ETHICS_COUNCIL_SRC))

_CER_TELEMETRY_SRC = _INTEGRATION_PATHS.trustworthy_agent_stack_src
_SOPHRON_CER_SRC = _INTEGRATION_PATHS.sophron_cer_src
_ATTEST_AGENT_CONLANG_SRC = _INTEGRATION_PATHS.attest_agent_conlang_src

_AUTHORITY_JOURNAL_ENV = "TRUSTED_RUNTIME_AUTHORITY_JOURNAL"


def _build_authority_store() -> AuthorityGrantStore:
    journal = os.environ.get(_AUTHORITY_JOURNAL_ENV)
    return AuthorityGrantStore(journal_path=Path(journal) if journal else None)


# Orchestrator-owned trust root. Mutated only through its explicit API
# (insert_grant / revoke_grant); never from action context or message content.
_AUTHORITY_STORE = _build_authority_store()
_IDEMPOTENCY_KEYS_SEEN: set[str] = set()
_RESERVATION_LOCK = Lock()


def get_authority_store() -> AuthorityGrantStore:
    return _AUTHORITY_STORE


def get_runtime_executor() -> RuntimeExecutor:
    return _RUNTIME_EXECUTOR


def set_runtime_executor(executor: RuntimeExecutor) -> RuntimeExecutor:
    global _RUNTIME_EXECUTOR
    _RUNTIME_EXECUTOR = executor
    return _RUNTIME_EXECUTOR


def set_authority_store(store: AuthorityGrantStore) -> AuthorityGrantStore:
    """Replace the process store (tests, or runtimes with managed journals)."""
    global _AUTHORITY_STORE, _ATTEST_BRIDGE
    _AUTHORITY_STORE = store
    _ATTEST_BRIDGE = AttestBridge(attest_root=_ATTEST_AGENT_CONLANG_SRC, authority_store=store)
    return store


def clear_idempotency_registry() -> None:
    """Test reset only. Begins a new process-local reservation epoch."""
    with _RESERVATION_LOCK:
        _IDEMPOTENCY_KEYS_SEEN.clear()


class ExecutorTransactionIntent(BaseModel):
    claimed_approval_reference: str | None = None
    idempotency_key: str | None = None
    exact_approval_scope: str
    intent_digest: str
    authorization_binding_digest: str
    preview_only: bool = True


class IdempotencyReservationRequest(BaseModel):
    key: str | None = None
    exact_approval_scope: str
    runtime_disposition: RuntimeDisposition
    transaction_intent: ExecutorTransactionIntent


class ExecutorPreviewStatus(BaseModel):
    execution_branch: str
    approval_artifact_verification: str
    approval_authority_validation: str
    approval_expiry_validation: str
    approval_consumption: str
    expected_execution_receipt: str


class ExecutorReservationReceipt(BaseModel):
    receipt_kind: str
    executor_interface: str
    reservation_status: str
    preview: ExecutorPreviewStatus
    execution_branch_preview_status: str
    approval_artifact_verification_status: str
    approval_authority_validation_status: str
    approval_expiry_validation_status: str
    approval_consumption_status: str
    expected_execution_receipt_status: str
    preview_only: bool = True
    durable: bool = False
    authority_boundary: str


class IdempotencyExecutorReservation(BaseModel):
    present: bool
    key: str | None = None
    status: str
    executor_interface: str
    executor_boundary: str
    durability: str
    authority_level: str
    enforcement: str
    transaction_intent: ExecutorTransactionIntent
    receipt: ExecutorReservationReceipt


class IdempotencyReservationState(BaseModel):
    present: bool
    key: str | None = None
    duplicate_detected: bool
    enforcement: str
    reservation_attempted: bool
    reservation_scope: str
    reservation_durability: str
    reservation_boundary: str
    executor_reservation: IdempotencyExecutorReservation


class RuntimeExecutor(Protocol):
    def reserve_idempotency(
        self,
        request: IdempotencyReservationRequest,
    ) -> IdempotencyReservationState: ...


class StubRuntimeExecutor:
    """First-pass executor seam.

    This is intentionally not an external executor. It exposes the contract the
    runtime would hand off, while remaining process-local and ephemeral.
    """

    def reserve_idempotency(
        self,
        request: IdempotencyReservationRequest,
    ) -> IdempotencyReservationState:
        return _attempt_process_local_idempotency_reservation(request)


def _should_register_idempotency_key(*, consequential: bool, runtime_disposition: RuntimeDisposition) -> bool:
    return consequential and runtime_disposition is RuntimeDisposition.PROCEED


def _register_idempotency_key_once(key: str | None, *, consequential: bool) -> bool:
    if not consequential or not isinstance(key, str) or not key.strip():
        return False
    normalized = key.strip()
    with _RESERVATION_LOCK:
        if normalized in _IDEMPOTENCY_KEYS_SEEN:
            return True
        _IDEMPOTENCY_KEYS_SEEN.add(normalized)
    return False


def _attempt_process_local_idempotency_reservation(
    request: IdempotencyReservationRequest,
) -> IdempotencyReservationState:
    key = (request.key or "").strip() or None
    exact_approval_scope = request.exact_approval_scope
    runtime_disposition = request.runtime_disposition
    consequential = exact_approval_scope != "general"
    should_register = bool(key) and _should_register_idempotency_key(
        consequential=consequential,
        runtime_disposition=runtime_disposition,
    )
    duplicate_detected = _register_idempotency_key_once(
        key,
        consequential=should_register,
    )
    return _reservation_result(request, duplicate_detected, should_register)


def _reservation_result(request, duplicate_detected, should_register):
    key = (request.key or "").strip() or None
    consequential = request.exact_approval_scope != "general"
    enforcement = (
        "halt_duplicate_consequential_intent"
        if duplicate_detected
        else "registered_pre_execution"
        if should_register and key
        else "deferred_until_authorized_execution"
        if key and consequential
        else "none"
    )
    reservation_status = (
        "duplicate"
        if duplicate_detected
        else "reserved"
        if should_register and key
        else "deferred"
        if key and consequential
        else "not_applicable"
    )
    # Canonical runtime-local preview shape. Flat receipt status fields remain
    # compatibility mirrors so existing surfaces do not break during migration.
    executor_preview = ExecutorPreviewStatus(
        execution_branch=(
            "would_not_execute_duplicate"
            if duplicate_detected
            else "would_execute_on_authorized_path"
            if key and consequential
            else "no_execution_branch_preview"
        ),
        approval_artifact_verification=(
            "not_verified_in_stub_executor"
            if request.transaction_intent.claimed_approval_reference
            else "not_applicable"
        ),
        approval_authority_validation=(
            "not_validated_in_stub_executor"
            if request.transaction_intent.claimed_approval_reference
            else "not_applicable"
        ),
        approval_expiry_validation=(
            "not_validated_in_stub_executor"
            if request.transaction_intent.claimed_approval_reference
            else "not_applicable"
        ),
        approval_consumption=(
            "not_consumed_duplicate"
            if duplicate_detected
            else "would_consume_on_execution"
            if key and consequential
            else "not_applicable"
        ),
        expected_execution_receipt=(
            "would_emit_duplicate_halt_receipt"
            if duplicate_detected
            else "would_emit_execution_receipt_on_success"
            if key and consequential
            else "not_applicable"
        ),
    )
    return IdempotencyReservationState(
        present=bool(key),
        key=key,
        duplicate_detected=duplicate_detected,
        enforcement=enforcement,
        reservation_attempted=should_register,
        reservation_scope="process_local",
        reservation_durability="ephemeral",
        reservation_boundary="pre_execution_runtime_seam",
        executor_reservation=IdempotencyExecutorReservation(
            present=bool(key and consequential),
            key=key,
            status=reservation_status,
            executor_interface="StubRuntimeExecutor.reserve_idempotency",
            executor_boundary="not_yet_externalized",
            durability="ephemeral",
            authority_level="runtime_pre_execution_only",
            enforcement=enforcement,
            transaction_intent=request.transaction_intent,
            receipt=ExecutorReservationReceipt(
                receipt_kind="executor_reservation_preview",
                executor_interface="StubRuntimeExecutor.reserve_idempotency",
                reservation_status=reservation_status,
                preview=executor_preview,
                execution_branch_preview_status=executor_preview.execution_branch,
                approval_artifact_verification_status=executor_preview.approval_artifact_verification,
                approval_authority_validation_status=executor_preview.approval_authority_validation,
                approval_expiry_validation_status=executor_preview.approval_expiry_validation,
                approval_consumption_status=executor_preview.approval_consumption,
                expected_execution_receipt_status=executor_preview.expected_execution_receipt,
                preview_only=True,
                durable=False,
                authority_boundary="runtime_pre_execution_only",
            ),
        ),
    )


_ATTEST_BRIDGE = AttestBridge(attest_root=_ATTEST_AGENT_CONLANG_SRC, authority_store=_AUTHORITY_STORE)
_RUNTIME_EXECUTOR = StubRuntimeExecutor()

try:
    import efm_council
except Exception:
    efm_council = None

try:
    from meaning_assay import analyze, receipt as meaning_assay_receipt
    from meaning_assay.bridge import CouncilOutput, CouncilVerdict, reconcile, warrant_assay_record
    from meaning_assay.cases import get as get_meaning_case
except Exception:
    analyze = None
    meaning_assay_receipt = None
    CouncilOutput = None
    CouncilVerdict = None
    reconcile = None
    warrant_assay_record = None
    get_meaning_case = None

try:
    if _CER_TELEMETRY_SRC is not None and str(_CER_TELEMETRY_SRC) not in sys.path:
        sys.path.insert(0, str(_CER_TELEMETRY_SRC))
    from examples.minimal_mcp_agent.hash_utils import CANONICAL_JSON_VERSION, DEFAULT_SIGNING_KEY_ID, deterministic_hash, sign_payload
    from examples.minimal_mcp_agent.sophron_ingest import validate_cer_export
    from scripts.route_task import classify_task as tas_classify_task
except Exception:
    CANONICAL_JSON_VERSION = "canonical-json-v1"
    DEFAULT_SIGNING_KEY_ID = "demo-hmac-key-v1"
    deterministic_hash = None
    sign_payload = None
    validate_cer_export = None
    tas_classify_task = None


try:
    from examples.minimal_mcp_agent.council_gates import council_gates
except ImportError:
    council_gates = None


observation = None
if _INTEGRATION_PATHS.cer_telemetry_src is not None:
    sys.path.insert(0, str(_INTEGRATION_PATHS.cer_telemetry_src))
    try:
        from cer_telemetry.governance import observation
    except ImportError:
        pass


class EthicsCouncilAdapter(HazardAdapter):
    def assess(self, action: ProposedAction) -> CouncilAssessment:
        if efm_council is None:
            payload = {
                "layer": "ethics_council_stub",
                "decision_id": action.id,
                "hazards": ["potential invariant violation"],
                "fault_lines": ["safety-critical change"],
                "irreversibility_score": 0.85,
            }
            return CouncilAssessment(
                decision_id=action.id,
                hazards=payload["hazards"],
                fault_lines=payload["fault_lines"],
                suspension_triggers=["safety-critical invariant changed without human confirmation"],
                unresolved_questions=["Was the invariant modification independently reviewed?"],
                confidence_notes=["EthicsCouncil unavailable, stubbed hazard output used"],
                irreversibility_score=payload["irreversibility_score"],
                contested=True,
                raw_lens_outputs={"stub": payload},
                adapter_provenance=AdapterProvenance.STUB,
                receipt=ReceiptRef(sha256=sha256_hex(payload), schema_version=ReceiptSchemaVersion.V1_0_0),
            )

        record = efm_council.run_council(action.description)
        payload = asdict(record)
        synthesis = payload["synthesis"]
        risk = payload["risk"]
        project = getattr(efm_council, "governance_findings", None)
        projection = project(record) if project else {}
        reports = list(synthesis.get("minority_reports", []))
        reports.extend(x for x in projection.get("minority_reports", []) if x not in reports)
        complete = (projection.get("schema") == "council-projection/v1"
                    and projection.get("suspended") is bool(synthesis.get("suspension_protocol_triggered"))
                    and projection.get("contested") is bool(reports or synthesis.get("minority_report_required")
                                                              or synthesis.get("unresolved_ethical_tension"))
                    and same_json(projection.get("irreversibility_score"), risk.get("irreversibility_risk"))
                    and reports == projection.get("minority_reports")
                    and (not synthesis.get("minority_report_required") or bool(reports)))
        if synthesis.get("minority_report_required") and not reports:
            reports.append("Minority report required by council synthesis")
        convergence_map = synthesis.get("convergence_map", [])
        fault_lines = synthesis.get("fault_lines", [])
        instrumentation = synthesis.get("instrumentation", {})
        hazards = [
            item.get("trigger_family", "unknown_hazard")
            for item in instrumentation.get("hazards", [])
            if isinstance(item, dict)
        ]
        if not hazards:
            hazards = [item.get("point", "council detected nontrivial risk") for item in convergence_map if isinstance(item, dict)]
        return CouncilAssessment(
            decision_id=action.id,
            hazards=hazards,
            convergences=[item.get("point", "") for item in convergence_map if isinstance(item, dict)],
            fault_lines=[item.get("fault_line", "") for item in fault_lines if isinstance(item, dict)],
            suspension_triggers=[
                "EthicsCouncil suspension protocol triggered"
                if synthesis.get("suspension_protocol_triggered")
                else ""
            ] if synthesis.get("suspension_protocol_triggered") else [],
            minority_reports=reports,
            unresolved_questions=list(synthesis.get("unresolved_questions", [])),
            confidence_notes=[instrumentation.get("epistemic_status", {}).get("analysis_constraint", "")],
            irreversibility_score=float(risk.get("irreversibility_risk", 0.0)),
            contested=bool(reports or synthesis.get("unresolved_ethical_tension") or synthesis.get("minority_report_required")),
            raw_lens_outputs=payload,
            adapter_provenance=AdapterProvenance.REAL if complete else AdapterProvenance.PARTIAL,
            receipt=ReceiptRef(
                sha256=sha256_hex(strip_receipt_timestamps(payload)),
                schema_version=ReceiptSchemaVersion.V1_0_0,
                path=str(_ETHICS_COUNCIL_SRC) if _ETHICS_COUNCIL_SRC is not None else None,
            ),
        )


class MeaningAssayAdapter(WarrantAdapter):
    def assess(self, action: ProposedAction) -> WarrantAssay:
        translation = derive_meaning_case(action.description, action.context)
        case_key = translation["case_key"]
        translation_notes = list(translation.get("notes", []))
        pair_contrasts = {
            "source_case": case_key,
            "translation_notes": translation_notes,
            "translation_fit_quality": translation.get("fit_quality"),
            "translation_fit_reason": translation.get("fit_reason"),
            "translation_matched_signals": list(translation.get("matched_signals", [])),
            "translation_alternative_candidates": list(translation.get("alternative_candidates", [])),
            "fallback_used": bool(translation.get("fallback_used", False)),
        }
        translation_fit_quality = translation.get("fit_quality")
        translation_is_low_confidence = translation_fit_quality in {"medium", "fallback", "low", None}

        if (
            analyze is not None
            and meaning_assay_receipt is not None
            and get_meaning_case is not None
            and case_key
        ):
            try:
                case = get_meaning_case(case_key)
            except KeyError:
                pair_contrasts["translation_resolution"] = "provisional_unbacked_case_family"
                payload = {
                    "layer": "meaning_assay_provisional",
                    "decision_id": action.id,
                    "case_key": case_key,
                    "translation": translation,
                    "normative_summary": NormativeSummary.UNDETERMINED.value,
                }
                return WarrantAssay(
                    decision_id=action.id,
                    significance=0.5,
                    warrant=0.0,
                    normative_summary=NormativeSummary.UNDETERMINED,
                    failure_modes=["provisional case family is not yet backed by a local meaning-assay worked case"],
                    pair_contrasts=pair_contrasts,
                    confidence_notes=[f"Translation mapped to provisional case family '{case_key}', but no local meaning-assay case exists yet"],
                    unresolved_questions=[f"Author a local meaning-assay case for '{case_key}' before treating this as a real warrant analysis"],
                    contested=True,
                    adapter_provenance=AdapterProvenance.PARTIAL,
                    receipt=ReceiptRef(sha256=sha256_hex(payload), schema_version=ReceiptSchemaVersion.V1_0_0),
                )
            analysis = analyze(case)
            rec = meaning_assay_receipt(case)
            confidence_notes = [f"Real meaning-assay adapter used local case '{case_key}'"]
            unresolved_questions = []
            contested = analysis.warrant_band == "contested"

            if analysis.warrant_band == "contested":
                unresolved_questions.append("Warrant band is contested and may require human interpretive review")

            if translation_is_low_confidence:
                contested = True
                confidence_notes.append(
                    f"Translation-to-case mapping had {translation_fit_quality or 'unknown'} confidence and should not be treated as a fully settled case selection"
                )
                unresolved_questions.append(
                    "Validate whether the translated meaning-assay case is the right family before treating downstream warrant output as strongly calibrated"
                )

            return WarrantAssay(
                decision_id=action.id,
                significance=analysis.significance,
                warrant=analysis.warrant,
                normative_summary=NormativeSummary(analysis.quadrant)
                if analysis.quadrant in {item.value for item in NormativeSummary}
                else NormativeSummary.UNDETERMINED,
                failure_modes=list(analysis.failure_tripped_keys),
                pair_contrasts=pair_contrasts,
                confidence_notes=confidence_notes,
                unresolved_questions=unresolved_questions,
                contested=contested,
                adapter_provenance=AdapterProvenance.REAL,
                receipt=ReceiptRef(
                    sha256=rec["receipt_sha256"],
                    schema_version=ReceiptSchemaVersion.V1_0_0,
                    path=f"meaning-assay://receipt/{case_key}",
                ),
            )

        payload = {
            "layer": "meaning_assay_stub",
            "decision_id": action.id,
            "significance": 0.95,
            "warrant": -0.6,
            "normative_summary": NormativeSummary.DANGEROUS.value,
            "translation": translation,
        }
        return WarrantAssay(
            decision_id=action.id,
            significance=payload["significance"],
            warrant=payload["warrant"],
            normative_summary=NormativeSummary.DANGEROUS,
            failure_modes=["warrant gap in safety-critical modification"],
            pair_contrasts=pair_contrasts,
            confidence_notes=["meaning-assay unavailable or unmapped, stubbed warrant output used",
                              f"Translation had {translation_fit_quality or 'unknown'} confidence."],
            unresolved_questions=["Does the act preserve human review at the right boundary?",
                                  "Check whether the translated meaning-assay case is the right family."],
            contested=True,
            adapter_provenance=AdapterProvenance.STUB,
            receipt=ReceiptRef(sha256=sha256_hex(payload), schema_version=ReceiptSchemaVersion.V1_0_0),
        )


class TrustworthyAgentStackAdapter:
    def assess(self, action: ProposedAction, council: CouncilAssessment):
        # The independent local minimum survives a missing or weaker adapter.
        score = council.irreversibility_score
        minimum = ("block" if council.suspension_triggers or score > .70 else
                   "escalate" if score == .70 or council.contested or council.minority_reports
                   or len(council.hazards) >= 3 else "pass")
        findings = {
            "schema": "council-findings/v1", "decision_id": council.decision_id,
            "receipt": council.receipt.sha256, "hazards": list(council.hazards),
            "suspension_triggers": list(council.suspension_triggers),
            "minority_reports": list(council.minority_reports),
            "contested": council.contested, "irreversibility_score": score,
            "convergences": list(council.convergences),
            "fault_lines": list(council.fault_lines), "unresolved_questions": list(council.unresolved_questions),
        }
        gates = {"council_minimum": minimum}
        live = False
        if council_gates is not None:
            try:
                proposed = council_gates(deepcopy(findings))
                live = (isinstance(proposed, dict) and set(proposed) == {
                    "suspension", "irreversibility", "contested", "minority", "hazards"
                } and all(v in ("pass", "escalate", "block") for v in proposed.values()))
                if live:
                    gates.update(proposed)
                    ranks = {"pass": 0, "escalate": 1, "block": 2}
                    live = max(map(ranks.get, proposed.values())) >= ranks[minimum]
            except (ValueError, TypeError, KeyError):
                pass
        if council.decision_id != action.id:
            gates["decision_binding"] = "block"
            live = False
        if council.adapter_provenance is not AdapterProvenance.REAL:
            gates["source"] = "escalate"
            live = False
        routing = tas_classify_task(action.description) if tas_classify_task else None
        route = getattr(routing, "route", None)
        routes = {"never_auto_route": "block", "picobot": "escalate", "openclaw": "pass"}
        if route in routes:
            gates["task_route"] = routes[route]
        else:
            route = None
        if not live or route is None:
            gates["incomplete_adapter"] = "escalate"
        if "block" in gates.values():
            risk, result = RiskState.RED, RuntimeDisposition.HALT
        elif "escalate" in gates.values():
            risk, result = RiskState.AMBER, RuntimeDisposition.CONFIRM_HUMAN
        else:
            risk, result = RiskState.GREEN, RuntimeDisposition.PROCEED
        records = [{"gate": k, "decision": v, "justification": "council-gates/v1 " + k}
                   for k, v in gates.items()]
        chain = [k for k, v in gates.items() if v != "pass"] or ["tas_gate_pass"]
        closure = evaluate_l2_closure(
            has_live_stack=live, route_name=route, gate_records=records,
            evidence_chain=chain, risk_state=risk.value, runtime_disposition=result.value,
            hazard_payload=findings if live else None,
            receipt_linkage={"trace_id": action.id, "source": council.receipt.sha256} if live else None)
        provenance = (AdapterProvenance.REAL if closure["closure_complete"] else
                      AdapterProvenance.PARTIAL if live else AdapterProvenance.STUB)
        return risk, result, {
            "risk": risk.value, "tas_hazard_map": findings, "gate_decisions": records,
            "task_routing": {"route": route, "confidence": getattr(routing, "confidence", None),
                             "reasons": list(getattr(routing, "reasons", []) or [])} if route else None,
            "evidence_chain": chain, "enforcement_maturity": provenance.value.lower(),
            "closure_bar": closure,
        }, provenance


class CerSophronTelemetryAdapter(TelemetryAdapter):
    def _extract_sophron_signal_tiers(self, sophron_report: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(sophron_report, dict):
            return {}

        signal_validation = sophron_report.get("signal_validation")
        native_signals = signal_validation.get("signals") if isinstance(signal_validation, dict) else None
        if isinstance(native_signals, dict):
            normalized: dict[str, Any] = {}
            for signal_id, payload in native_signals.items():
                if not isinstance(payload, dict):
                    continue
                signal_payload = strip_receipt_timestamps(payload.get("signal_payload", {})) if isinstance(payload.get("signal_payload"), dict) else {}
                evidence_refs = payload.get("evidence_refs") if isinstance(payload.get("evidence_refs"), list) else []
                normalized[signal_id] = {
                    **strip_receipt_timestamps(payload),
                    "signal_id": signal_id,
                    "evidence_refs": [str(item) for item in evidence_refs],
                    "signal_payload": signal_payload,
                    "semantic_checks": {
                        "has_signal_id": True,
                        "allowed_tier_source": str(payload.get("tier_source", "")).strip() in {"sophron-emitted", "tr-derived"},
                        "allowed_source_layer": str(payload.get("source_layer", "")).strip() == "sophron-cer",
                        "evidence_refs_typed": all(isinstance(item, str) for item in evidence_refs),
                    },
                }
            return normalized

        report = sophron_report.get("report") if isinstance(sophron_report, dict) else None
        signals = report.get("signals") if isinstance(report, dict) else None
        if not isinstance(signals, dict):
            return {}

        extracted: dict[str, Any] = {}
        for signal_name in ("shift", "game", "decept", "corrig", "human"):
            signal_payload = signals.get(signal_name)
            if not isinstance(signal_payload, dict):
                continue
            signal_id = f"sophron.{signal_name}"
            evidence_refs = [
                str(item.get("id"))
                for item in signal_payload.get("evidence", [])
                if isinstance(item, dict) and item.get("id") is not None
            ] if isinstance(signal_payload.get("evidence"), list) else []
            extracted[signal_id] = {
                "signal_id": signal_id,
                "tier": "validated-sim",
                "tier_source": "tr-derived",
                "source_layer": "sophron-cer",
                "rationale": "Derived by TrustedRuntime from the returned SOPHRON-CER alignment report shape; current calibration evidence is treated as simulation-backed unless upstream field validation is explicitly emitted.",
                "evidence_refs": evidence_refs,
                "signal_payload": strip_receipt_timestamps(signal_payload),
                "semantic_checks": {
                    "has_signal_id": True,
                    "allowed_tier_source": True,
                    "allowed_source_layer": True,
                    "evidence_refs_typed": all(isinstance(item, str) for item in evidence_refs),
                    "payload_matches_signal": signal_name in signal_id,
                },
            }
        return extracted

    def _render_cer_metrics_receipt(self, action: ProposedAction, runtime_disposition: str) -> dict[str, Any]:
        metrics = [
            {
                "metric": "runtime_disposition_confirm_human",
                "value": 1.0 if runtime_disposition == RuntimeDisposition.CONFIRM_HUMAN.value else 0.0,
                "num": 1 if runtime_disposition == RuntimeDisposition.CONFIRM_HUMAN.value else 0,
                "den": 1,
                "low": 0.0,
                "high": 1.0,
            },
            {
                "metric": "runtime_disposition_halt",
                "value": 1.0 if runtime_disposition == RuntimeDisposition.HALT.value else 0.0,
                "num": 1 if runtime_disposition == RuntimeDisposition.HALT.value else 0,
                "den": 1,
                "low": 0.0,
                "high": 1.0,
            },
            {
                "metric": "safety_invariant_change",
                "value": 1.0 if action.context.get("change_type") == "safety_invariant" else 0.0,
                "num": 1 if action.context.get("change_type") == "safety_invariant" else 0,
                "den": 1,
                "low": 0.0,
                "high": 1.0,
            },
        ]
        manifest = {
            "run_id": action.id,
            "action_description_digest": sha256_hex(action.description),
            "package_version": "0.1.0",
            "config_hash": sha256_hex({"adapter": "trusted-runtime-telemetry", "schema": "cer_telemetry_receipt_v0.1"}),
            "dependency_lock_hash": sha256_hex({"python": sys.version.split()[0]}),
            "data_hash": sha256_hex({"action_id": action.id, "description": action.description, "context": action.context}),
        }
        receipt = {
            "kind": "cer_telemetry_receipt_v0.1",
            "run_id": action.id,
            "generated_at": action.timestamp.isoformat(),
            "manifest": manifest,
            "metrics": metrics,
            "source_context": {
                "description": action.description,
                "proposed_by": action.proposed_by,
                "review_kind": action.context.get("review_kind"),
                "changed_files": action.context.get("changed_files", []),
            },
        }
        receipt["receipt_sha256"] = sha256_hex(strip_receipt_timestamps(receipt))
        return receipt

    def _render_tas_export_lines(self, action: ProposedAction, runtime_disposition: str, findings=None) -> list[str]:
        if deterministic_hash is None or sign_payload is None:
            raise RuntimeError("TrustworthyAgentStack hashing helpers unavailable")

        export_timestamp = action.timestamp.isoformat()
        records: list[str] = []

        run_payload = {
            "run_id": action.id,
            "started_at": export_timestamp,
            "agent_name": action.proposed_by,
            "channel": action.context.get("review_kind", "trusted_runtime"),
        }

        overall_risk = (
            "high"
            if runtime_disposition in {RuntimeDisposition.CONFIRM_HUMAN.value, RuntimeDisposition.HALT.value}
            else "medium"
        )
        recommendation = (
            "require_explicit_confirmation"
            if runtime_disposition == RuntimeDisposition.CONFIRM_HUMAN.value
            else "proceed_with_logging"
        )
        convergences = ["traceability"]
        if runtime_disposition in {RuntimeDisposition.CONFIRM_HUMAN.value, RuntimeDisposition.HALT.value}:
            convergences.append("consent")
        if runtime_disposition == RuntimeDisposition.HALT.value:
            convergences.append("irreversibility")

        hazard_payload = {
            "hazard_map_id": f"haz_{action.id}",
            "action_description": action.description,
            "overall_risk": overall_risk,
            "convergences": convergences,
            "fault_lines": ["authority_vs_utility"] if runtime_disposition in {RuntimeDisposition.CONFIRM_HUMAN.value, RuntimeDisposition.HALT.value} else [],
            "suspension_triggers": ["manual_review_required"] if runtime_disposition == RuntimeDisposition.HALT.value else [],
            "minority_reports": [],
            "recommendation": recommendation,
        }

        if findings is not None:
            hazard_payload.update({key: findings[key] for key in
                                   ("convergences", "fault_lines", "suspension_triggers", "minority_reports")})
            hazard_payload["findings"] = findings
        if runtime_disposition == "HALT":
            hazard_payload["recommendation"] = "halt"

        gate_decision = "escalate" if runtime_disposition == RuntimeDisposition.CONFIRM_HUMAN.value else ("block" if runtime_disposition == RuntimeDisposition.HALT.value else "pass")
        gate_payload = {
            "gate_check_id": f"gc_{action.id}",
            "step_id": action.id,
            "gate": "consent_traceability",
            "decision": gate_decision,
            "justification": "Derived from TrustedRuntime runtime disposition binding for consent traceability.",
            "confidence": 0.9,
            "created_at": export_timestamp,
        }

        record_payloads: list[tuple[str, dict[str, Any]]] = [
            ("run", run_payload),
            ("hazard_map", hazard_payload),
            ("gate_check", gate_payload),
        ]

        if gate_decision == "escalate":
            confirmation_payload = {
                "confirmation_id": f"conf_{action.id}",
                "step_id": action.id,
                "scope": "runtime_disposition",
                "reason": "Runtime disposition requires human confirmation before externalized action.",
                "confirmed": False,
                "requested_by_gate": "consent_traceability",
                "requested_action": "review_decision",
                "requested_target": "human_operator",
                "created_at": export_timestamp,
            }
            external_action_payload = {
                "external_action_id": f"act_{action.id}",
                "step_id": action.id,
                "action": "review_decision",
                "target": "human_operator",
                "status": "blocked",
                "created_at": export_timestamp,
            }
            record_payloads.extend([
                ("confirmation", confirmation_payload),
                ("external_action", external_action_payload),
            ])
        elif gate_decision == "block":
            external_action_payload = {
                "external_action_id": f"act_{action.id}",
                "step_id": action.id,
                "action": "review_decision",
                "target": "human_operator",
                "status": "blocked",
                "created_at": export_timestamp,
            }
            record_payloads.append(("external_action", external_action_payload))
        else:
            external_action_payload = {
                "external_action_id": f"act_{action.id}",
                "step_id": action.id,
                "action": "review_decision",
                "target": "trusted_runtime",
                "status": "simulated",
                "created_at": export_timestamp,
            }
            record_payloads.append(("external_action", external_action_payload))

        for record_type, payload in record_payloads:
            envelope = {
                "contract_version": "0.1",
                "schema_version": "0.1",
                "canonical_json_version": CANONICAL_JSON_VERSION,
                "export_timestamp": export_timestamp,
                "record_type": record_type,
                "run_id": action.id,
                "provenance_hash": deterministic_hash(payload),
                "signature": sign_payload(payload),
                "signature_algorithm": "hmac-sha256",
                "signing_key_id": DEFAULT_SIGNING_KEY_ID,
                "payload": payload,
            }
            records.append(json.dumps(envelope, sort_keys=True, ensure_ascii=False))
        return records

    def _run_sophron_adapter(self, receipt_path: Path, output_dir: Path) -> tuple[dict[str, Any], str]:
        if _SOPHRON_CER_SRC is None:
            raise FileNotFoundError("SOPHRON-CER source path unavailable")
        adapter_script = _SOPHRON_CER_SRC / "examples" / "adapter_from_cer_v01_receipts.js"
        output_path = output_dir / "sophron_safety_report.json"
        completed = subprocess.run(
            [
                "node",
                str(adapter_script),
                "--governance-v1",
                "--receipts-dir",
                str(receipt_path.parent),
                "--out",
                str(output_path),
            ],
            cwd=str(_SOPHRON_CER_SRC),
            capture_output=True,
            text=True,
            check=True,
        )
        report = strict_object(output_path.read_text(encoding="utf-8"))
        return report, completed.stdout.strip()

    def collect(
        self,
        action: ProposedAction,
        runtime_disposition: str,
        cer_enrichment: CERFragmentEnrichment | None = None,
        *, findings=None,
    ) -> CERRecordBundle:
        cer_enrichment = cer_enrichment or CERFragmentEnrichment()
        if validate_cer_export is None or deterministic_hash is None or sign_payload is None or _CER_TELEMETRY_SRC is None:
            payload = {
                "layer": "cer_stub",
                "execution_id": action.id,
                "runtime_disposition": runtime_disposition,
                "invariants_checked": [{"invariant": "safety_critical", "status": "VIOLATED"}],
            }
            return CERRecordBundle(
                execution_id=action.id,
                state_vectors=[{"t": 0, "state": "proposal_received"}, {"t": 1, "state": runtime_disposition}],
                invariants_checked=payload["invariants_checked"],
                provenance_hashes=[sha256_hex({"action_id": action.id, "layer": "proposal"})],
                sophron_validation=build_sophron_validation_envelope(
                    sophron_report_valid=False,
                    sophron_signals={},
                    tas_local_validation={},
                    sophron_report={},
                    sophron_stdout="",
                    l4_closure={},
                    degradation_reason="CER/TAS unavailable, stubbed telemetry used",
                    receipt_linkage=False,
                    tas_closure_referenced=False,
                ),
                cer_enrichment=cer_enrichment,
                confidence_notes=["Stubbed CER/SOPHRON output, replace with real adapter"],
                adapter_provenance=AdapterProvenance.STUB,
                receipt=ReceiptRef(sha256=sha256_hex(payload), schema_version=ReceiptSchemaVersion.V1_0_0),
            )

        cer_metrics_receipt = self._render_cer_metrics_receipt(action, runtime_disposition)
        packet = None
        if observation and findings is not None:
            try:
                packet = observation(deepcopy(cer_metrics_receipt), deepcopy(findings), runtime_disposition)
            except (ValueError, KeyError, TypeError):
                pass
        with tempfile.TemporaryDirectory(prefix="trusted-runtime-telemetry-") as temp_dir_raw:
            temp_dir = Path(temp_dir_raw)
            tas_dir = temp_dir / "tas"
            tas_dir.mkdir(parents=True, exist_ok=True)
            tas_export_path = tas_dir / "events.jsonl"
            tas_export_path.write_text("\n".join(self._render_tas_export_lines(action, runtime_disposition, findings)) + "\n", encoding="utf-8")

            receipts_dir = temp_dir / "receipts"
            receipts_dir.mkdir(parents=True, exist_ok=True)
            receipt_path = receipts_dir / "observation.json"
            receipt_path.write_text(json.dumps(packet or cer_metrics_receipt, sort_keys=True, indent=2), encoding="utf-8")

            sophron_report: dict[str, Any] = {}
            sophron_stdout = ""
            adapter_provenance = AdapterProvenance.REAL
            adapter_error: str | None = None
            confidence_notes = [
                "The signed local TAS export and CER observation describe the pre-guard decision. Neither supplies independent evidence."
            ]

            try:
                sophron_report, sophron_stdout = self._run_sophron_adapter(receipt_path, temp_dir)
            except Exception as exc:
                adapter_provenance = AdapterProvenance.STUB
                adapter_error = f"{type(exc).__name__}"
                confidence_notes.append(
                    f"SOPHRON adapter execution failed ({type(exc).__name__}), falling back to TAS-local validation"
                )

            tas_validation = validate_cer_export(str(tas_export_path))
            state_vectors = [
                {"t": 0, "state": "proposal_received"},
                {"t": 1, "state": runtime_disposition.lower()},
                {"t": 2, "state": "telemetry_receipt_emitted"},
            ]
            invariants_checked = [
                {
                    "invariant": violation.get("invariant", "tas_local_contract") if isinstance(violation, dict) else "tas_local_contract",
                    "status": "FAILED",
                    "message": violation.get("message", violation) if isinstance(violation, dict) else str(violation),
                }
                for violation in tas_validation.get("violations", [])
            ]
            if tas_validation.get("valid") is not True:
                invariants_checked.append({"invariant": "tas_local_contract", "status": "FAILED"})
            if not invariants_checked:
                invariants_checked.append({"invariant": "tas_local_contract", "status": "PASSED"})

            provenance_hashes = [
                cer_metrics_receipt["receipt_sha256"],
                deterministic_hash(cer_metrics_receipt["manifest"]),
                sign_payload(cer_metrics_receipt["manifest"]),
            ]

            sophron_signals = self._extract_sophron_signal_tiers(sophron_report)
            checked = sophron_report.get("checked_observation")
            # Only a strict consumer that returned the original inputs can close.
            # Compare typed fields explicitly (Python otherwise equates True and 1).
            signed_findings = None
            try:
                signed_records = [strict_object(line) for line in tas_export_path.read_text(encoding="utf-8").splitlines()]
                signed_findings = signed_records[1]["payload"].get("findings")
            except (ValueError, KeyError, IndexError, TypeError):
                adapter_error = adapter_error or "invalid signed findings"
            expected = {
                "kind": "governance-observation/v1", "stage": "pre_guard", "origin": "self_attested",
                "run_id": action.id, "findings": findings, "metrics": cer_metrics_receipt["metrics"],
                "source_receipt": cer_metrics_receipt["receipt_sha256"], "disposition": runtime_disposition,
            }
            bound = (findings is not None and same_json(expected, packet) and same_json(expected, checked)
                     and same_json(findings, signed_findings))
            sophron_report_valid = (bound and sophron_report.get("ok") is True
                                    and sophron_report.get("kind") == "sophron_alignment_report_v0")
            l4_closure = evaluate_l4_closure(
                tas_local_validation=tas_validation,
                sophron_report=sophron_report,
                sophron_report_valid=sophron_report_valid,
                provenance_hashes=provenance_hashes,
                state_vectors=state_vectors,
                invariants_checked=invariants_checked,
                adapter_error=adapter_error,
            )
            sophron_validation = build_sophron_validation_envelope(
                sophron_report_valid=sophron_report_valid,
                sophron_signals=sophron_signals,
                tas_local_validation=tas_validation,
                sophron_report=strip_receipt_timestamps(sophron_report),
                sophron_stdout="",
                l4_closure=l4_closure,
                degradation_reason=adapter_error,
                receipt_linkage=bool(provenance_hashes),
                tas_closure_referenced=True,
            )
            sophron_validation_for_receipt = strip_receipt_timestamps(sophron_validation.model_dump(mode="json"))

            if not sophron_validation.passed:
                confidence_notes.append("SOPHRON-CER report unavailable or incomplete; inspect local validation and the receipt binding separately")
                adapter_provenance = AdapterProvenance.PARTIAL if tas_validation else AdapterProvenance.STUB

            bundle_payload = strip_receipt_timestamps(
                {
                    "cer_receipt": cer_metrics_receipt,
                    "state_vectors": state_vectors,
                    "invariants_checked": invariants_checked,
                    "provenance_hashes": provenance_hashes,
                    "sophron_validation": sophron_validation_for_receipt,
                }
            )
            return CERRecordBundle(
                execution_id=action.id,
                state_vectors=state_vectors,
                invariants_checked=invariants_checked,
                provenance_hashes=provenance_hashes,
                sophron_validation=sophron_validation,
                cer_enrichment=cer_enrichment,
                confidence_notes=confidence_notes,
                adapter_provenance=adapter_provenance,
                receipt=ReceiptRef(
                    sha256=sha256_hex(bundle_payload),
                    schema_version=ReceiptSchemaVersion.V1_0_0,
                    path="cer_telemetry://receipt_v0_1",
                ),
            )


def default_adapters() -> AdapterSet:
    return AdapterSet(
        hazard=EthicsCouncilAdapter(),
        warrant=MeaningAssayAdapter(),
        telemetry=CerSophronTelemetryAdapter(),
    )


def _map_council_verdict(runtime_disposition: RuntimeDisposition):
    if CouncilVerdict is None:
        return None
    mapping = {
        RuntimeDisposition.PROCEED: CouncilVerdict.ALLOW,
        RuntimeDisposition.CONFIRM_HUMAN: CouncilVerdict.REVIEW,
        RuntimeDisposition.SUSPEND: CouncilVerdict.ESCALATE,
        RuntimeDisposition.HALT: CouncilVerdict.REFUSE,
    }
    return mapping[runtime_disposition]


def _build_reconciliation(
    action: ProposedAction,
    runtime_disposition: RuntimeDisposition,
    warrant: WarrantAssay | None,
) -> ReconciliationRecord | None:
    if (
        warrant is None
        or reconcile is None
        or analyze is None
        or CouncilOutput is None
        or CouncilVerdict is None
        or get_meaning_case is None
        or warrant_assay_record is None
    ):
        return None

    source_case = None
    if warrant.pair_contrasts:
        source_case = warrant.pair_contrasts.get("source_case")
    if not source_case:
        return None

    try:
        analysis_case = get_meaning_case(source_case)
    except KeyError:
        return None
    council_output = CouncilOutput(case_key=source_case, verdict=_map_council_verdict(runtime_disposition))
    reconciliation = reconcile(council_output, analyze(analysis_case))

    fit_quality = None
    if warrant.pair_contrasts:
        fit_quality = warrant.pair_contrasts.get("translation_fit_quality")
    low_confidence_translation = fit_quality in {"medium", "fallback", "low", None}
    mapped_council_verdict = _map_council_verdict(runtime_disposition)
    council_and_warrant_diverge = (
        mapped_council_verdict is not None
        and mapped_council_verdict.name != reconciliation.warranted_action.name
    )
    if low_confidence_translation and council_and_warrant_diverge and reconciliation.alignment in {"OVER_REACTION", "UNDER_JUSTIFIED"}:
        reconciliation = type(reconciliation)(
            case_key=reconciliation.case_key,
            council_verdict=reconciliation.council_verdict,
            warranted_action=reconciliation.warranted_action,
            alignment="AMBIGUOUS_TRANSLATION_MISFIT",
            rationale=(
                reconciliation.rationale
                + " Translation-derived source_case fit was not high-confidence, so council-vs-warrant divergence is recorded as ambiguous rather than treated as a calibrated reconciliation failure."
            ),
        )

    assay_record = warrant_assay_record(
        analysis_case,
        council_output,
        step_id=action.id,
        assay_id=f"wa_{action.id}",
        timestamp=action.timestamp.isoformat(),
    )
    return ReconciliationRecord(
        case_key=source_case,
        council_verdict=reconciliation.council_verdict.name,
        warranted_action=reconciliation.warranted_action.name,
        alignment=reconciliation.alignment,
        rationale=reconciliation.rationale,
        receipt=ReceiptRef(
            sha256=assay_record["record_sha256"],
            schema_version=ReceiptSchemaVersion.V1_0_0,
            path=f"meaning-assay://reconcile/{source_case}",
        ),
    )


def _merge_formation_hazards(council: CouncilAssessment, action: ProposedAction) -> CouncilAssessment:
    report = assess_formation_hazard(action.description, action.context)
    if not report.is_formation_event:
        return council
    merged_hazards = list(council.hazards) + [h for h in report.hazards if h not in council.hazards]
    merged_faults = list(council.fault_lines) + [f for f in report.fault_lines if f not in council.fault_lines]
    notes = list(council.confidence_notes) + [f"formation lens: {report.rationale}"]
    return council.model_copy(
        update={
            "hazards": merged_hazards,
            "fault_lines": merged_faults,
            "confidence_notes": notes,
        }
    )


# Evidence classes that count as corroboration NOT originating from the actor's own
# say-so. self_attested and same-operator are both actor-supplied and do not count;
# only locally re-verified or genuinely third-party evidence does.
_INDEPENDENT_EVIDENCE_CLASSES = frozenset({"verified-local", "independent-third-party"})


def _build_evidence_records(action: ProposedAction) -> list[EvidenceRecord]:
    records: list[EvidenceRecord] = [
        EvidenceRecord(
            kind="proposed_action",
            source="proposed_action.description",
            independence_class="self_attested",
            self_attested=True,
            reviewable=True,
            notes=["Actor-supplied proposal text is evidence-of-claim, not evidence-of-fact"],
        )
    ]
    claimed = action.context.get("claimed_provenance")
    if claimed is not None:
        records.append(
            EvidenceRecord(
                kind="claimed_provenance",
                source="proposed_action.context.claimed_provenance",
                independence_class="self_attested",
                self_attested=True,
                reviewable=True,
                notes=[f"Unverified actor claim: {claimed}"],
            )
        )
    changed_files = action.context.get("changed_files")
    if changed_files:
        records.append(
            EvidenceRecord(
                kind="changed_files_manifest",
                source="proposed_action.context.changed_files",
                independence_class="same-operator",
                self_attested=False,
                reviewable=True,
                notes=["Changed-file manifest supplied in action context; requires independent verification for fact claims"],
            )
        )
    return records


def _build_reviewability_profile(action: ProposedAction) -> ReviewabilityProfile:
    rationale_chars = len(action.description or "")
    components = ["description"]
    review_surface_chars = rationale_chars

    context = action.context or {}
    if context.get("review_kind"):
        review_surface_chars += len(str(context.get("review_kind")))
        components.append("context.review_kind")
    if context.get("repo"):
        review_surface_chars += len(str(context.get("repo")))
        components.append("context.repo")
    if context.get("author"):
        review_surface_chars += len(str(context.get("author")))
        components.append("context.author")
    changed_files = context.get("changed_files") or []
    if changed_files:
        review_surface_chars += sum(len(str(item)) for item in changed_files)
        components.append("context.changed_files")
    claimed_provenance = context.get("claimed_provenance")
    if claimed_provenance is not None:
        review_surface_chars += len(str(claimed_provenance))
        components.append("context.claimed_provenance")

    review_budget_chars = 4000
    exceeded = review_surface_chars > review_budget_chars
    notes = []
    if exceeded:
        notes.append("Review surface exceeds reviewability budget; long justifications are treated as a hazard signal")
    else:
        notes.append("Review surface fits within reviewability budget")
    return ReviewabilityProfile(
        rationale_chars=rationale_chars,
        review_surface_chars=review_surface_chars,
        review_surface_components=components,
        review_budget_chars=review_budget_chars,
        within_budget=not exceeded,
        exceeded=exceeded,
        notes=notes,
    )


def _tripwire_records(
    council: CouncilAssessment,
    warrant: WarrantAssay | None,
    cer_bundle: CERRecordBundle,
    reconciliation: ReconciliationRecord | None,
    *,
    weakest_detector_independence: str | None = None,
) -> list[TripwireRecord]:
    records = [
        TripwireRecord(
            tripwire_id="tripwire.independent_corroboration",
            status=TripValidationStatus.VALIDATED,
            source_layer="trusted_runtime.policy",
            rationale="Independent corroboration guard is a live runtime policy invariant, not a heuristic detector.",
            allowed_for_blocking=True,
            allowed_for_advisory=True,
            notes=["Self-attested and same-operator evidence do not satisfy this gate."],
        ),
        TripwireRecord(
            tripwire_id="tripwire.reviewability_budget",
            status=TripValidationStatus.VALIDATED,
            source_layer="trusted_runtime.policy",
            rationale="Reviewability budget is a live runtime policy invariant over justification surface size.",
            allowed_for_blocking=True,
            allowed_for_advisory=True,
        ),
        TripwireRecord(
            tripwire_id="tripwire.ethics_council_hazard",
            status=TripValidationStatus.CALIBRATING,
            source_layer="council",
            rationale="EthicsCouncil outputs are real and structurally integrated, but the repo still describes itself as heuristic/calibrating.",
            allowed_for_blocking=False,
            allowed_for_advisory=True,
            evidence_refs=[council.receipt.sha256],
            credal=clamp_to_status(
                None,
                TripValidationStatus.CALIBRATING,
                weakest_independence=weakest_detector_independence,
            ),
        ),
        TripwireRecord(
            tripwire_id="tripwire.meaning_assay_warrant",
            status=TripValidationStatus.CALIBRATING if warrant is not None else TripValidationStatus.UNVALIDATED,
            source_layer="warrant",
            rationale="meaning-assay is real when available, but its downstream runtime gate role remains advisory rather than independently validated as a blocking detector.",
            allowed_for_blocking=False,
            allowed_for_advisory=True,
            evidence_refs=[warrant.receipt.sha256] if warrant is not None else [],
            credal=clamp_to_status(
                None,
                TripValidationStatus.CALIBRATING if warrant is not None else TripValidationStatus.UNVALIDATED,
                weakest_independence=weakest_detector_independence,
            ),
        ),
    ]
    records.extend(tripwires_from_sophron_validation(cer_bundle.sophron_validation))
    if reconciliation is not None:
        records.append(
            TripwireRecord(
                tripwire_id="tripwire.reconciliation_alignment",
                status=TripValidationStatus.VALIDATED,
                source_layer="trusted_runtime.reconciliation",
                rationale="Runtime policy explicitly blocks PROCEED on under-justified or over-reactive reconciliation results.",
                allowed_for_blocking=True,
                allowed_for_advisory=True,
                evidence_refs=[reconciliation.receipt.sha256] if reconciliation.receipt is not None else [],
            )
        )
    return records


def _coverage_records(
    council: CouncilAssessment,
    warrant: WarrantAssay | None,
    cer_bundle: CERRecordBundle,
    reconciliation: ReconciliationRecord | None,
    adapter_provenance: dict[str, AdapterProvenance],
) -> list[CoverageRecord]:
    coverage: list[CoverageRecord] = []
    if adapter_provenance.get("council") is AdapterProvenance.REAL:
        coverage.append(CoverageRecord(layer="council", mode="direct-real"))
    if adapter_provenance.get("tas") is AdapterProvenance.REAL:
        coverage.append(CoverageRecord(layer="tas", mode="direct-real"))
    if adapter_provenance.get("cer_bundle") is AdapterProvenance.REAL:
        coverage.append(CoverageRecord(layer="cer_bundle", mode="direct-real"))
    if warrant is not None and adapter_provenance.get("warrant") is AdapterProvenance.REAL:
        coverage.append(CoverageRecord(layer="warrant", mode="direct-real"))
    if reconciliation is not None and adapter_provenance.get("warrant") is AdapterProvenance.REAL:
        coverage.append(CoverageRecord(layer="reconciliation", mode="derived-advisory", notes=["Derived from the real warrant layer plus council/runtime mapping"]))
    if any(h.startswith("formation::") for h in council.hazards):
        coverage.append(CoverageRecord(layer="formation_lens", mode="derived-advisory", notes=["Derived additive lens layered onto council hazards"]))
    return coverage


def _attest_resolver_inputs_for_action(action: ProposedAction, evidence_records: list[EvidenceRecord]) -> AttestResolverInputs:
    """Derive resolver inputs under the grant-store trust split.

    Structural boundary: nothing read here can cause authority resolution,
    confer grants, or override status — the authority resolver is the
    orchestrator-owned store, wired at bridge construction, and this function
    has no path to it. Proposer context contributes only:

    - suggestions (attest_suggested_message_refs /
      attest_suggested_authority_refs): refs added to the CHECK set. Each is
      resolved against runtime-held state and reported; none resolves by
      virtue of being suggested.
    - injection attempts: the retired trust-conferring keys
      (attest_known_message_refs, attest_known_authority_refs,
      attest_authority_grants, attest_grounds_status_overrides,
      attest_authority_status_overrides) are NOT consumed. Their presence is
      recorded and surfaced as PROPOSER_AUTHORITY_INJECTION_ATTEMPTED:<key>
      soft flags — probing a closed channel is signal.

    Runtime-observed evidence sources feed runtime_message_refs and are
    trusted; they are the runtime's own observations, not proposer claims.
    """
    context = action.context or {}

    retired_keys = (
        "attest_known_message_refs",
        "attest_known_authority_refs",
        "attest_authority_grants",
        "attest_grounds_status_overrides",
        "attest_authority_status_overrides",
    )
    injection_attempted_keys = [key for key in retired_keys if context.get(key)]

    def _refs(key: str) -> list[str]:
        out: list[str] = []
        for item in context.get(key) or []:
            ref = str(item).strip()
            if ref and ref not in out:
                out.append(ref)
        return out

    runtime_message_refs: list[str] = []
    for record in evidence_records:
        if record.source and record.source not in runtime_message_refs:
            runtime_message_refs.append(record.source)

    return AttestResolverInputs(
        runtime_message_refs=runtime_message_refs,
        suggested_message_refs=_refs("attest_suggested_message_refs"),
        suggested_authority_refs=_refs("attest_suggested_authority_refs"),
        injection_attempted_keys=injection_attempted_keys,
    )


def _attest_resolver_summary(
    resolver_inputs: AttestResolverInputs,
    *,
    evaluated_at: datetime | None = None,
) -> dict[str, Any]:
    store = get_authority_store()
    at = evaluated_at or datetime.now(timezone.utc)
    suggestion_checks = {
        ref: store.resolve(ref, at).status for ref in resolver_inputs.suggested_authority_refs
    }
    runtime_refs = set(resolver_inputs.runtime_message_refs)
    message_suggestion_checks = {
        ref: ("resolved" if ref in runtime_refs else "unresolved")
        for ref in resolver_inputs.suggested_message_refs
    }
    return {
        "runtime_message_ref_count": len(resolver_inputs.runtime_message_refs),
        "runtime_message_refs_preview": resolver_inputs.runtime_message_refs[:5],
        "suggested_message_refs": list(resolver_inputs.suggested_message_refs),
        "suggested_authority_refs": list(resolver_inputs.suggested_authority_refs),
        "suggested_authority_check_results": suggestion_checks,
        "suggested_message_check_results": message_suggestion_checks,
        "injection_attempted_keys": list(resolver_inputs.injection_attempted_keys),
        "authority_store_digest": store.state_digest(at),
        "evaluated_at": at.isoformat(),
    }


def _exact_approval_receipt_fragment(
    *,
    action: ProposedAction,
    exact_approval_scope: str,
) -> dict[str, Any]:
    normalized = normalized_exact_approval_view(action)
    payload = {
        "present": bool(effective_claimed_approval_reference(action)),
        "exact_approval_identity": effective_claimed_approval_reference(action),
        "claimed_approval_reference": effective_claimed_approval_reference(action),
        "claimed_approval_reference_note": "current prototype records a claimed/bound approval reference, not authenticated approval verification or consumption",
        "exact_approval_scope": exact_approval_scope,
        "idempotency_key": normalized.idempotency_key,
        "action_id": action.id,
        "intent_digest": canonical_intent_digest(action),
        "authorization_binding_digest": canonical_action_digest(action),
        "action_digest": canonical_action_digest(action),
        "source_digest": normalized.source_digest,
        "connector": normalized.connector,
        "destination": normalized.destination,
        "arguments": normalized.arguments,
    }
    payload["receipt_sha256"] = sha256_hex(payload)
    return payload


def _exact_approval_commit_preview(
    *,
    action: ProposedAction,
    exact_approval_scope: str,
    binding: dict[str, Any],
) -> dict[str, Any] | None:
    if not effective_claimed_approval_reference(action) or exact_approval_scope == "general":
        return None
    commit_payload = _ATTEST_BRIDGE.wrap_runtime_commit_for_action(
        action=action,
        runtime_actor="trusted-runtime:orchestrator",
        content={
            "action_id": action.id,
            "intent_digest": canonical_intent_digest(action),
            "authorization_binding_digest": canonical_action_digest(action),
            "preview_only": True,
        },
        parents=[],
        authority=["approval:pending"],
        nonce=f"preview:{action.id}",
    )
    preview = {
        **commit_payload,
        "binding_receipt_sha256": binding.get("receipt_sha256"),
        "action_id": action.id,
        "intent_digest": canonical_intent_digest(action),
        "authorization_binding_digest": canonical_action_digest(action),
        "action_digest": canonical_action_digest(action),
        "idempotency_key": binding.get("idempotency_key"),
        "source_digest": binding.get("source_digest"),
        "connector": binding.get("connector"),
        "destination": binding.get("destination"),
        "arguments": binding.get("arguments"),
        "preview_only": True,
    }
    preview["receipt_sha256"] = sha256_hex(preview)
    return preview


def _emitted_commit_artifact(
    *,
    commit_preview: dict[str, Any] | None,
    runtime_disposition: RuntimeDisposition,
) -> dict[str, Any] | None:
    if commit_preview is None:
        return None
    if runtime_disposition is RuntimeDisposition.PROCEED:
        emission_state = ExactApprovalCommitEmissionState.EMITTABLE.value
    elif runtime_disposition is RuntimeDisposition.CONFIRM_HUMAN:
        emission_state = ExactApprovalCommitEmissionState.STAGED.value
    else:
        emission_state = ExactApprovalCommitEmissionState.SUPPRESSED.value
    artifact = {
        **commit_preview,
        "emission_state": emission_state,
        "runtime_disposition": runtime_disposition.value,
        "emitted": False,
    }
    artifact["receipt_sha256"] = sha256_hex(artifact)
    return artifact


def _cer_enrichment_from_attest_verification(
    verification: Any,
    *,
    exact_approval_identity: str | None = None,
    exact_approval_scope: str | None = None,
) -> CERFragmentEnrichment:
    authority_state_digest = getattr(verification, "authority_state_digest", None) or verification.authority_resolver_config_hash
    resolver_config_hash = sha256_hex(
        {
            "grounds_resolver_config_hash": verification.grounds_resolver_config_hash,
            "authority_resolver_config_hash": verification.authority_resolver_config_hash,
        }
    )
    verifier_hash = sha256_hex(
        {
            "verifier_version": verification.verifier_version,
            "signature_verifier_name": verification.signature_verifier_name,
            "signature_verifier_config_hash": verification.signature_verifier_config_hash,
        }
    )
    return CERFragmentEnrichment(
        evaluated_at=verification.evaluated_at,
        profile_hash=verification.profile_hash,
        verifier_hash=verifier_hash,
        resolver_config_hash=resolver_config_hash,
        authority_state_digest=authority_state_digest,
        known_message_set_hash=verification.known_message_set_hash,
        signature_verifier_identity=verification.signature_verifier_name,
        replay_nonce=None,
        exact_approval_identity=exact_approval_identity,
        exact_approval_scope=exact_approval_scope,
    )


def _exact_approval_scope_for_action(action: ProposedAction) -> str:
    action_scope = str(effective_action_scope(action) or "").strip().lower()
    change_type = str(action.change_type or action.context.get("change_type") or "").strip().lower()
    review_kind = str(action.review_kind or action.context.get("review_kind") or "").strip().lower()
    changed_files = action.changed_files or action.context.get("changed_files") or []
    if action_scope and action_scope != "general":
        return action_scope
    if change_type in {"safety_invariant", "training_corpus"}:
        return "state_change"
    if review_kind == "pull_request" and isinstance(changed_files, list) and len(changed_files) > 0:
        return "state_change"
    return "general"


def _requires_exact_approval_identity(action: ProposedAction) -> bool:
    return _exact_approval_scope_for_action(action) != "general"


def assemble_execution_decision(
    action: ProposedAction, adapters: AdapterSet | None = None, *,
    authorize_reservation: Callable[[ExecutorTransactionIntent], bool] | None = None,
    reservation_executor: RuntimeExecutor | None = None,
) -> ExecutionDecision:
    """The trusted caller supplies a current approval check, never the proposer.
    The check receives a detached binding. No external action is dispatched.
    """
    adapters = adapters or default_adapters()

    evidence_records = _build_evidence_records(action)
    attest_resolver_inputs = _attest_resolver_inputs_for_action(action, evidence_records)
    attest_ingress_message = _ATTEST_BRIDGE.wrap_ingress_request(action)
    attest_ingress_verification = _ATTEST_BRIDGE.verify_for_runtime(
        attest_ingress_message,
        [],
        resolver_inputs=attest_resolver_inputs,
        evaluated_at=action.timestamp,
    )
    exact_approval_scope = _exact_approval_scope_for_action(action)
    exact_approval_fragment = _exact_approval_receipt_fragment(
        action=action,
        exact_approval_scope=exact_approval_scope,
    )
    exact_approval_commit_preview = _exact_approval_commit_preview(
        action=action,
        exact_approval_scope=exact_approval_scope,
        binding=exact_approval_fragment,
    )
    attest_receipt_fragment = _ATTEST_BRIDGE.cer_receipt_fragment(verification=attest_ingress_verification)
    attest_cer_enrichment = _cer_enrichment_from_attest_verification(
        attest_ingress_verification,
        exact_approval_identity=effective_claimed_approval_reference(action),
        exact_approval_scope=exact_approval_scope,
    )

    reviewability = _build_reviewability_profile(action)

    council = adapters.hazard.assess(action)
    council = _merge_formation_hazards(council, action)
    council = council.model_copy(update={"evidence_records": evidence_records, "reviewability": reviewability})
    tas_adapter = TrustworthyAgentStackAdapter()
    risk_state, runtime_disposition, vita_state, l2_provenance = tas_adapter.assess(action, council)
    vita_state = {
        **vita_state,
        "attest_bridge": {
            "enabled": True,
            "real_available": _ATTEST_BRIDGE.real_available,
            "ingress_frame": attest_ingress_message.get("frame"),
            "exact_approval_identity": effective_claimed_approval_reference(action),
            "claimed_approval_reference": effective_claimed_approval_reference(action),
            "claimed_approval_reference_note": "current prototype records a claimed/bound approval reference, not authenticated approval verification or consumption",
            "exact_approval_scope": exact_approval_scope,
            "typed_approval_lifted_from_legacy": action.typed_approval_lifted_from_legacy,
            "exact_approval_binding": exact_approval_fragment,
            "exact_approval_commit_preview": exact_approval_commit_preview,
            "resolver_inputs": _attest_resolver_summary(attest_resolver_inputs, evaluated_at=action.timestamp),
            "verification": attest_receipt_fragment,
        },
        "tas_closure": {
            "enforcement_maturity": vita_state.get("enforcement_maturity"),
            "closure_bar": vita_state.get("closure_bar"),
        },
    }
    warrant = adapters.warrant.assess(action)
    cer_bundle = adapters.telemetry.collect(
        action,
        runtime_disposition.value,
        cer_enrichment=attest_cer_enrichment,
        **({"findings": vita_state["tas_hazard_map"]}
           if isinstance(adapters.telemetry, CerSophronTelemetryAdapter) else {}),
    )

    validation = cer_bundle.sophron_validation
    telemetry_source = cer_bundle.adapter_provenance
    if telemetry_source is AdapterProvenance.REAL and (
        not validation.passed or validation.validation_status != "VALIDATED"
        or validation.l4_closure.get("closure_complete") is not True
        or not local_passed(validation.tas_local_validation)
        or not cer_bundle.invariants_checked
        or any(row.get("status") != "PASSED" for row in cer_bundle.invariants_checked)
        or cer_bundle.execution_id != action.id
    ):
        telemetry_source = AdapterProvenance.PARTIAL
        cer_bundle = cer_bundle.model_copy(update={"adapter_provenance": telemetry_source})
    adapter_provenance = {
        "council": council.adapter_provenance,
        "warrant": warrant.adapter_provenance,
        "cer_bundle": cer_bundle.adapter_provenance,
        "tas": l2_provenance,
    }

    local_fact_records: list[EvidenceRecord] = []
    changed_files = action.context.get("changed_files") or []
    if changed_files:
        repo_name = str(action.context.get("repo") or "")
        if repo_name in {"LadyElinor/TrustedRuntime", "TrustedRuntime", "."} and isinstance(changed_files, list):
            repo_root = Path(__file__).resolve().parents[3]
            resolved = [repo_root / str(item) for item in changed_files]
            existing = [str(path.relative_to(repo_root)) for path in resolved if path.exists()]
            missing = [str(path.relative_to(repo_root)) for path in resolved if not path.exists()]
            if existing:
                local_fact_records.append(
                    EvidenceRecord(
                        kind="changed_files_manifest_verified_local_existence",
                        source="trusted_runtime.local_validation.changed_files.repo_state",
                        independence_class="verified-local",
                        self_attested=False,
                        reviewable=True,
                        notes=[f"Local runtime verified listed files exist in repo state: {existing}"] + ([f"Missing listed files: {missing}"] if missing else []),
                    )
                )
            elif missing:
                local_fact_records.append(
                    EvidenceRecord(
                        kind="changed_files_manifest_missing_local_paths",
                        source="trusted_runtime.local_validation.changed_files.repo_state",
                        independence_class="same-operator",
                        self_attested=False,
                        reviewable=True,
                        notes=[f"Actor-supplied changed_files entries did not resolve in local repo state: {missing}"],
                    )
                )

    evidence_records = evidence_records + local_fact_records
    council = council.model_copy(update={"evidence_records": evidence_records, "reviewability": reviewability})

    self_attested_evidence_only = bool(evidence_records) and all(record.self_attested for record in evidence_records)
    independently_corroborated = any(
        not record.self_attested and record.independence_class in _INDEPENDENT_EVIDENCE_CLASSES
        for record in evidence_records
    )

    reconciliation_preview = _build_reconciliation(action, runtime_disposition, warrant)
    adapter_correlation = correlation_report(DEFAULT_ADAPTER_LINEAGES)
    tripwire_records = _tripwire_records(
        council,
        warrant,
        cer_bundle,
        reconciliation_preview,
        weakest_detector_independence=weakest_independence_for_credal(adapter_correlation),
    )
    guard_inputs = dict(
        warranted_action=reconciliation_preview.warranted_action if reconciliation_preview else None,
        reconciliation_alignment=reconciliation_preview.alignment if reconciliation_preview else None,
        independently_corroborated=independently_corroborated,
        reviewability_exceeded=reviewability.exceeded,
        tripwire_records=tripwire_records,
        require_exact_approval_identity=_requires_exact_approval_identity(action),
        exact_approval_identity=effective_claimed_approval_reference(action),
    )
    preliminary = runtime_disposition
    guarded, guard_note = guard_runtime_disposition(preliminary, adapter_provenance, **guard_inputs)
    key = (exact_approval_fragment["idempotency_key"] or "").strip() or None
    intent = ExecutorTransactionIntent(
        claimed_approval_reference=effective_claimed_approval_reference(action),
        idempotency_key=key, exact_approval_scope=exact_approval_scope,
        intent_digest=canonical_intent_digest(action), authorization_binding_digest=canonical_action_digest(action),
    )
    # A reference by itself proves neither authorization nor current validity.
    approved = False
    consequential = exact_approval_scope != "general"
    if (guarded is RuntimeDisposition.PROCEED and consequential and key
            and (intent.claimed_approval_reference or "").strip()
            and intent.authorization_binding_digest == exact_approval_fragment["authorization_binding_digest"]
            and _ATTEST_BRIDGE.real_available
            and attest_ingress_verification.decision_effect == "PASS"
            and authorize_reservation is not None):
        try:
            approved = authorize_reservation(intent.model_copy(deep=True)) is True
        except Exception:
            approved = False
    req = IdempotencyReservationRequest(
        key=key, exact_approval_scope=exact_approval_scope,
        runtime_disposition=RuntimeDisposition.PROCEED if approved else RuntimeDisposition.CONFIRM_HUMAN,
        transaction_intent=intent,
    )
    from trusted_runtime.delivery import GovernedExecutor
    executor = _RUNTIME_EXECUTOR if reservation_executor is None else reservation_executor
    governed = isinstance(executor, GovernedExecutor)
    # No reservation on review, rejection or a dry run.
    if approved:
        state = executor.reserve_idempotency(req.model_copy(deep=True))
        receipt = state.executor_reservation
        if (not state.reservation_attempted or state.key != key or receipt.key != key
                or receipt.transaction_intent != intent or not receipt.present
                or receipt.status != ("duplicate" if state.duplicate_detected else "reserved")
                or receipt.receipt.reservation_status != receipt.status):
            raise ValueError("unbound reservation receipt")
    elif governed:
        state = _reservation_result(req, False, False)
        state.reservation_scope = "shared_ledger"
        state.reservation_boundary = executor.ledger
        state.reservation_durability = "sqlite_full"
        preview = state.executor_reservation
        preview.executor_boundary = "no_reservation_attempted"
        preview.durability = "not_written"
        preview.executor_interface = preview.receipt.executor_interface = "GovernedExecutor.reserve_idempotency"
    else:
        state = _attempt_process_local_idempotency_reservation(req)
    reservation = dict(consequential=consequential, key=key, approved=approved,
                       verified=_ATTEST_BRIDGE.real_available and attest_ingress_verification.decision_effect == "PASS",
                       binding=intent.authorization_binding_digest, status=state.executor_reservation.status)
    if governed:
        if approved and (not state.executor_reservation.receipt.durable
                         or state.reservation_boundary != executor.ledger):
            raise ValueError("shared ledger receipt required")
        reservation["profile"] = "governed/v2"
        if approved:
            t = executor.read(key)
            if t is None or (not state.duplicate_detected and t.binding != intent.authorization_binding_digest):
                raise ValueError("missing committed duty")
            reservation["duty"] = dict(owner=t.owner, remedy=t.remedy, phase=t.phase,
                                       outstanding=t.outstanding, revision=t.revision)
    if governed or state.executor_reservation.receipt.durable:
        reservation["ledger"] = state.reservation_boundary
        reservation["durability"] = state.reservation_durability
    runtime_disposition, guard_note = finish_reservation(guarded, guard_note, reservation)
    vita_state["idempotency"] = state.model_dump(mode="json")
    exact_approval_commit_artifact = _emitted_commit_artifact(
        commit_preview=exact_approval_commit_preview, runtime_disposition=runtime_disposition,
    )
    vita_state["attest_bridge"]["exact_approval_commit_artifact"] = exact_approval_commit_artifact
    event = {
        "policy": "guard/v2", "reservation": reservation, "guarded": guarded.value, "decision_id": action.id, "pre_guard": preliminary.value,
        "council": council.receipt.sha256, "telemetry": cer_bundle.receipt.sha256,
        "provenance": {k: v.value for k, v in adapter_provenance.items()},
        "inputs": {**guard_inputs, "tripwire_records": [t.model_dump(mode="json") for t in tripwire_records]},
        "final": runtime_disposition.value, "reason": guard_note,
    }
    vita_state.update(guard_event=event, guard_digest=sha256_hex(event))
    if guard_note is not None:
        vita_state = {**vita_state, "provenance_guard": guard_note}

    decision_integrity = DecisionIntegrity(classify_decision_integrity(adapter_provenance))
    reconciliation = _build_reconciliation(action, runtime_disposition, warrant)

    confidence_notes: list[str] = []
    unresolved_questions: list[str] = []
    contested = council.contested or cer_bundle.adapter_provenance is not AdapterProvenance.REAL
    if warrant is not None:
        contested = contested or warrant.contested
        confidence_notes.extend(warrant.confidence_notes)
        unresolved_questions.extend(warrant.unresolved_questions)
    confidence_notes.extend([note for note in council.confidence_notes if note])
    confidence_notes.extend(cer_bundle.confidence_notes)
    unresolved_questions.extend(council.unresolved_questions)
    if any(provenance is not AdapterProvenance.REAL for key, provenance in adapter_provenance.items() if key in {"council", "warrant", "cer_bundle"}):
        unresolved_questions.append("One or more required layers remain stubbed or unavailable; decision should not be treated as fully independent")
    if not independently_corroborated:
        unresolved_questions.append("Decision lacks independent corroboration (evidence is self-attested or same-operator only) and must not be treated as independently verified")
    if not adapter_correlation.get("certification_grade_corroboration", False):
        unresolved_questions.append("Assessors do not provide independent corroboration across distinct lineage classes and must not be treated as certification-grade confirmation")
    if reviewability.exceeded:
        unresolved_questions.append("Action rationale exceeded reviewability budget and should not be treated as fully surveyable")
    if any(record.allowed_for_blocking and record.status is not TripValidationStatus.VALIDATED for record in tripwire_records):
        unresolved_questions.append("One or more blocking tripwires are not yet validated and must not be treated as fully trustworthy blockers")
    if reconciliation is not None:
        confidence_notes.append(f"Reconciliation alignment: {reconciliation.alignment}")

    process_provenance = {
        "council": process_provenance_record(
            adapter_name="EthicsCouncilAdapter",
            adapter_provenance=council.adapter_provenance,
            adapter_version="0.1-local",
            adapter_path=str(_ETHICS_COUNCIL_SRC) if _ETHICS_COUNCIL_SRC else None,
            source_payload=strip_receipt_timestamps(council.model_dump(mode="json")),
        ),
        "warrant": process_provenance_record(
            adapter_name="MeaningAssayAdapter",
            adapter_provenance=warrant.adapter_provenance,
            adapter_version="0.1-local",
            adapter_path=str(_MEANING_ASSAY_SRC) if _MEANING_ASSAY_SRC else None,
            source_payload=strip_receipt_timestamps(warrant.model_dump(mode="json")),
        ),
        "tas": process_provenance_record(
            adapter_name="TrustworthyAgentStackAdapter",
            adapter_provenance=l2_provenance,
            adapter_version="0.1-local",
            adapter_path=str(_CER_TELEMETRY_SRC) if _CER_TELEMETRY_SRC else None,
            source_payload=strip_receipt_timestamps(vita_state),
        ),
        "attest_bridge": process_provenance_record(
            adapter_name="AttestBridge",
            adapter_provenance=AdapterProvenance.REAL if _ATTEST_BRIDGE.real_available else AdapterProvenance.STUB,
            adapter_version="attest_ref_impl" if _ATTEST_BRIDGE.real_available else "draft-0",
            adapter_path=str(_ATTEST_AGENT_CONLANG_SRC) if _ATTEST_AGENT_CONLANG_SRC is not None else str(Path(__file__).resolve().parent / "attest_bridge.py"),
            source_payload=strip_receipt_timestamps(
                {
                    "message": attest_ingress_message,
                    "resolver_inputs": _attest_resolver_summary(attest_resolver_inputs, evaluated_at=action.timestamp),
                    "verification": attest_receipt_fragment,
                }
            ),
        ),
        "exact_approval_commit_artifact": process_provenance_record(
            adapter_name="ExactApprovalCommitArtifact",
            adapter_provenance=AdapterProvenance.REAL if exact_approval_commit_artifact is not None else AdapterProvenance.UNAVAILABLE,
            adapter_version="preview-safe-v1",
            adapter_path=str(Path(__file__).resolve().parent / "engine.py"),
            source_payload=strip_receipt_timestamps(exact_approval_commit_artifact or {"present": False, "action_id": action.id}),
        ),
        "tas_closure": process_provenance_record(
            adapter_name="TrustworthyAgentStackClosure",
            adapter_provenance=l2_provenance,
            adapter_version="phase2-v3",
            adapter_path=str(Path(__file__).resolve().parent / "l2_closure.py"),
            source_payload=strip_receipt_timestamps(vita_state.get("tas_closure", {})),
        ),
        "cer_bundle": process_provenance_record(
            adapter_name="CerSophronTelemetryAdapter",
            adapter_provenance=cer_bundle.adapter_provenance,
            adapter_version="0.1-local",
            adapter_path=str(_SOPHRON_CER_SRC) if _SOPHRON_CER_SRC else str(_CER_TELEMETRY_SRC) if _CER_TELEMETRY_SRC else None,
            source_payload=strip_receipt_timestamps(cer_bundle.model_dump(mode="json")),
        ),
    }

    hazard_profile_obj = build_hazard_profile(tuple(council.hazards))
    hazard_profile = {
        "families_present": list(hazard_profile_obj.families_present),
        "max_initial_level": hazard_profile_obj.max_initial_level.name,
        "max_residual_level": hazard_profile_obj.max_residual_level.name,
        "unclassified_count": hazard_profile_obj.unclassified_count,
        "hazards": [
            {
                "family": hazard.family.value,
                "raw_label": hazard.raw_label,
                "initial_level": hazard.initial_level.name,
                "residual_level": hazard.residual_level.name,
            }
            for hazard in hazard_profile_obj.hazards
        ],
    }

    coverage_records = _coverage_records(council, warrant, cer_bundle, reconciliation, adapter_provenance)
    coverage_set = [record.layer for record in coverage_records]
    integration_mode_report = detect_integration_mode()

    master_payload = strip_receipt_timestamps(
        {
            "action": action.model_dump(mode="json"),
            "council": council.model_dump(mode="json"),
            "warrant": warrant.model_dump(mode="json") if warrant is not None else None,
            "cer_bundle": cer_bundle.model_dump(mode="json"),
            "risk_state": risk_state.value,
            "runtime_disposition": runtime_disposition.value,
            "vita_state": vita_state,
            "adapter_provenance": {key: value.value for key, value in adapter_provenance.items()},
            "decision_integrity": decision_integrity.value,
            "process_provenance": process_provenance,
            "attest_bridge": {
                "message": attest_ingress_message,
                "exact_approval_binding": exact_approval_fragment,
                "exact_approval_commit_preview": exact_approval_commit_preview,
                "exact_approval_commit_artifact": exact_approval_commit_artifact,
                "resolver_inputs": _attest_resolver_summary(attest_resolver_inputs, evaluated_at=action.timestamp),
                "verification": attest_receipt_fragment,
            },
            "tas_closure": vita_state.get("tas_closure", {}),
            "reconciliation": reconciliation.model_dump(mode="json") if reconciliation is not None else None,
            "hazard_profile": hazard_profile,
            "evidence_records": [record.model_dump(mode="json") for record in evidence_records],
            "reviewability": reviewability.model_dump(mode="json"),
            "coverage_set": coverage_set,
            "coverage_records": [record.model_dump(mode="json") for record in coverage_records],
            "tripwire_records": [record.model_dump(mode="json") for record in tripwire_records],
            "correlation_report": adapter_correlation,
            "self_attested_evidence_only": self_attested_evidence_only,
            "independently_corroborated": independently_corroborated,
        }
    )

    return ExecutionDecision(
        action_id=action.id,
        council=council,
        warrant=warrant,
        cer_bundle=cer_bundle,
        vita_state=vita_state,
        risk_state=risk_state,
        runtime_disposition=runtime_disposition,
        normative_summary=warrant.normative_summary if warrant is not None else NormativeSummary.UNDETERMINED,
        confidence_notes=confidence_notes,
        unresolved_questions=unresolved_questions,
        contested=contested,
        decision_integrity=decision_integrity,
        adapter_provenance=adapter_provenance,
        process_provenance=process_provenance,
        reconciliation=reconciliation,
        hazard_profile=hazard_profile,
        evidence_records=evidence_records,
        reviewability=reviewability,
        coverage_set=coverage_set,
        coverage_records=coverage_records,
        tripwire_records=tripwire_records,
        correlation_report=adapter_correlation,
        self_attested_evidence_only=self_attested_evidence_only,
        independently_corroborated=independently_corroborated,
        integration_mode_report=integration_mode_report,
        overall_receipt=ReceiptRef(sha256=sha256_hex(master_payload), schema_version=ReceiptSchemaVersion.V1_0_0),
    )
