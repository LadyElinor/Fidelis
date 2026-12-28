# Live governance check

This profile exercises [pinned upstream sources](../profiles/governance.lock.json). It leaves the July imports, subsequent local changes and their provenance intact. Bootstrap and inventory results alone cannot establish interoperability.

Create separate clean checkouts named exactly as in the lock under a common directory. Use the listed commits. The [runner](../scripts/check_governance.py) verifies source tree IDs and rejects tracked edits or untracked files before loading any component. Equivalent trees are accepted. Use trusted installations of Python 3.11 or newer, pydantic 2, PyYAML, PyNaCl and rich. Install SOPHRON-CER dependencies with Node 18 or newer. The lock covers project sources. It does not pin installed language packages or establish the honesty of a component.

Run `python scripts/check_governance.py /path/to/checkouts --lean` with Lean 4.19.0. Omit the last flag to skip only the Lean build and generated examples. The probe uses isolated processes and synthetic proposals. It makes no external service call.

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

The local component runs covered TrustedRuntime (259), EthicsCouncil (125), TrustworthyAgentStack (41), CER-Telemetry (5), SOPHRON-CER (45) and the Fidelis root (79). The related Eosphorus and Commonwealth suites passed 927 and 827 tests respectively. The separate runtime run without sibling checkouts passed 223 and skipped 36 dependent tests. SOPHRON passed five additional checker gates. Ten advisory cases lacked fixtures, and ESLint reported 13 warnings in existing files. The Linux run did not test privileged isolation or authorize deployment.

The two receipt representations share a producer and a decision. Agreement checks transmission and required fields. Counting them as two corroborating witnesses would be an error. The council projection does not establish the truth of the facts it represents.

To roll back an experiment, stop using this profile and restore the complete previously reviewed set of source revisions together. Keep earlier journal entries and policy identifiers. A change of policy requires a fresh decision. A missing compatible reader leaves the decision unresolved. The historical imported subtrees remain available for comparison and have no new authority.

## Separate historical component job

The [historical run](https://github.com/LadyElinor/Fidelis/actions/runs/52216093086) exercised packages inside Fidelis. The stored import revisions describe the original sources. Seven bundled directory trees differ from their recorded import trees. Local edits and later changes upstream are separate questions.

The bundled runtime returned human review where the retry test expected a halt. In an isolated paired trial without PyYAML the council fell back to a stub. Both requests deferred the key reservation and went to review. With the council loaded the first request reserved the key before final review and the retry halted. A full local run with that council passed 294 tests and failed two others involving the exported reservation and the preliminary preview. This reproduces a dependency-sensitive discrepancy without establishing the hosted worker's exact environment. Neither trial executed the proposed action.

The root runner now discovers flat and nested SOPHRON test files explicitly for the imported Node 20 glob, rejects empty discovery and installs the missing test logger locally without saving a package change. All 43 of those historical tests passed locally. The runner continues to report bundled runtime failures. Resolve them through a reviewed upstream reconciliation that preserves local changes and regenerates provenance. Check reservation timing against final authorization, and verify both the preliminary and final decisions in exports before relying on a retry.
