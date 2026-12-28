# Governance handoff v1

The runtime computes a minimum response from the actual council assessment. Its independent local rule takes precedence over a weaker adapter. The example MockEthicsCouncil remains a demo in TrustworthyAgentStack and is never imported for enforcement.

| Finding or route | Minimum response |
| --- | --- |
| Suspension, irreversibility above 0.70, mismatched case, never-auto route | Halt |
| Exactly 0.70, contest, minority report, at least three hazards, Picobot, missing gate or routing evidence | Human confirmation |
| OpenClaw with no adverse finding | Evaluate remaining safeguards |

A policy choice at the exact boundary resolves the former disagreement between the two paths. Council heuristics remain advisory evidence. REAL describes the loaded integration path. It confers no independent warrant. A client must check the final disposition. Human confirmation is a request for review and cannot authorize an external action by itself.

## What crossed the boundary

1. EthicsCouncil exposes council-projection/v1. The runtime compares it with the original synthesis, retains the raw assessment, and attaches its receipt. The gate consumes council-findings/v1, including the effect of formation checks.
2. The runtime writes a signed local TAS event stream containing the findings. The ten-type minimal ingestion validator checks that stream. The separate three-type demo envelope stays separate.
3. CER-Telemetry creates an unsigned governance-observation/v1 from the pre-guard disposition, original findings and three binary metrics. SOPHRON-CER receives one JSON observation in strict mode. It checks the metric identities, numerators, denominators, the gate minimum and the case binding. The runtime compares the returned fields with the originals. No translation into a legacy signature format is implied.
4. Successful structural validation requires a positive local verdict, a positive record count, zero violations, passing invariants, bound report, receipt linkage and a successful adapter. A failed local check defeats an otherwise positive remote report. A validation pass does not promote any signal to field-validated.
5. The final policy may require review after a preliminary proceed. The decision retains both stages. The guard_event in vita_state records the policy inputs, result and reason. replay_guard compares a separately retained digest, recomputes the final guard and rejects changed outcomes or unsupported versions. It does not reconstruct the original council or perform any external effect.

## Run locally

Use Python 3.11 or newer with the runtime test dependencies and PyYAML, Node 18 or newer, and SOPHRON-CER dependencies. Set ROOT to the parent of the pinned checkouts in Fidelis' profiles/governance.lock.json. From the runtime root run

```sh
export PYTHONPATH="$ROOT/TrustedRuntime/src"
export ETHICS_COUNCIL_SRC="$ROOT/EthicsCouncil"
export MEANING_ASSAY_SRC="$ROOT/meaning-assay/src"
export TRUSTWORTHY_AGENT_STACK_SRC="$ROOT/TrustworthyAgentStack"
export CER_TELEMETRY_SRC="$ROOT/CER-Telemetry"
export SOPHRON_CER_SRC="$ROOT/SOPHRON-CER"
export ATTEST_AGENT_CONLANG_SRC="$ROOT/AttestAgentConlang"
python -m pytest -q
python "$ROOT/Fidelis/scripts/check_governance.py" "$ROOT" --lean
```

These checks use synthetic proposals, trusted code and configured sources. They do not establish source honesty, semantic completeness of the original assessment, production key custody, atomic provider delivery or timely human review. A file existence check corroborates existence only. The distinction between that narrow fact and independent review of the action remains important.

## Reservation policy v2

The public decision function checks the council, gate, receipt, warrant and final policy before contacting an executor. A consequential proposal additionally needs a nonblank key and approval reference, a passing real Attest verification and an affirmative decision from the caller's trusted authorize_reservation callback. The callback must check the exact binding, authority, validity interval and revocation at decision time. A string in the proposal supplies no such check. No callback is installed by default. An absent or negative check leaves the key available. A prior reservation halts the next authorized attempt.

The stub executor protects a process-local set with a lock. Its state is ephemeral. Reset is a test boundary. Neither the lock nor the recorded preview covers a provider, a crash or a second process. The preview never emits an action. The decision stores preliminary, guarded and final outcomes. Replay accepts v1 records for compatibility and verifies v2 reservation outcomes against the retained event digest without consulting a live approval service or spending a key.

Run pytest with -rs to see unmet dependencies. MEANING_ASSAY_SRC must identify the src directory inside meaning-assay. A telemetry pass does not establish that a warrant was computed. The degraded tests check that the warrant is unavailable and the decision remains blocked before omitting the positive reconciliation assertion.
