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


def test_reconciled_receipt_requires_live_tree_and_every_delta(tmp_path, monkeypatch):
    from scripts import verify_profile as check
    from scripts.provenance_utils import manifest_rows, canonical_json_bytes, sha256_hex_bytes
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    monkeypatch.setattr(check, "ROOT", tmp_path)
    monkeypatch.setattr(check, "IMPORT_RECEIPTS", receipts)
    row = next(r for r in manifest_rows(root/"provenance/imported-sources.tsv") if r["name"] == "CER-Telemetry")
    name = check._receipt_name(row["prefix"])
    data = json.loads((root/"provenance/import-receipts"/name).read_text())
    live, delta = data["reconciled_tree"], list(data["local_delta"])
    def read(*args):
        if args[0] == "show":
            return json.dumps({"receipt_digest": data["previous_receipt_digest"]})
        if args[0] == "diff-tree":
            return "\n".join(delta)
        return live
    monkeypatch.setattr(check, "_git", read)
    def verify():
        data.pop("receipt_digest")
        data["receipt_digest"] = sha256_hex_bytes(canonical_json_bytes(data))
        (receipts/name).write_text(json.dumps(data))
        return check._validate_import_receipt("cer-telemetry", row)
    assert not verify()
    data["local_delta"].pop()
    assert verify()
    data["local_delta"] = delta
    data["reconciled_tree"] = "0"*40
    assert verify()
