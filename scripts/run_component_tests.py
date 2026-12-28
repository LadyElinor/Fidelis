#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from provenance_utils import sha256_hex_bytes

PROFILE_PATHS = {
    "minimal": ROOT / "profiles/minimal.json",
    "all-real": ROOT / "profiles/all-real.json",
}
HARD_FAIL_STATUSES_BY_PROFILE = {
    "minimal": {"failed"},
    "all-real": {"failed", "unexpectedly_missing", "blocked"},
}


@dataclass
class Result:
    component: str
    command: list[str]
    status: str
    returncode: int | None
    classification: str
    reason_code: str | None = None
    reason: str | None = None
    expected_artifact: str | None = None
    stdout_path: str | None = None
    stderr_path: str | None = None
    stdout_digest: str | None = None
    stderr_digest: str | None = None
    started_at: str | None = None
    completed_at: str | None = None


def _load_profile(name: str) -> dict[str, object]:
    return json.loads(PROFILE_PATHS[name].read_text(encoding="utf-8"))


def _resolved_command(command: list[str]) -> tuple[list[str], bool]:
    executable = command[0]
    if os.name == "nt" and executable in {"npm", "npx"}:
        resolved = shutil.which(f"{executable}.cmd") or shutil.which(executable)
        if resolved is not None:
            return [resolved, *command[1:]], True
        return command, False
    return command, shutil.which(executable) is not None


def _should_editable_install(pyproject: Path) -> bool:
    if not pyproject.exists():
        return False
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    if "project" not in data and "build-system" not in data:
        return False
    tool = data.get("tool", {}) if isinstance(data.get("tool"), dict) else {}
    pytest_config = tool.get("pytest", {}) if isinstance(tool.get("pytest"), dict) else {}
    ini_options = pytest_config.get("ini_options", {}) if isinstance(pytest_config.get("ini_options"), dict) else {}
    if ini_options.get("pythonpath"):
        return False
    src_dir = pyproject.parent / "src"
    if src_dir.exists():
        return True
    setuptools_config = tool.get("setuptools", {}) if isinstance(tool.get("setuptools"), dict) else {}
    return bool(setuptools_config.get("packages") or setuptools_config.get("py-modules") or setuptools_config.get("package-dir"))


def _editable_install_target(pyproject: Path) -> str:
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))

    project = data.get("project", {})
    if not isinstance(project, dict):
        return "."

    optional = project.get("optional-dependencies", {})
    if isinstance(optional, dict) and "test" in optional:
        return ".[test]"

    return "."


def _pip_install_editable(cwd: Path, pyproject: Path) -> subprocess.CompletedProcess[str]:
    target = _editable_install_target(pyproject)
    base_command = [sys.executable, "-m", "pip", "install", "-e", target]
    completed = subprocess.run(base_command, cwd=cwd, check=False, capture_output=True, text=True)
    if completed.returncode != 0 and "externally-managed-environment" in completed.stderr:
        completed = subprocess.run(
            [*base_command, "--break-system-packages"],
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
        )
    return completed


def _pip_install_requirements(cwd: Path, requirements: Path) -> subprocess.CompletedProcess[str]:
    base_command = [sys.executable, "-m", "pip", "install", "-r", requirements.name]
    completed = subprocess.run(base_command, cwd=cwd, check=False, capture_output=True, text=True)
    if completed.returncode != 0 and "externally-managed-environment" in completed.stderr:
        completed = subprocess.run(
            [*base_command, "--break-system-packages"],
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
        )
    return completed


def _prepare_python_component(component: str, cwd: Path, command: list[str]) -> tuple[bool, int | None, str | None, str | None, str | None]:
    if command[:3] != [sys.executable, "-m", "pytest"]:
        return True, None, None, None, None

    pyproject = cwd / "pyproject.toml"
    requirements_dev = cwd / "requirements-dev.txt"

    if requirements_dev.is_file():
        completed = _pip_install_requirements(cwd, requirements_dev)
        if completed.returncode != 0:
            return (
                False,
                completed.returncode,
                "component_setup_failed",
                f"Development dependency installation failed for {component}",
                str(requirements_dev),
            )

    if _should_editable_install(pyproject):
        completed = _pip_install_editable(cwd, pyproject)
        if completed.returncode != 0:
            return False, completed.returncode, "component_setup_failed", f"Editable install failed for {component}", str(pyproject)

    return True, None, None, None, None


