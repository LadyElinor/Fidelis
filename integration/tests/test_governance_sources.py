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


def test_imported_sophron_collects_flat_and_nested_files(tmp_path, monkeypatch):
    from scripts import run_component_tests as runner
    import subprocess
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"test": "node --test test/**/*.test.js"}}))
    cmd = ["npm", "test"]
    assert runner._prepare_component("sophron-cer", tmp_path, cmd)[2] == "no_component_tests"
    (tmp_path / "test/sub").mkdir(parents=True)
    for name in ["a.test.js", "sub/b.test.js", "fixture.js"]:
        (tmp_path / "test" / name).touch()
    installs = []
    monkeypatch.setattr(runner, "_resolved_command", lambda args: (args, True))
    def install(args, **kwargs):
        installs.append(args)
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(runner.subprocess, "run", install)
    assert runner._prepare_component("sophron-cer", tmp_path, cmd)[0]
    assert cmd == ["node", "--test", "test/a.test.js", "test/sub/b.test.js"]
    assert "--no-save" in installs[0] and "--package-lock=false" in installs[0]
