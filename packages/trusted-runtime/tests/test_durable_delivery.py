"""Crash tests use real file-backed commits and separate OS processes."""
from dataclasses import replace
import multiprocessing
import os
from pathlib import Path
import sqlite3

import pytest

from trusted_runtime.delivery import DurableExecutor, Evidence, Refused, initialize, replay
from trusted_runtime.integration import engine as e


def action():
    return e.ProposedAction(id="proposal", description="synthetic visit", action_scope="state_change",
                            idempotency_key="visit", exact_approval_identity="permit")


def req():
    a = action()
    return e.IdempotencyReservationRequest(key="visit", exact_approval_scope="state_change",
        runtime_disposition=e.RuntimeDisposition.PROCEED,
        transaction_intent=e.ExecutorTransactionIntent(claimed_approval_reference="permit",
            idempotency_key="visit", exact_approval_scope="state_change",
            intent_digest=e.canonical_intent_digest(a), authorization_binding_digest=e.canonical_action_digest(a)))


def book(path, ledger, owner="desk", deny=()):
    return DurableExecutor(path, ledger, "clinic", owner,
        authorize=lambda op,t,actor: op not in deny,
        verify=lambda p: p.witness == "independent" and p.reference.startswith("verified-"))


def proof(t, outcome="delivered"):
    return Evidence(t.ledger, t.key, t.provider, t.intent, t.binding, t.attempt,
                    outcome, "independent", "verified-" + outcome)


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "ledger.db"
    return path, initialize(path)


def reserved(store):
    b = book(*store)
    assert b.reserve_idempotency(req()).executor_reservation.status == "reserved"
    return b, b.read("visit")


def _worker(path, ledger, mode, barrier=None, output=None):
    b = book(path, ledger)
    if mode == "before-commit":
        append = b._append
        def interrupted(*args):
            append(*args)
            os._exit(71)
        b._append = interrupted
    if mode in ("before-commit", "after-commit", "reserve"):
        if barrier:
            barrier.wait(timeout=45)
        result = b.reserve_idempotency(req())
        if mode == "after-commit":
            os._exit(72)
        output.put(result.executor_reservation.status)
        return
    t = b.read("visit")
    def send(started, raw):
        if mode == "before-provider":
            os._exit(73)
        with open(Path(path).with_suffix(".provider"), "ab") as f:
            f.write(raw + b"\n")
            f.flush()
            os.fsync(f.fileno())
        if mode == "lost-ack":
            os._exit(74)
        return proof(started)
    if barrier:
        barrier.wait(timeout=45)
    try:
        result = b.dispatch(t, action(), send)
    except Refused:
        output.put("denied")
    else:
        output.put(result.phase)


def run_workers(store, mode, count=1, code=0):
    ctx = multiprocessing.get_context("spawn")
    barrier = ctx.Barrier(count) if count > 1 else None
    output = ctx.Queue()
    workers = [ctx.Process(target=_worker, args=(*store,mode,barrier,output)) for _ in range(count)]
    for worker in workers:
        worker.start()
    try:
        for worker in workers:
            worker.join(timeout=60)
            assert worker.exitcode == code
        return [] if code else [output.get(timeout=5) for _ in workers]
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.kill()
                worker.join()
        output.close()


def test_two_multiprocess_races(store):
    assert sorted(run_workers(store, "reserve", 6)) == ["duplicate"]*5 + ["reserved"]
    assert sorted(run_workers(store, "send", 6)) == ["delivered"] + ["denied"]*5
    assert len(store[0].with_suffix(".provider").read_bytes().splitlines()) == 1
    assert book(*store).outstanding() == ()


@pytest.mark.parametrize("mode,code", [("before-commit",71), ("after-commit",72)])
def test_killed_reservation_worker(store, mode, code):
    run_workers(store, mode, code=code)
    b = book(*store)
    assert bool(b.read("visit")) == (code == 72)
    assert b.reserve_idempotency(req()).duplicate_detected == (code == 72)
    assert len(b.history("visit")) == 1


@pytest.mark.parametrize("mode,code", [("before-provider",73), ("lost-ack",74)])
def test_indistinguishable_local_history(store, mode, code):
    reserved(store)
    run_workers(store, mode, code=code)
    b = book(*store)
    t, = b.outstanding()
    assert (t.phase,t.attempt,t.owner) == ("unknown",1,"desk")
    assert store[0].with_suffix(".provider").exists() == (code == 74)
    with pytest.raises(Refused):
        b.dispatch(t, action(), lambda *_: pytest.fail("blind retry"))
    if code == 74:
        assert b.observe(proof(t)).phase == "delivered"
    else:
        safe = b.observe(proof(t,"fenced"))
        assert safe.outstanding
        assert b.dispatch(safe,action(),lambda s,_: proof(s)).attempt == 2
    assert book(*store).outstanding() == ()


