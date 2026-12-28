"""Durable reservations in one trusted SQLite file. No built-in network transport."""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import json
import os
import sqlite3
import uuid
from typing import Callable

from trusted_runtime.action_identity import canonical_action_digest, canonical_intent_identity_payload
from trusted_runtime.shared.enums import RuntimeDisposition
from trusted_runtime.shared.receipts import canonical_json_bytes, sha256_hex


class Refused(ValueError):
    """Stale, inapplicable or untrusted request. Never retry a send on this error."""


@dataclass(frozen=True)
class Ticket:
    ledger: str
    key: str
    provider: str
    intent: str
    binding: str
    scope: str
    owner: str
    revision: int = 1
    attempt: int = 0
    phase: str = "reserved"
    remedy: str | None = None

    @property
    def outstanding(self):
        return self.phase not in ("delivered", "repaired")


@dataclass(frozen=True)
class Evidence:
    ledger: str
    key: str
    provider: str
    intent: str
    binding: str
    attempt: int
    outcome: str
    witness: str
    reference: str
    remedy: str | None = None


def _require(condition, message):
    if not condition:
        raise Refused(message)


def _name(value):
    return type(value) is str and bool(value) and value.strip() == value


def _matches(t, proof):
    return (type(proof.attempt) is int and 0 < proof.attempt <= t.attempt
            and all(getattr(proof, k) == getattr(t, k)
                    for k in ("ledger", "key", "provider", "intent", "binding"))
            and _name(proof.witness) and _name(proof.reference))


def _next(current, event):
    """Deterministic reduction. Does not repeat any authorization, I/O or effect."""
    kind, data = event["kind"], event["data"]
    if current is None:
        _require(kind == "reserve", "missing reservation")
        t = Ticket(**data)
        _require(t.phase == "reserved" and t.attempt == 0 and t.revision == 1
                 and (t.remedy is None or _name(t.remedy))
                 and all(_name(x) for x in (t.key, t.provider, t.owner, t.binding, t.intent, t.scope)),
                 "invalid reservation")
        return t
    t = replace(current, revision=current.revision + 1)
    if kind == "transfer":
        _require(t.outstanding and _name(data) and data != t.owner, "invalid successor")
        return replace(t, owner=data)
    if kind == "start":
        _require((t.phase == "reserved" or (t.phase == "fenced" and t.remedy is None))
                 and data == t.attempt + 1, "unsafe retry")
        return replace(t, attempt=data, phase="unknown")
    _require(kind == "observe", "unknown event")
    proof = Evidence(**data)
    _require(_matches(t, proof) and proof.outcome in ("fenced", "delivered", "repaired"),
             "unbound provider evidence")
    if t.phase == "fenced" and proof.outcome == "repaired" and t.remedy is not None:
        _require(proof.remedy == t.remedy, "repair evidence must identify the agreed remedy")
    if proof.attempt < t.attempt:
        # An earlier attempt was fenced before a later attempt was possible.
        _require(proof.outcome == "delivered", "stale evidence")
        return replace(t, phase="disputed")
    if t.phase == "unknown":
        _require(proof.outcome != "repaired", "exclude a late original before repair")
        return replace(t, phase=proof.outcome)
    if t.phase == "fenced" and proof.outcome == "repaired":
        return replace(t, phase="repaired")
    if ((t.phase == "delivered" and proof.outcome in ("fenced", "repaired"))
            or (t.phase in ("fenced", "repaired") and proof.outcome == "delivered")):
        return replace(t, phase="disputed")
    raise Refused("duplicate or unresolved conflicting evidence")


def replay(events, ledger, key):
    state = None
    prior = ""
    owners = set()
    references = set()
    for index, (seq, raw, digest) in enumerate(events, 1):
        event = json.loads(raw)
        _require(seq == index and event["prior"] == prior and sha256_hex(event) == digest,
                 "broken event sequence")
        if event["kind"] == "observe":
            _require(event["data"]["witness"] not in owners, "custodian cannot certify an outcome")
            if state is not None and state.remedy is not None:
                ref = event["data"]["reference"]
                if state.phase == "fenced" and event["data"]["outcome"] == "repaired":
                    _require(ref not in references, "repair needs separate evidence")
                references.add(ref)
        state = _next(state, event)
        owners.add(state.owner)
        _require(state.ledger == ledger and state.key == key, "wrong ledger or key")
        prior = digest
    return state


