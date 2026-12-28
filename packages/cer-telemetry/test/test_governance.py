import unittest
from cer_telemetry.governance import METRICS, observation


class ObservationTest(unittest.TestCase):
    def test_binding(self):
        record = dict(kind="cer_telemetry_receipt_v0.1", receipt_sha256="sample", run_id="a",
                      manifest={"run_id":"a"}, metrics=[
                          dict(metric=n, value=0, num=0, den=1, low=0, high=1) for n in METRICS])
        f = dict(schema="council-findings/v1", decision_id="a", receipt="abc", hazards=[], contested=False,
                 minority_reports=[], suspension_triggers=[], fault_lines=[], unresolved_questions=[],
                 irreversibility_score=.4)
        copy = observation(record,f,"PROCEED")
        self.assertEqual(copy["origin"], "self_attested")
        f["decision_id"]="b"
        self.assertEqual(copy["findings"]["decision_id"], "a")
        with self.assertRaises(ValueError):
            observation(record,f,"PROCEED")
        f["decision_id"]="a"
        with self.assertRaises(ValueError):
            observation(record,f,"HALT")