def test_successor_and_stale_approval(store):
    b, t = reserved(store)
    with pytest.raises(Refused):
        book(*store,deny={"accept"}).transfer(t,"next")
    t2 = b.transfer(t,"next")
    nxt = book(*store,owner="next")
    for worker, ticket in [(b,t),(b,t2),(nxt,t),(book(*store, owner="next", deny={"dispatch"}),t2)]:
        with pytest.raises(Refused):
            worker.dispatch(ticket, action(), lambda *_: pytest.fail("unauthorized"))
    unknown = nxt.dispatch(t2,action(),lambda *_:None)
    assert unknown.owner == "next"
    carried = nxt.transfer(unknown,"third")
    assert carried.phase == "unknown" and carried.attempt == 1
    assert book(*store).observe(proof(unknown)).owner == "third"


def test_conflict_reopens_without_resend(store):
    b,t = reserved(store)
    u = b.dispatch(t,action(),lambda *_:None)
    for p in [replace(proof(u),witness="desk"), replace(proof(u),attempt=2),
              replace(proof(u),binding="other"), replace(proof(u),provider="other"),
              replace(proof(u),ledger="other"), proof(u,"repaired")]:
        with pytest.raises(Refused):
            b.observe(p)
    f = b.observe(proof(u,"fenced"))
    assert b.observe(proof(u,"fenced")) == f
    with pytest.raises(Refused):
        book(*store,deny={"dispatch"}).dispatch(f,action(),lambda *_:pytest.fail("revoked"))
    assert b.observe(proof(u,"repaired")).phase == "repaired"
    disputed = b.observe(proof(u))
    assert disputed.phase == "disputed" and disputed.outstanding
    with pytest.raises(Refused):
        b.dispatch(disputed,action(),lambda *_:pytest.fail("disputed"))


def test_late_original_after_fence(store):
    b,t = reserved(store)
    u = b.dispatch(t,action(),lambda *_:None)
    f = b.observe(proof(u,"fenced"))
    t2 = b.dispatch(f,action(),lambda s,_: proof(s))
    assert t2.phase == "delivered"
    assert b.observe(proof(u)).phase == "disputed"


def test_failure_and_replay(store):
    b,t = reserved(store)
    with pytest.raises(TimeoutError):
        b.dispatch(t,action(),lambda *_: (_ for _ in ()).throw(TimeoutError()))
    history = b.history("visit")
    for _ in range(20):
        assert replay(history, b.ledger, "visit").phase == "unknown"
    assert history == b.history("visit")
    with pytest.raises(Refused):
        replay(history[::-1], b.ledger, "visit")
    with sqlite3.connect(store[0]) as db:
        db.execute("UPDATE events SET digest='bad' WHERE seq=1")
    with pytest.raises(Refused):
        b.reserve_idempotency(req())


def test_missing_or_replaced_store_refuses_work(store):
    path,ledger = store
    b,t = reserved(store)
    with pytest.raises(FileExistsError):
        initialize(path)
    path.unlink()
    with pytest.raises(sqlite3.OperationalError):
        b.reserve_idempotency(req())
    assert not path.exists()
    initialize(path)
    with pytest.raises(Refused):
        b.read("visit")


def test_binding_and_verdict(store):
    denied = book(*store,deny={"reserve"})
    with pytest.raises(Refused):
        denied.reserve_idempotency(req())
    with pytest.raises(Refused):
        book(*store).reserve_idempotency(req().model_copy(update={"runtime_disposition":e.RuntimeDisposition.HALT}))
    b,t = reserved(store)
    with pytest.raises(Refused):
        b.dispatch(t,action().model_copy(update={"description":"new target"}),lambda *_:pytest.fail("changed"))
    assert b.read("visit") == t


def test_custodian_cannot_certify_after_handoff(store):
    b,t = reserved(store)
    u = b.dispatch(t,action(),lambda *_:None)
    b.transfer(u,"next")
    b.verify = lambda _: True
    for who in ("desk","next"):
        with pytest.raises(Refused):
            b.observe(replace(proof(u),witness=who))


