# Live governance check

This profile exercises [pinned upstream sources](../profiles/governance.lock.json). The bundled runtime now has the same Git tree as the pinned standalone runtime. The previous bundle and its receipts remain in [the prior revision](https://github.com/LadyElinor/Fidelis/tree/c728c2f6a3d3c5c6b851a7ca57aee1d16e6a13f2). Bootstrap and inventory results alone cannot establish interoperability.

Create separate clean checkouts named exactly as in the lock under a common directory. Use the listed commits. The [runner](../scripts/check_governance.py) verifies source tree IDs and rejects tracked edits or untracked files before loading any component. Equivalent trees are accepted. Use trusted installations of Python 3.11 or newer, pydantic 2, PyYAML, PyNaCl and rich. Install SOPHRON-CER dependencies with Node 18 or newer. The lock covers project sources. It does not pin installed language packages or establish the honesty of a component.

Run `python scripts/check_governance.py /path/to/checkouts --lean` with Lean 4.19.0. Omit the last flag to skip only the Lean build and generated examples. The probe uses isolated processes and synthetic proposals. It makes no external service call.

## A reservation leaves a duty open

The required [governed delivery profile](../packages/trusted-runtime/docs/GOVERNANCE.md#required-delivery-profile-in-fidelis) supersedes the optional executor described in the earlier results below. Every probe uses the v2 SQLite path. The 96 assembly cases reopen one ledger with distinct case keys. The 84 delivery checks now allow only the initial authorized start. Even a claimed fence leaves the duty open to investigation and verified repair. The v1 negative control remains available for comparison.

The [offline exercise](../packages/trusted-runtime/src/trusted_runtime/delivery_check.py) runs against the pinned runtime in the governance check and the bundled runtime during all-real health generation. A missing exercise, process-local result, unexpected second effect, lost owner or remedy, or closed disputed case fails verification. A failed generation removes any stale health receipt. The health record describes an isolated synthetic exercise. Its checksum checks consistency and cannot authenticate a provider.

| Interruption or conflict | Simulated effects | Duty after recovery |
| --- | ---: | --- |
| Worker exits before contact | 0 | Mara investigates the unknown result |
| Worker exits after the effect, before acknowledgment | 1 | Mara investigates the unknown result |
| Two workers race and a late delivery contradicts a fence | 1 | Tomas accepts the disputed case with the original remedy |

Each test store is temporary. A deployment would require one protected persistent store with its identity pinned separately, a trusted roster and authority service, independently authenticated evidence and a procedure for continuing care. Before considering clearance, repeat the crash, race, late-response and verified repair checks against a real provider under separately authorized conditions. No external deliveries were attempted. Production clearance remains withheld.

Only TrustedRuntime was imported in this revision. The six locally modified component trees and their receipts remain unchanged. For a reviewed single-component update, use `python scripts/record_reconciliation.py REVISION --only TrustedRuntime` after pinning the source. The recorder checks the other trees and their recorded differences before carrying their receipts forward.

## What the check observed on December 27, 2026

| Source omitted | Final decision | Observation validation |
| --- | --- | --- |
| None | Human review | Passed |
| EthicsCouncil | Halt | Passed |
| TrustworthyAgentStack | Human review | Failed |
| meaning-assay | Human review | Passed |
| AttestAgentConlang | Human review | Passed |
| SOPHRON-CER | Human review | Failed |
| CER-Telemetry | Human review | Failed |

Each missing dependency yielded a partial integration report. Validation here concerns the consistency of the preliminary observation. A correctly described halt can pass that check even if the council was unavailable. The final guard replayed all seven dispositions. A local rejection paired with an otherwise successful SOPHRON report failed closure. A substituted dissent list also prevented validation.

The Commonwealth exercise separately compares 1,152 synthetic gate decisions with Lean. One permitted evaluation to proceed, 255 required human review and 896 halted. Each row uses the real routing, gate, closure and final policy functions with controlled inputs. The seven profiles above exercise the assembly path. These are research tests with no production authorization or external side effect.

## Regression and rollback

The reconciled Linux run passed all nine component suites. Both the standalone and bundled runtime passed 310 tests with all siblings loaded. The runtime passed 272 and skipped 38 in isolation. With meaning-assay and Attest absent it passed 288 and skipped 22. The full component runner now installs dependencies before testing TrustedRuntime and rejects runtime skips in its all-real profile. The root suite passed 80 tests.

The earlier 259-test baseline predates the typed approval merge. Earlier hosted results of 295 passes and one failure and local results of 294 passes and two failures refer to the old bundle. Its rejection path could consume a key. The new negative test requires two rejected requests to leave it free. The positive test requires the first authorized reservation to succeed and the duplicate to halt. Concurrent tests race 64 claims in each process-local registry. None of these checks authorize deployment.

The separate 96-case comparison uses the assembled runtime with synthetic ingress verification, council and approval responses. It expects 94 deferrals, one new reservation and one duplicate halt. Replay checks the retained decision twice per row without contacting the executor. The old 1,152 rows still exercise selected functions.

The two receipt representations share a producer and a decision. Agreement checks transmission and required fields. Counting them as two corroborating witnesses would be an error. The council projection does not establish the truth of the facts it represents.

To roll back an experiment, stop using this profile and restore the complete previously reviewed set of source revisions together. Keep earlier journal entries and policy identifiers. A change of policy requires a fresh decision. A missing compatible reader leaves the decision unresolved. The historical imported subtrees remain available for comparison and have no new authority.

## How the copies were reconciled

The July trees served as common ancestors. The merge carried the typed approval and action identity work into TrustedRuntime, and the ordering and nonce checks into AttestAgentConlang. The active bundle now uses the council minimum. Demonstration code remains in the agent stack. Six components retain explicit local differences, including local documentation, packaging and relocated CER scripts. AConstellation was unchanged.

The [source manifest](../provenance/imported-sources.tsv) records upstream trees. Each new [receipt](../provenance/import-receipts) also records the merged tree, the reviewed component commit, every changed path with both blob identifiers and modes, and the previous receipt digest. The all-real verifier checks upstream reachability and tree identity, ancestry of the reviewed merge, the exact local delta, the previous receipt and tracked edits. TrustedRuntime allows no local delta. A component test pass alone cannot establish these facts.

For a future reconciliation, fetch the declared remotes and preserve the prior bundle commit. Review the three-way merges against the recorded source revisions in a clean checkout. Commit the component trees first, keeping the old receipts in that commit. Update the version lock, then run `python scripts/record_reconciliation.py HEAD` with upstream objects available. Review the new receipts before committing the manifest, lock and receipts together. Run the component, health and verification commands below with all source remotes hydrated. Never reset the registry to make a retry succeed.

```sh
python scripts/run_component_tests.py --profile all-real
python scripts/run_runtime_health.py --profile all-real
python scripts/verify_profile.py all-real
```

## December 28, 2026 · Durable delivery

The [runtime](../packages/trusted-runtime/docs/GOVERNANCE.md#durable-reservations-and-uncertain-delivery) now offers an explicit SQLite executor. The bundled tree matches the pinned standalone revision. The reconciliation records retain the predecessor receipts and component-specific differences. The new workshop pin adds 84 comparisons to the two earlier matrices. Run the same governance check above with `--lean`.

In the standalone run with all six sibling paths set, 326 tests passed. Without siblings 287 passed and 39 skipped. Two six-worker races produced one reservation and one simulated provider effect. Abrupt process exits before and after reservation commit distinguished rollback from a surviving key. Crashing before provider contact and losing an acknowledgment after a file-backed effect both left the same local duty open. In a separate delayed-request experiment, the provider honoring a fence allowed one effect. The provider violating it allowed two. The late receipt reopened a dispute.

Only the explicitly configured ledger coordinates workers. Use a single trusted file, pin its identity outside the store, and never replace it with the process-local preview during recovery. Stop writers before rollback and reconcile outstanding attempts and provider records first. A source rollback cannot roll back an external effect. Synthetic callbacks and file-backed effects exercise recovery logic. Live provider guarantees, disaster recovery and production clearance remain outstanding.
