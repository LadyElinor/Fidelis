from examples.minimal_mcp_agent.council_gates import council_gates
from examples.minimal_mcp_agent.mock_ethics_council import MockEthicsCouncil
from examples.minimal_mcp_agent.sophron_ingest import VALID_RECORD_TYPES as ingest
from python_validator.sophron_validate import VALID_RECORD_TYPES as demo
import pytest


def test_dissent_and_stop_remain_separate():
    f = dict(schema="council-findings/v1", hazards=["a","b","c"], suspension_triggers=["stop"],
             contested=True, minority_reports=["one"], irreversibility_score=.7)
    assert council_gates(f) == {"hazards":"escalate", "minority":"escalate", "contested":"escalate",
                                "suspension":"block", "irreversibility":"escalate"}
    with pytest.raises(ValueError):
        council_gates(MockEthicsCouncil().evaluate_action("research").to_payload())
    assert len(ingest) == 10 and len(demo) == 3 and not ingest.intersection(demo)