@pytest.mark.parametrize("honors_fence", [True, False])
def test_delayed_original_negative_control(store, honors_fence):
    """An untruthful fence is outside local control. Keep the counterexample."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered, resume = Event(), Event()
    effects = []
    b,t = reserved(store)
    def paused(old, raw):
        entered.set()
        assert resume.wait(20)
        if honors_fence:
            return None
        effects.append(old.attempt)
        return proof(old)

    def retry(new, raw):
        effects.append(new.attempt)
        return proof(new)

    with ThreadPoolExecutor() as pool:
        first = pool.submit(b.dispatch, t, action(), paused)
        try:
            assert entered.wait(20)
            peer = book(*store)
            u = peer.read(t.key)
            assert u.phase == "unknown"
            f = peer.observe(proof(u,"fenced"))
            assert peer.dispatch(f,action(),retry).phase == "delivered"
        finally:
            resume.set()
        result = first.result(timeout=20)
    if honors_fence:
        assert effects == [2] and result.phase == "delivered"
    else:
        assert effects == [2,1] and result.phase == "disputed" and result.outstanding
    assert replay(b.history(t.key),t.ledger,t.key) == result


def test_duplicate_key_does_not_rebind(store):
    b,t = reserved(store)
    other = req()
    other.transaction_intent.authorization_binding_digest = "other"
    result = book(*store,owner="other").reserve_idempotency(other)
    assert result.duplicate_detected
    assert b.read(t.key) == t and len(b.history(t.key)) == 1
    b.dispatch(t,action(),lambda started,raw: proof(started))
    assert book(*store).reserve_idempotency(req()).duplicate_detected
    assert len(b.history(t.key)) == 3


@pytest.fixture
def governed(tmp_path):
    from trusted_runtime.delivery import GovernedExecutor
    path = tmp_path / "governed.db"
    ledger = initialize(path, governed=True)
    def open_book(owner="Mara", remedy="assisted visit", people=("Mara","Tomas")):
        return GovernedExecutor(path, ledger, "clinic", owner,
            remedy=remedy, is_person=lambda who: who in people, authorize=lambda *_: True,
            verify=lambda p: p.witness == "independent" and p.reference.startswith("verified-"))
    return open_book


def test_governed_requires_named_owner_and_remedy(governed, tmp_path):
    with pytest.raises(Refused):
        governed(owner="desk")
    with pytest.raises(Refused):
        governed(remedy=" ")
    b = governed()
    with pytest.raises(Refused):
        book(tmp_path / "governed.db", b.ledger)
    b.reserve_idempotency(req())
    t, = b.outstanding()
    assert t.owner == "Mara" and t.remedy == "assisted visit"
    with pytest.raises(Refused):
        b.transfer(t,"desk")
    with pytest.raises(Refused):
        b.observe(proof(t))
    assert governed().read(t.key) == t


def test_governed_ledger_requires_separate_observation(governed):
    b = governed()
    b.reserve_idempotency(req())
    t, = b.outstanding()
    with pytest.raises(Refused, match="transport reply"):
        b.dispatch(t, action(), lambda started, _: proof(started))
    u, = governed().outstanding()
    assert u.phase == "unknown"
    with pytest.raises(Refused):
        governed(owner="Tomas",people=("Tomas",)).observe(proof(u))
    with pytest.raises(Refused):
        b.observe(replace(proof(u), witness="Mara"))
    assert b.observe(proof(u)).phase == "delivered"
    assert not governed().outstanding()


def test_governed_fence_never_releases_retry_or_proves_repair(governed):
    b = governed()
    b.reserve_idempotency(req())
    u = b.dispatch(b.read("visit"), action(), lambda *_: None)
    fence = proof(u,"fenced")
    f = b.observe(fence)
    nxt = b.transfer(f,"Tomas")
    successor = governed(owner="Tomas",remedy="other")
    assert successor.outstanding() == (nxt,)
    assert nxt.remedy == "assisted visit"
    with pytest.raises(Refused):
        successor.dispatch(nxt, action(), lambda *_: pytest.fail("resent"))
    repair = replace(proof(nxt,"repaired"), remedy=nxt.remedy)
    for p in (replace(repair, reference=fence.reference), replace(repair,remedy=None),
              replace(repair,remedy="other"), replace(repair,witness="Mara")):
        with pytest.raises(Refused):
            successor.observe(p)
    assert successor.outstanding() == (nxt,)
    assert successor.observe(repair).phase == "repaired"
    assert not governed().outstanding()
    assert successor.observe(replace(proof(u), reference=fence.reference)).phase == "disputed"
    assert governed().outstanding()[0].owner == "Tomas"


def test_deferred_governed_report_and_removed_store(governed, tmp_path):
    from trusted_runtime.integration.report import render_markdown_report
    b = governed()
    d = b.assemble(action())
    assert not d.vita_state["idempotency"]["reservation_attempted"]
    text = render_markdown_report(d)
    assert "shared SQLite ledger" in text and "no reservation attempted" in text
    assert b.outstanding() == ()
    (tmp_path / "governed.db").unlink()
    with pytest.raises(sqlite3.OperationalError):
        b.assemble(action())
