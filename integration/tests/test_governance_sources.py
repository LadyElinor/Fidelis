import importlib.util
import json
from pathlib import Path
import pytest

root = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_governance", root/"scripts/check_governance.py")
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


def test_missing_checkout_cannot_pass_as_live(tmp_path):
    pins = json.loads(profile.LOCK.read_text())
    assert all(len(row["tree"]) == len(row["commit"]) == 40 for row in pins.values())
    with pytest.raises(ValueError, match="missing component"):
        profile.check_sources(tmp_path, pins)
    pins.pop("TrustedRuntime")
    with pytest.raises(ValueError, match="incomplete"):
        profile.check_sources(tmp_path, pins)