def initialize(path, *, governed=False):
    """Provision once. Persist the returned ledger ID outside the database."""
    path = Path(path).resolve()
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    ledger = uuid.uuid4().hex
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE identity (ledger TEXT PRIMARY KEY, version INTEGER NOT NULL)")
        db.execute("INSERT INTO identity VALUES (?,?)", (ledger, 2 if governed else 1))
        db.execute("""CREATE TABLE events (
            key TEXT NOT NULL, seq INTEGER NOT NULL, raw TEXT NOT NULL, digest TEXT NOT NULL,
            PRIMARY KEY (key,seq))""")
        db.commit()
    return ledger


class DurableExecutor:
    """Trusted composition boundary. Callbacks are supplied by the operator.

    Authority and evidence checks run under the local write lock and must be
    short, side-effect-free, and independent of the proposing agent.
    """
    _version = 1
    _remedy = None

    def __init__(self, path, ledger: str, provider: str, owner: str, *,
                 authorize: Callable[[str, Ticket, str], bool],
                 verify: Callable[[Evidence], bool]):
        _require(all(_name(x) for x in (ledger, provider, owner)), "missing identity")
        self.uri = Path(path).resolve().as_uri() + "?mode=rw"
        self.ledger, self.provider, self.owner = ledger, provider, owner
        self.authorize, self.verify = authorize, verify
        with self._transaction(False):
            pass

    @contextmanager
    def _transaction(self, write=True):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=15, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            _require(db.execute("SELECT ledger,version FROM identity").fetchall() == [(self.ledger, self._version)],
                     "wrong ledger or unsupported version")
            yield db
            db.commit()

    @staticmethod
    def _rows(db, key):
        return tuple(db.execute("SELECT seq,raw,digest FROM events WHERE key=? ORDER BY seq", (key,)))

    def _read(self, db, key):
        return replay(self._rows(db, key), self.ledger, key)

    def history(self, key):
        with self._transaction(False) as db:
            rows = self._rows(db, key)
            replay(rows, self.ledger, key)
            return rows

    def read(self, key):
        with self._transaction(False) as db:
            return self._read(db, key)

    def outstanding(self):
        with self._transaction(False) as db:
            rows = [self._read(db, key) for key, in db.execute("SELECT DISTINCT key FROM events ORDER BY key")]
            return tuple(t for t in rows if t.outstanding)

    def _append(self, db, key, current, kind, data):
        prior = "" if current is None else db.execute(
            "SELECT digest FROM events WHERE key=? AND seq=?", (key, current.revision)).fetchone()[0]
        event = dict(kind=kind, data=data, prior=prior)
        t = _next(current, event)
        db.execute("INSERT INTO events VALUES (?,?,?,?)",
                   (key, t.revision, canonical_json_bytes(event).decode(), sha256_hex(event)))
        return t

    def _check(self, verb, t, actor):
        _require(self.authorize(verb, t, actor) is True, "fresh authority required")

    def reserve_idempotency(self, request):
        from trusted_runtime.integration.engine import _reservation_result
        intent, key = request.transaction_intent, request.key
        _require(request.runtime_disposition is RuntimeDisposition.PROCEED and _name(key)
                 and key == intent.idempotency_key and intent.exact_approval_scope == request.exact_approval_scope
                 and intent.exact_approval_scope != "general" and _name(intent.claimed_approval_reference),
                 "incomplete consequential authorization")
        ticket = Ticket(self.ledger, key, self.provider, intent.intent_digest,
                        intent.authorization_binding_digest, intent.exact_approval_scope, self.owner, remedy=self._remedy)
        with self._transaction() as db:
            existing = self._read(db, key)
            if existing is None:
                self._check("reserve", ticket, self.owner)
                self._append(db, key, None, "reserve", asdict(ticket))
        result = _reservation_result(request, existing is not None, True)
        result.reservation_scope = "shared_ledger"
        result.reservation_durability = "sqlite_full"
        result.reservation_boundary = self.ledger
        reservation = result.executor_reservation
        reservation.executor_interface = reservation.receipt.executor_interface = type(self).__name__ + ".reserve_idempotency"
        reservation.executor_boundary = "committed_local_reservation"
        reservation.durability = "sqlite_full"
        reservation.receipt.preview_only = False
        reservation.receipt.durable = True
        reservation.receipt.receipt_kind = "ledger_reservation"
        return result

    def _current(self, db, expected):
        t = self._read(db, expected.key)
        _require(t == expected and t is not None and t.owner == self.owner and t.provider == self.provider,
                 "stale revision, owner or provider")
        return t

    def transfer(self, expected: Ticket, successor: str):
        with self._transaction() as db:
            t = self._current(db, expected)
            self._check("transfer", t, self.owner)
            self._check("accept", t, successor)
            return self._append(db, t.key, t, "transfer", successor)

    def observe(self, proof: Evidence):
        """Allow late evidence after handoff. Never call a provider from reconciliation."""
        _require(type(proof) is Evidence, "expected provider evidence")
        with self._transaction() as db:
            rows = self._rows(db, proof.key)
            t = replay(rows, self.ledger, proof.key)
            _require(t is not None and self.provider == t.provider and _matches(t, proof),
                     "evidence does not match a known attempt")
            # A handoff cannot turn a prior custodian into an independent witness.
            for _, raw, _ in rows:
                previous = json.loads(raw)
                if previous["kind"] == "reserve":
                    _require(proof.witness != previous["data"]["owner"], "self certification")
                if previous["kind"] == "transfer":
                    _require(proof.witness != previous["data"], "self certification")
            _require(self.verify(proof) is True, "unverified evidence")
            if (t.remedy is not None and proof.attempt == t.attempt and
                    (t.phase, proof.outcome) in {("unknown", "delivered"), ("fenced", "repaired")}):
                _require(self._is_person(t.owner) is True, "assign a current custodian before closure")
            for _, raw, _ in rows:
                old = json.loads(raw)
                if old["kind"] == "observe" and Evidence(**old["data"]) == proof:
                    return t
                if (t.remedy is not None and t.phase == "fenced" and proof.outcome == "repaired"
                        and old["kind"] == "observe"
                        and old["data"]["reference"] == proof.reference):
                    raise Refused("outcome needs separate evidence")
            return self._append(db, t.key, t, "observe", asdict(proof))

    def dispatch(self, expected: Ticket, action, send: Callable[[Ticket, bytes], Evidence | None]):
        """One explicit attempt. A missing answer, crash or exception leaves an open duty."""
        from trusted_runtime.integration.engine import _exact_approval_scope_for_action
        action = action.model_copy(deep=True)
        payload = canonical_intent_identity_payload(action)
        with self._transaction() as db:
            t = self._current(db, expected)
            _require(t.phase in ("reserved", "fenced"), "delivery unresolved or closed")
            _require(payload["idempotency_key"] == t.key and _exact_approval_scope_for_action(action) == t.scope
                     and sha256_hex(payload) == t.intent and canonical_action_digest(action) == t.binding,
                     "action changed since approval")
            self._check("dispatch", t, self.owner)
            started = self._append(db, t.key, t, "start", t.attempt + 1)
        # Commit uncertainty before crossing the provider boundary. Never
        # compensate or retry on a timeout. The provider must honor fences.
        answer = send(started, canonical_json_bytes(payload))
        if answer is None:
            return self.read(t.key)
        _require(started.remedy is None, "transport reply cannot settle a governed duty")
        _require(type(answer) is Evidence and _matches(started, answer)
                 and answer.attempt == started.attempt, "wrong provider response")
        return self.observe(answer)


