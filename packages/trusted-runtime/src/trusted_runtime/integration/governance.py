"""Decision replay uses the logged guard inputs. It never re-executes an action."""
import json
from math import isfinite

from trusted_runtime.integration.policy import guard_runtime_disposition
from trusted_runtime.shared.enums import AdapterProvenance, RuntimeDisposition
from trusted_runtime.shared.models import TripwireRecord
from trusted_runtime.shared.receipts import sha256_hex


def same_json(a, b):
    """JSON numbers have one type, distinct from booleans."""
    if type(a) in (int, float):
        return type(b) in (int, float) and a == b and isfinite(a)
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_json(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b))
    return a == b


def replay_guard(event, expected_digest):
    """The expected digest must come from a separately retained trustworthy record."""
    if event["policy"] not in ("guard/v1", "guard/v2") or sha256_hex(event) != expected_digest:
        raise ValueError("unrecognized or changed decision record")
    args = dict(event["inputs"])
    args["tripwire_records"] = [TripwireRecord.model_validate(t) for t in args["tripwire_records"]]
    result, note = guard_runtime_disposition(
        RuntimeDisposition(event["pre_guard"]),
        {k: AdapterProvenance(v) for k, v in event["provenance"].items()}, **args)
    if event["policy"] == "guard/v2":
        if result.value != event["guarded"]:
            raise ValueError("guard stage diverged")
        result, note = finish_reservation(result, note, event["reservation"])
    if (result.value, note) != (event["final"], event["reason"]):
        raise ValueError("decision replay diverged")
    return result

def finish_reservation(guarded, note, record):
    """Pure transition shared with replay. Never calls the executor or approver."""
    armed = record["approved"]
    needed = record["consequential"]
    key = record["key"]
    status = record["status"]
    if type(armed) is not bool or type(needed) is not bool or not record["binding"]:
        raise ValueError("malformed reservation")
    if armed:
        if record.get("verified") is not True or not needed or guarded is not RuntimeDisposition.PROCEED or not isinstance(key, str) or not key.strip():
            raise ValueError("reservation without authorization")
        if status == "duplicate":
            return RuntimeDisposition.HALT, "consequential key already reserved"
        if status != "reserved":
            raise ValueError("unconfirmed reservation")
    elif status != ("deferred" if needed and key else "not_applicable"):
        raise ValueError("unexpected reservation")
    elif needed and guarded is RuntimeDisposition.PROCEED:
        return RuntimeDisposition.CONFIRM_HUMAN, "fresh bound approval and key required"
    return guarded, note


def strict_object(text):
    """Reject ambiguous field occurrences at any depth before projecting findings."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate field")
            result[key] = value
        return result

    def finite(value):
        number = float(value)
        if not isfinite(number):
            raise ValueError("nonfinite number")
        return number

    obj = json.loads(text, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
    if type(obj) is not dict:
        raise ValueError("expected object")
    return obj
