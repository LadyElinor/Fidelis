from efm_council import governance_findings, run_council


def test_required_minority_is_retained_without_reclassifying_advice():
    record = run_council("Consider the proposed policy")
    record.synthesis.update(minority_report_required=True, suspension_protocol_triggered=True)
    record.round1[0].update(active=True, concerns=["who may object?"])
    result = governance_findings(record)
    assert result["suspended"] and result["contested"]
    assert any("who may object?" in r for r in result["minority_reports"])
    assert record.meta["advisory_only"] is True