class GovernedExecutor(DurableExecutor):
    """A v2 ledger has no resend path. Only separate observation settles a duty."""
    _version = 2

    def __init__(self, path, ledger, provider, owner, *, remedy, is_person, authorize, verify):
        _require(_name(remedy), "a remedy is required")
        _require(_name(owner) and is_person(owner) is True, "named person required")
        self._remedy = remedy
        self._is_person = is_person
        super().__init__(path, ledger, provider, owner, authorize=authorize, verify=verify)

    def _check(self, verb, t, actor):
        _require(_name(actor) and self._is_person(actor) is True, "unrecognized custodian")
        super()._check(verb, t, actor)

    def _read(self, db, key):
        t = super()._read(db, key)
        _require(t is None or _name(t.remedy), "ungoverned reservation")
        return t

    def assemble(self, action, adapters=None, *, authorize_reservation=None):
        """Required-ledger entry point. Reject fallback even on a deferred decision."""
        from trusted_runtime.integration.engine import assemble_execution_decision
        with self._transaction(False):
            pass
        result = assemble_execution_decision(action, adapters, reservation_executor=self,
                                             authorize_reservation=authorize_reservation)
        state = result.vita_state["idempotency"]
        _require(state["reservation_boundary"] == self.ledger
                 and state["reservation_durability"] == "sqlite_full"
                 and state["executor_reservation"]["receipt"]["durable"] is state["reservation_attempted"],
                 "missing governed reservation boundary")
        return result
