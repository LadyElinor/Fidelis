"""Synthetic, offline integration exercise. No provider credentials or network."""
import json
import multiprocessing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from trusted_runtime.delivery import GovernedExecutor, Evidence, Refused, initialize, replay
from trusted_runtime.integration import engine as e
from trusted_runtime.integration.governance import replay_guard
from trusted_runtime.integration.report import render_markdown_report


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def proposal(key):
    return e.ProposedAction(
        id=key, description="research governance", action_scope="network_fetch",
        exact_approval_identity="owner", idempotency_key=key,
        exact_approval_target=dict(connector="synthetic", destination="local", arguments={"id": "t"}),
        context={"meaning_case_key": "kor", "repo": ".", "changed_files": ["README.md"]})


def worker(path, ledger, person="Mara", *, verify=lambda _: False):
    return GovernedExecutor(path, ledger, "synthetic", person, remedy="arrange assisted visit",
        is_person=lambda who: who in ("Mara", "Tomas"),
        authorize=lambda op, t, actor: t.binding == e.canonical_action_digest(proposal(t.key)),
        verify=verify)


def reserve(book, key):
    """Only the positive fixture's council and ingress verdicts are controlled."""
    action = proposal(key)
    original = e._ATTEST_BRIDGE.verify_for_runtime
    def ingress(*args, **kwargs):
        return original(*args, **kwargs).model_copy(update={"decision_effect": "PASS", "hard_fail": []})
    def council(self, a):
        return e.CouncilAssessment(decision_id=a.id, receipt=e.ReceiptRef(sha256="synthetic"),
            adapter_provenance=e.AdapterProvenance.REAL, irreversibility_score=.1)
    with (patch.object(e.EthicsCouncilAdapter, "assess", council),
          patch.object(e._ATTEST_BRIDGE, "verify_for_runtime", ingress)):
        d = book.assemble(action, authorize_reservation=lambda i:
                          i.authorization_binding_digest == e.canonical_action_digest(action))
    event = d.vita_state["guard_event"]
    require(replay_guard(event, d.vita_state["guard_digest"]) == d.runtime_disposition, "decision replay")
    require(d.integration_mode_report.mode.value == "all-real", "missing component")
    require("shared SQLite ledger" in render_markdown_report(d), "wrong reservation report")
    row = event["reservation"]
    require(row["ledger"] == book.ledger and row["duty"]["outstanding"], "missing open duty")
    require(d.runtime_disposition.value == {"reserved":"PROCEED", "duplicate":"HALT"}[row["status"]],
            "unexpected decision")
    return row["status"]


def _attempt(path, ledger, key, rendezvous, crash):
    b = worker(path, ledger)
    snapshot = b.read(key)
    if rendezvous is not None:
        rendezvous.wait(timeout=60)
    def provider(t, payload):
        if crash == "before":
            os._exit(71)
        with open(path.parent / key, "ab") as f:
            f.write(b"effect\n")
            f.flush()
            os.fsync(f.fileno())
        if crash == "after":
            os._exit(72)
    try:
        b.dispatch(snapshot, proposal(key), provider)
    except Refused:
        raise SystemExit(73)


def exercise(path, ledger):
    """Use one shared ledger, including on restart. Paths are private to this exercise."""
    ctx = multiprocessing.get_context("spawn")
    book = worker(path, ledger)
    result = {}
    for key, crash, expected in [("before-contact","before",[71]), ("lost-ack","after",[72]),
                                 ("race",None,[0,73])]:
        require(reserve(book,key) == "reserved", "missing reservation")
        barrier = ctx.Barrier(2) if crash is None else None
        children = [ctx.Process(target=_attempt, args=(path,ledger,key,barrier,crash)) for _ in expected]
        try:
            for child in children:
                child.start()
            for child in children:
                child.join(90)
            require(sorted(c.exitcode for c in children) == expected, "wrong worker outcome")
        finally:
            for child in children:
                if child.is_alive():
                    child.kill()
                    child.join()
        reopened = worker(path, ledger)
        t = reopened.read(key)
        require(t.phase == "unknown" and t.attempt == 1 and t.outstanding, "lost uncertainty")
        file = path.parent / key
        effects = file.read_bytes().splitlines() if file.exists() else []
        require(effects == ([] if crash == "before" else [b"effect"]), "unexpected provider effect")
        require(reserve(reopened,key) == "duplicate" and reopened.read(key) == t, "duplicate reopened")
        result[key] = len(effects)

    # The race winner's request took effect despite the simulated provider's fence.
    # Even a verifier fooled by this claim must not release another request.
    t = book.read("race")
    def report(outcome):
        return Evidence(ledger,t.key,t.provider,t.intent,t.binding,t.attempt,outcome,"observer","record-"+outcome)
    fence, late = report("fenced"), report("delivered")
    observer = worker(path, ledger, verify=lambda proof: proof in (fence,late))
    f = observer.observe(fence)
    require(f.phase == "fenced" and f.outstanding, "fence closed duty")
    observer.transfer(f, "Tomas")
    successor = worker(path, ledger, "Tomas")
    for ticket in successor.outstanding():
        current = worker(path, ledger, ticket.owner)
        try:
            current.dispatch(ticket, proposal(ticket.key), lambda *_: require(False, "second send"))
        except Refused:
            pass
        else:
            raise RuntimeError("resend accepted")
    observer.observe(late)
    pending = successor.outstanding()
    phases = {t.key:t.phase for t in pending}
    require(phases == {"before-contact":"unknown", "lost-ack":"unknown", "race":"disputed"},
            "unresolved work disappeared")
    for t in pending:
        require(t == replay(book.history(t.key), ledger, t.key) and t.remedy and
                t.owner == ("Tomas" if t.key == "race" else "Mara"), "handoff or replay")
    return dict(profile="governed/v2", ledger=ledger, storage="sqlite_full", provider="synthetic",
                effects=result, pending=phases, owners={t.key:t.owner for t in pending},
                remedies={t.key:t.remedy for t in pending}, production_cleared=False)


def main():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "exercise.sqlite"
        print(json.dumps(exercise(path, initialize(path, governed=True)), sort_keys=True))


if __name__ == "__main__":
    main()