def _prepare_component(component: str, cwd: Path, command: list[str]) -> tuple[bool, int | None, str | None, str | None, str | None]:
    if component == "cer-telemetry":
        package_json = cwd / "package.json"
        if not package_json.exists():
            return False, None, "missing_component_manifest", f"No package.json exists at {package_json}", str(package_json)
        return True, None, None, None, None
    python_result = _prepare_python_component(component, cwd, command)
    if not python_result[0]:
        return python_result
    if component != "sophron-cer":
        return True, None, None, None, None
    if command[:2] != ["npm", "test"]:
        return True, None, None, None, None
    package_json = cwd / "package.json"
    if not package_json.exists():
        return False, None, "missing_component_manifest", f"No package.json exists at {package_json}", str(package_json)
    # Install from the lock even when a previous installation is present.
    package_lock = cwd / "package-lock.json"
    # Only for the imported script. Preserve the imported sources and lock.
    script = json.loads(package_json.read_text(encoding="utf-8")).get("scripts", {}).get("test")
    legacy = script == "node --test test/**/*.test.js"
    install = ["npm", "install"]
    if legacy:
        tests = sorted(p.relative_to(cwd).as_posix() for p in (cwd / "test").rglob("*.test.js") if p.is_file())
        if not tests:
            return False, None, "no_component_tests", "No SOPHRON tests discovered", str(cwd / "test")
        # Record the actual command and avoid Node 20's literal glob handling.
        command[:] = ["node", "--test", *tests]
        install.extend(["--ignore-scripts", "--no-save", "--package-lock=false", "pino-pretty@10.3.1"])
    elif package_lock.exists():
        install = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    install_command, available = _resolved_command(install)
    if not available:
        return False, None, "missing_node_tool", "npm is required to prepare sophron-cer", None
    completed = subprocess.run(install_command, cwd=cwd, check=False)
    if completed.returncode != 0:
        return False, completed.returncode, "component_setup_failed", "npm install failed while preparing sophron-cer", None
    return True, None, None, None, None


def _component_env(component: str) -> dict[str, str]:
    env = dict(os.environ)
    if component == "trusted-runtime":
        env["TRUSTED_RUNTIME_WORKSPACE_ROOT"] = str(ROOT)
        env["MEANING_ASSAY_SRC"] = str(ROOT / "packages" / "meaning-assay" / "src")
        env["ETHICS_COUNCIL_SRC"] = str(ROOT / "packages" / "ethics-council")
        env["TRUSTWORTHY_AGENT_STACK_SRC"] = str(ROOT / "packages" / "trustworthy-agent-stack")
        env["SOPHRON_CER_SRC"] = str(ROOT / "packages" / "sophron-cer")
        env["CER_TELEMETRY_SRC"] = str(ROOT / "packages" / "cer-telemetry")
        env["ATTEST_AGENT_CONLANG_SRC"] = str(ROOT / "packages" / "attest-agent-conlang")
    return env


