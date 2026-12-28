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

## Durable reservations and uncertain delivery

Use one trusted local SQLite file for every worker in the authority domain. Provision it once with `ledger = trusted_runtime.delivery.initialize(path)` and store the returned identity separately. A missing database, mismatched identity, corrupt history or lock error must stop work. Never auto-initialize or fall back to the stub. The default remains a local preview for legacy callers.

Construct `DurableExecutor(path, ledger, provider, owner, authorize=check, verify=validate)` in each worker and pass it to `assemble_execution_decision(action, authorize_reservation=approve, reservation_executor=executor)`. The composition root controls all three callbacks and the transport. Authenticate the caller and use the same canonical key for the business obligation across restarts. The owner identifies a responsible office, independent of a worker PID. Keep the approved action and grant in protected storage. Only their bindings are retained here.

1. The decision reserves only after policy and approval pass. A duplicate halts even after closure. A receipt covers the ledger write. The nested execution preview describes a hypothetical execution.
2. Recover with `executor.outstanding()` or `executor.read(key)`. To make one explicit attempt call `executor.dispatch(ticket, action, send)`. A serialized transaction checks the current owner, revision, action and fresh authority. It commits unknown **before** invoking `send(started, canonical_bytes)` outside the lock. Use the bound provider, stable key and attempt. Disable automatic retries. A callback may return Evidence or None. On any exception reopen and inspect the ledger.
3. A timeout, expiry or crash leaves uncertainty open. Seek independent evidence with `executor.observe(proof)`. Validate the immutable reference against the original provider record, including identity, key, attempt, binding and outcome. Store that evidence separately. A witness label alone establishes nothing. Custodians cannot certify their own outcomes.
4. A **fence** certifies that the attempt had no effect and that the provider durably rejects even a delayed copy. A negative lookup is insufficient. Without this guarantee leave the duty open. Only a fence permits fresh authorized dispatch or independently confirmed repair. A contradictory delivery reopens the duty as disputed and blocks automatic action. Escalate to a human and protect the affected person under separately justified authority.
5. Use `executor.transfer(ticket, successor)` with current release and acceptance. Ownership changes, the attempt and uncertainty persist. The old snapshot loses authority. A request already released may still arrive. Replaying `executor.history(key)` never calls a transport.

The short, side-effect-free `check(verb, ticket, actor)` must return exactly True for reserve, dispatch, transfer or accept only under current, scoped authority. For acceptance authenticate the successor's assent to that ticket. Revocation after commit requires provider cooperation. `validate(evidence)` must independently authenticate the outcome and witness. The tests use synthetic fixtures, including a deliberately false fence.

Scope is one trusted, non-rolled-back local database with functioning locks and synchronous FULL commits. No multi-host consensus, offline clone safety, hostile writer protection or power-loss certification is claimed. Hash links check the retained sequence, not deletion of a suffix or restoration of an older valid file. Quiesce all writers and reconcile externally before recovery from backup. A provider with durable atomic key consumption can independently enforce at most one effect. This library supplies no network adapter, automatic rescue, eventual delivery guarantee or production clearance.

Run `python -m pytest -q tests/test_durable_delivery.py tests/test_authorized_reservation.py` for process races, abrupt exits, delayed originals, binding, handoff, conflicts and replay.

## Required delivery profile in Fidelis

Use `initialize(path, governed=True)` once and pin its returned ID. Open it with `GovernedExecutor(path, ledger, provider, person, remedy=plan, is_person=roster, authorize=check, verify=validate)`. Call `executor.assemble(action, authorize_reservation=approve)`. This path requires the v2 store even when a decision defers. The report distinguishes configured storage from an actual write. A missing store or a different store version stops the check. Keep all workers in the same authority domain on that store. The older v1 executor and process preview cannot open a v2 ledger. Never migrate by starting fresh while obligations remain.

The v2 rules supersede the general retry policy above. Every reservation binds an accountable person and remedy. The trusted roster must resolve individuals, and the authorization service must check their roles and acceptance. Dispatch commits uncertainty and expects the transport to return None. Even a positive transport reply cannot close the duty. Reconcile separately through verified evidence. A verified fence leaves work outstanding and permits **no resend**. Repair requires evidence of the agreed remedy under a separate reference. A contradictory late delivery reopens a dispute even if it repeats a reference. The current owner and remedy remain available through `outstanding()`. A decision report is a snapshot. Consult the ledger for later events.

With all sibling paths set, run `python -m trusted_runtime.delivery_check`. It creates an isolated temporary store for the exercise only. It tests real assembly and local process boundaries with synthetic positive council and verification verdicts, fixture names and a file in place of a provider. The v2 requirement applies to the governance profile. General callers retain the earlier interfaces for compatibility. No production clearance follows from a synthetic run.
