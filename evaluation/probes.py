"""Generate and reconcile paired laboratory observations; never grant a release."""

import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path

import run
import methods
from check_scope import load_unique


def plan():
    goals = {k: v for k, v in run.catalog()["ziele"].items() if "01" <= v["feld"] <= "12"}
    specs = load_unique((run.HERE / "probes.yaml").read_text(encoding="utf-8"))
    if {key.partition(".")[0] for key in specs} != set(goals) | {"04"}:
        raise ValueError("Prüfziel fehlt oder unbekannt")
    cases = {}
    for key, (point, normal, a, challenge, b) in specs.items():
        goal = key.partition(".")[0]
        if goal == "04":
            goal = "SERIE" if key.endswith("history") else "RANG"
            field = "04"
        else:
            field = goals[goal]["feld"]
        if not point or not normal or not challenge or normal == challenge:
            raise ValueError(key)
        for phase, trigger, expected in (("normal", normal, a), ("control", challenge, b)):
            if not isinstance(expected, list) or any(type(v) not in (str, int) for v in expected):
                raise ValueError(key)
            cases[f"{key}.{phase}"] = dict(
                field=field, procedure=goals[goal]["pruefung"], trigger=trigger, measure=point, expected=expected
            )
    methods.assign(cases)
    return cases


def judge(expected, observed):
    if observed is None:
        return "open"
    if type(observed) is not list or any(type(v) not in (str, int) for v in observed):
        raise ValueError("Messwerte müssen Listen aus Text oder ganzen Zahlen sein")
    return "match" if observed == expected else "fail"


def assess(folder, cases, commit, *, suite=None, receiver_sha=None, sources=None):
    header = run.read(folder / "plan.json")
    guided = suite is None
    run.require(guided or suite in methods.SUITES)
    run.require(isinstance(header, dict) and "measurements" in header)
    measurements = header.pop("measurements")
    if guided:
        run.require(header.pop("guided", None) is True)
        sources = list(methods.originals(cases, commit, sources))
        run.require(header.pop("labs", None) == {suite: pin for suite, _, pin, _ in sources})
        run.require(
            {k: v for k, v in measurements.items() if k in cases and cases[k]["source"] in methods.SUITES}
            == {k: v for _, _, _, proofs in sources for k, v in proofs.items()}
        )
    if header != dict(commit=commit, cases=cases):
        raise ValueError("Abweichender Prüfplan oder Commit")
    counts = Counter()
    pending = {}
    fields = {}
    pairs = Counter()
    used = set()
    rows = run.read(folder / "observations.json")
    if not isinstance(rows, dict) or not rows.keys() <= cases.keys():
        raise ValueError("Unbekannte Beobachtungen")
    if not isinstance(measurements, dict) or not measurements.keys() <= rows.keys():
        raise ValueError("Unbekannte Messung")
    run.require(rows.keys() == cases.keys())
    if guided:
        methods.intake(folder, cases, commit, rows, measurements, receiver_sha)
    for key in measurements:
        run.require(cases[key]["source"] in (("reference", "lab", "lab_dialog") if guided else (suite,)))
    for key, case in cases.items():
        row = rows.get(key)
        if not guided and key not in measurements:
            run.require(row == dict(values=None, proof=None))
        if key in measurements and (
            not isinstance(row, dict) or not measurements[key] or row.get("proof") != measurements[key]
        ):
            raise ValueError(key)
        state = "open"
        if row is not None:
            if not isinstance(row, dict) or set(row) != {"values", "proof"}:
                raise ValueError(key)
            state = judge(case["expected"], row["values"])
            proof = row["proof"]
            if proof is not None:
                if not isinstance(proof, str) or not re.fullmatch(run.HEX, proof) or proof in used:
                    raise ValueError(key)
                path = (
                    folder / "evidence" / (key + ".json") if guided and case["source"] == "external" else folder / proof
                )
                if path.is_symlink() or not path.is_file() or path.stat().st_size == 0 or run.digest(path) != proof:
                    raise ValueError(key)
                if key in measurements:
                    data = run.read(path)
                    if case["source"] == "reference":
                        values, trace = methods.reference(key)
                        run.require(data == dict(commit=commit, case=key, values=values, trace=trace))
                    else:
                        run.require(data.get("suite") == case["source"])
                        methods.lab_audit.validate(key, data)
                    if data["case"] != key or data["commit"] != commit or not data["trace"]:
                        raise ValueError(key)
                    if (not guided or key.rsplit(".", 1)[0] not in methods.JUDGMENTS) and data["values"] != row[
                        "values"
                    ]:
                        raise ValueError(key)
                    if guided and data["values"] is None and state == "match" and data["trace"]["actions"]:
                        state = "fail"
                used.add(proof)
            elif state == "match":
                state = "open"
        fields.setdefault(case["field"], Counter())[state] += 1
        counts[state] += 1
        if state != "match":
            pending[key] = state
    for key in cases:
        if key.endswith(".normal"):
            states = {pending.get(key), pending.get(key.removesuffix(".normal") + ".control")}
            pairs["fail" if "fail" in states else "open" if "open" in states else "match"] += 1
    return dict(commit=commit, counts=counts, fields=fields, pairs=pairs, pending=pending, release=False)


def main():
    os.umask(0o077)
    commit = run.git_output("rev-parse", "HEAD").decode().strip()
    run.pin(commit)
    cases = plan()
    if not os.getenv("PROBES"):
        base = Path.home() / ".niles-eval"
        base.mkdir(mode=0o700, exist_ok=True)
        if base.resolve().is_relative_to(run.ROOT):
            raise ValueError("Prüfordner außerhalb des Projekts erforderlich")
        folder = Path(tempfile.mkdtemp(prefix="probes-", dir=base))
        methods.prepare(folder, cases, commit)
        report = assess(folder, cases, commit)
        print(f"Prüfplan und vier Referenzmessungen. PROBES={folder}")
        print(dict(Counter(c["method"] for c in cases.values())))
        return int(
            any(k in report["pending"] for k, c in cases.items() if c["source"] == "reference")
            or report["counts"]["fail"] > 0
        )
    folder = Path(os.environ["PROBES"]).resolve()
    if folder.is_relative_to(run.ROOT) or folder.stat().st_mode & 0o077:
        raise ValueError("Privater Prüfordner außerhalb des Projekts erforderlich")
    report = assess(folder, cases, commit, receiver_sha=os.getenv("RECEIVER_SHA"))
    print(json.dumps(report, indent=2))
    return int(bool(report["pending"]))


if __name__ == "__main__":
    raise SystemExit(main())