def run(component: str, cwd: Path, command: list[str], required_components: set[str]) -> Result:
    reports = ROOT / "reports"
    logs_dir = reports / "component-logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    if not cwd.exists():
        status = "unexpectedly_missing" if component in required_components else "expected_not_applicable"
        return Result(component, command, status, None, "presence")
    prepare_ok, prepare_returncode, reason_code, reason, expected_artifact = _prepare_component(component, cwd, command)
    if not prepare_ok:
        status = "blocked" if component in required_components else f"expected_not_applicable"
        return Result(component, command, status, prepare_returncode, "tooling", reason_code, reason, expected_artifact)
    resolved_command, available = _resolved_command(command)
    if not available:
        status = "blocked" if component in required_components else f"expected_not_applicable"
        return Result(component, command, status, None, "tooling", "missing_runtime_tool", f"Command executable is unavailable: {command[0]}", None)

    started_at = datetime.now(timezone.utc).isoformat()
    completed = subprocess.run(resolved_command, cwd=cwd, check=False, capture_output=True, text=True, env=_component_env(component))
    completed_at = datetime.now(timezone.utc).isoformat()

    stdout_text = completed.stdout or ""
    stderr_text = completed.stderr or ""
    stdout_path = logs_dir / f"{component}.stdout.log"
    stderr_path = logs_dir / f"{component}.stderr.log"
    stdout_path.write_text(stdout_text, encoding="utf-8")
    stderr_path.write_text(stderr_text, encoding="utf-8")

    # A green partial suite is insufficient evidence for the full profile.
    incomplete = (component == "trusted-runtime" and component in required_components
                  and any(line.startswith("SKIPPED [") for line in stdout_text.splitlines()))
    return Result(
        component,
        command,
        "passed" if completed.returncode == 0 and not incomplete else "failed",
        completed.returncode,
        "execution",
        reason_code="incomplete_runtime_coverage" if incomplete else None,
        stdout_path=str(stdout_path.relative_to(ROOT)),
        stderr_path=str(stderr_path.relative_to(ROOT)),
        stdout_digest=sha256_hex_bytes(stdout_text.encode("utf-8")),
        stderr_digest=sha256_hex_bytes(stderr_text.encode("utf-8")),
        started_at=started_at,
        completed_at=completed_at,
    )


def _is_hard_failure(result: Result, required_components: set[str], hard_fail_statuses: set[str]) -> bool:
    return result.component in required_components and result.status in hard_fail_statuses


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=sorted(PROFILE_PATHS), default="minimal")
    args = parser.parse_args()

    profile = _load_profile(args.profile)
    required_components = set(profile["required_components"])
    commands: list[tuple[str, Path, list[str]]] = [
        ("fidelis-contracts", ROOT / "packages/fidelis-contracts", [sys.executable, "-m", "pytest", "-q"]),
        ("aconstellation", ROOT / "packages/aconstellation", [sys.executable, "-m", "pytest", "-q"]),
        ("meaning-assay", ROOT / "packages/meaning-assay", [sys.executable, "-m", "pytest", "-q"]),
        ("attest-agent-conlang", ROOT / "packages/attest-agent-conlang", [sys.executable, "-m", "pytest", "-q"]),
        ("trustworthy-agent-stack", ROOT / "packages/trustworthy-agent-stack", [sys.executable, "-m", "pytest", "-q", "tests"]),
        ("ethics-council", ROOT / "packages/ethics-council", [sys.executable, "-m", "pytest", "-q"]),
        ("cer-telemetry", ROOT / "packages/cer-telemetry", ["npm", "test"]),
        ("sophron-cer", ROOT / "packages/sophron-cer", ["npm", "test"]),
        # Install council and both telemetry consumers before collecting runtime tests.
        ("trusted-runtime", ROOT / "packages/trusted-runtime", [sys.executable, "-m", "pytest", "-q", "-rs"]),
    ]
    results = [run(*entry, required_components) for entry in commands]
    hard_fail_statuses = HARD_FAIL_STATUSES_BY_PROFILE[args.profile]
    all_required_passed = not any(_is_hard_failure(result, required_components, hard_fail_statuses) for result in results)

    reports = ROOT / "reports"
    reports.mkdir(exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile": args.profile,
        "production_cleared": False,
        "substantive_ethics_tested": False,
        "side_effects_allowed": False,
        "components_verified": args.profile == "all-real" and all_required_passed,
        "required_components": sorted(required_components),
        "results": [asdict(result) for result in results],
    }
    (reports / "component-tests.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    for result in results:
        detail = f" reason_code={result.reason_code}" if result.reason_code else ""
        print(f"{result.status.upper():<30} {result.component}{detail}")
    print(
        f"PROFILE={args.profile} PRODUCTION_CLEARED=false "
        f"SIDE_EFFECTS_ALLOWED=false SUBSTANTIVE_ETHICS_TESTED=false"
    )
    return 1 if any(_is_hard_failure(result, required_components, hard_fail_statuses) for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
