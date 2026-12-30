"""Collect measured values from explicit offline or sandboxed lab tests."""

import hashlib
import json
import os
from pathlib import Path
import sys
import secrets
import tempfile

import lab_audit
import local
import probes
import run


from methods import SUITES


def collect(folder, cases, commit, suite, raw, code):
    tests = raw["tests"]
    if code not in (0, 1) or not tests or raw["exitcode"] != code or raw["summary"]["collected"] != len(tests):
        raise ValueError("Unvollständige Testsammlung")
    rows = {key: dict(values=None, proof=None) for key in cases}
    seen = set()
    errors = {}
    for test in tests:
        prefix = f"tests/evals/{suite}.py::test_measure["
        node = test["nodeid"]
        key = node[len(prefix) : -1]
        if not node.startswith(prefix) or not node.endswith("]") or key not in cases or key in seen:
            raise ValueError(node)
        seen.add(key)
        if test["outcome"] != "passed" or any(
            test.get(p, {}).get("outcome") != "passed" for p in ("setup", "call", "teardown")
        ):
            errors[key] = test["outcome"]
            continue
        data = test["metadata"]
        if data["case"] != key or not data["trace"]:
            raise ValueError(key)
        probes.judge(cases[key]["expected"], data["values"])
        payload = json.dumps(dict(commit=commit, suite=suite, **data), sort_keys=True, allow_nan=False).encode()
        digest = hashlib.sha256(payload).hexdigest()
        with (folder / digest).open("xb") as f:
            f.write(payload)
        rows[key] = dict(values=data["values"], proof=digest)
    if seen != {key + "." + phase for key in SUITES[suite] for phase in ("normal", "control")}:
        raise ValueError("Unvollständiges Fallpaar")
    run.write(
        folder / "plan.json",
        dict(commit=commit, cases=cases, measurements={k: v["proof"] for k, v in rows.items() if v["proof"]}),
    )
    run.write(folder / "observations.json", rows)
    report = probes.assess(folder, cases, commit, suite=suite)
    report["selected_counts"] = {
        name: sum(report["pending"].get(k, "match") == name for k in seen) for name in ("match", "fail", "open")
    }
    report.update(errors=errors, selected=len(seen), suite=suite)
    run.write(folder / "report.json", report)
    lab_audit.audit(folder, commit, suite, SUITES[suite], code)
    receipt = folder / "lab.json"
    run.write(receipt, lab_audit.manifest(folder, commit, suite, secrets.token_hex(16), code))
    return report


def main(model):
    os.umask(0o077)
    commit = local.git("rev-parse", "HEAD")
    run.pin(commit)
    cases = probes.plan()
    if local.BASE.resolve().is_relative_to(run.ROOT):
        raise ValueError("Privater Ordner außerhalb des Projekts erforderlich")
    local.BASE.mkdir(mode=0o700, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="lab-", dir=local.BASE))
    print("PROBES=" + str(folder), flush=True)
    suite = "lab_dialog" if model else "lab"
    path = folder / "pytest.json"
    args = [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-q",
        "-o",
        "addopts=",
        "--json-report",
        f"--json-report-file={path}",
        f"tests/evals/{suite}.py",
    ]
    if model:
        with local.isolated(folder) as (prefix, env, context):
            run.local_port(env["LLM_BASE_URL"])
            result = local.command([*prefix, *args], env=dict(env, NILES_LAB_OUTPUT=str(folder)))
    else:
        env = dict(HOME=str(folder), PATH=os.environ["PATH"], PYTHONNOUSERSITE="1")
        result = local.command(args, env=env)
    run.pin(commit)
    report = collect(folder, cases, commit, suite, run.read(path), result.returncode)
    print(probes.methods.LABS[suite] + "_SHA=" + run.digest(folder / "lab.json"), flush=True)
    print(json.dumps({k: v for k, v in report.items() if k != "pending"}, indent=2))
    print("Offene Fälle und Abweichungen:", folder / "report.json")
    return int(bool(report["selected_counts"]["fail"] or report["selected_counts"]["open"] or result.returncode))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] == ["model"]))
