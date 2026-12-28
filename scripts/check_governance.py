"""Exercise pinned upstream checkouts alongside the reconciled subtrees."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

LOCK = Path(__file__).resolve().parents[1] / "profiles" / "governance.lock.json"
SOURCES = {"ETHICS_COUNCIL_SRC":"EthicsCouncil", "TRUSTWORTHY_AGENT_STACK_SRC":"TrustworthyAgentStack",
           "MEANING_ASSAY_SRC":"meaning-assay/src", "ATTEST_AGENT_CONLANG_SRC":"AttestAgentConlang",
           "SOPHRON_CER_SRC":"SOPHRON-CER", "CER_TELEMETRY_SRC":"CER-Telemetry"}


def check_sources(root, pins):
    required = {"TrustedRuntime", "unfinished-commonwealth"} | {s.split("/")[0] for s in SOURCES.values()}
    if set(pins) != required:
        raise ValueError("incomplete component manifest")
    for name, pin in pins.items():
        path = root / name
        if not (path / ".git").exists():
            raise ValueError(f"missing component {name}")
        def git(*args):
            return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()
        if git("rev-parse", "HEAD^{tree}") != pin["tree"] or git("status", "--porcelain", "--untracked-files=normal"):
            raise ValueError(f"unverified component {name}")


def run(root, lean):
    pins = json.loads(LOCK.read_text(encoding="utf-8"))
    check_sources(root, pins)
    with TemporaryDirectory() as tmp:
        env = dict(os.environ, TRUSTED_RUNTIME_WORKSPACE_ROOT=tmp, PYTHONDONTWRITEBYTECODE="1",
                   PYTHONPATH=str(root / "TrustedRuntime/src"))
        env.update({key:str(root / name) for key,name in SOURCES.items()})
        script = Path(__file__).with_name("governance_probe.py")
        for absent in [None, *SOURCES]:
            case = env.copy()
            if absent:
                case[absent] = str(Path(tmp) / "missing")
            subprocess.run([sys.executable, str(script), absent or "complete"], cwd=tmp, env=case, check=True)
        commonwealth = root / "unfinished-commonwealth"
        for command, module in [
            (["governance_experiment.py"], "Governance"),
            (["governance_experiment.py", "--reservations"], "Governance"),
            (["-m", "commonwealth.durable_delivery"], "DurableDelivery"),
        ]:
            compare(commonwealth, env, tmp, lean, command, module)


def compare(commonwealth, env, tmp, lean, command, module):
    args = [sys.executable, *command, "--runtime"]
    projection = Path(tmp)/"Projection.lean"
    if lean:
        args.extend(["--lean",str(projection)])
    subprocess.run(args, cwd=commonwealth, env=env, check=True)
    if lean:
        subprocess.run(["lake","build",f"Commonwealth.{module}"], cwd=commonwealth/"formal", check=True)
        subprocess.run(["lake","env","lean","-DwarningAsError=true",str(projection)],
                       cwd=commonwealth/"formal", check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path, help="parent of the clean pinned checkouts")
    parser.add_argument("--lean", action="store_true")
    args = parser.parse_args()
    run(args.workspace.resolve(), args.lean)
