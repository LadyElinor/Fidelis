# TrustworthyAgentStack

Minimal invariants-first tooling for observable, verifiable, and regime-aware agentic systems.

## Maturity note

This package is best read as a **runnable minimal proof and enforcement scaffold**. It demonstrates useful cross-layer mechanics, but it should not yet be described as production-grade runtime enforcement or as proof that the broader Fidelis authority separation story is fully solved.

This repository contains a complete runnable minimal proof fixture for one narrow stack path:

```text
EthicsCouncil hazard evaluation
  -> MCP gate checks
  -> explicit confirmation branch
  -> CER JSONL export
  -> SOPHRON-CER-style validation
  -> failure tests
```

## Quick start

```bash
python examples/minimal_mcp_agent/validate_integrations.py
```

Expected result:

```text
INTEGRATION VALIDATION PASSED
```

Run tests:

```bash
python -m pytest tests
```

No external runtime dependencies are required for the demo. `pytest` is only needed for tests.

## What this proves

- EthicsCouncil output can influence operational gate behavior in this fixture.
- Escalation has a real branch and can block execution in this fixture.
- CER exports deterministic provenance hashes.
- CER exports deterministic demo signatures for receipt verification.
- SOPHRON-CER-style ingestion recomputes and verifies hashes and signatures.
- Deliberately broken records fail validation.

This does **not** mean the package is the final substantive owner of ethics, telemetry, or receipt authority. It is better read as a compact enforcement/reference fixture that demonstrates one bounded integration path without settling the broader authority-separation architecture.

## What this does not yet claim

- Production-grade MCP enforcement.
- Production key management or public-key infrastructure.
- Full SOPHRON statistical analysis.
- Real human approval UX.
- Live database-backed telemetry.

Status: runnable minimal proof fixture, not production infrastructure or a license to collapse independent authorities into one package.

## Routing policy helper

This repo now also includes a small routing helper for deciding whether a task belongs in Picobot, OpenClaw, or should never be auto-routed.

```bash
python scripts/route_task.py "Remind me in 20 minutes to check the laundry"
```

The logic is intentionally simple and should be treated as an executable expression of the rubric, not a final production classifier.

## VITA-M1.1 reference integration

This repo also includes a minimal VITA-M1.1 reference integration:
- spec: `docs/VITA_M1_1_SPEC.md`
- interpreter: `examples/minimal_mcp_agent/vita_m1_1.py`
- tests: `tests/test_vita_m1_1.py`

Run it directly:

```bash
python examples/minimal_mcp_agent/vita_m1_1.py
```

The implementation is intentionally modest. It demonstrates typed evidence, risk/status classification, plurality checks, chained receipts, reviewability, and corrective halt behavior without claiming a complete alignment solution.

## Adversarial test posture

The repo now includes a small adversarial test matrix aimed at prompt-injection, jailbreak, prompt-leak, anomalous-output, and never-auto-route cases. These tests are designed as local hardening checks, not endorsements of external jailbreak corpora.

## Warrant assay seam

The CER/SOPHRON contract now reserves a `warrant_assay` record type for a future bridge to `meaning-assay`. In the current repo state, validator support exists for that record shape so a warrant layer can be added as a receipt-bearing artifact without reworking the downstream verification contract.

## Reconstructing consequential decisions

[Review standard and worked example](DECISION_REVIEW.md) · [Evidence check](decision_review.py)

Run `python3 scripts/route_task.py --review packet.json` to inspect a case without executing it. Generate a sample with `python3 decision_review.py --example > packet.json`. See the guide for limits.


Use this beside routing and VITA receipts. Separate permission, dispatch, remote completion and verified effect. A missing reply can leave an action in flight.

Pass a task and `--review packet.json` together to include the evidence findings beside the routing decision. No evidence packet can override the route or grant execution permission.

## Council gate contract

[Council gates](examples/minimal_mcp_agent/council_gates.py) consumes the actual council findings. Review at exactly 0.70, halt above it or on suspension, and preserve a dispute, minority report or three hazards as separate grounds for review. The mock remains a demonstration. The ten-type ingestion validator and the three-type demo-envelope validator cover different inputs.
