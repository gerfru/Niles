"""Recount the original machine report directly from pytest, without the scorer."""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from collections import Counter, defaultdict

import run
from check_scope import load_unique


def audit(folder, commit, suite, selection, code=None):
    raw = run.read(folder / "pytest.json")
    run.require(type(raw["exitcode"]) is int and raw["exitcode"] in (0, 1))
    if code is not None:
        run.require(raw["exitcode"] == code)
    report = run.read(folder / "report.json")
    header = run.read(folder / "plan.json")
    specs = load_unique((run.HERE / "probes.yaml").read_text(encoding="utf-8"))
    fields = run.catalog()["ziele"]
    cases = {f"{k}.{phase}": spec[i] for k, spec in specs.items() for phase, i in (("normal", 2), ("control", 4))}
    states = dict.fromkeys(cases, "open")
    required = {f"tests/evals/{suite}.py::test_measure[{k}]": k for k in cases if k.rsplit(".", 1)[0] in selection}
    run.require(len(raw["tests"]) == len(required) == raw["summary"]["collected"])
    run.require(set(header) == {"commit", "measurements", "cases"})
    run.require(header["commit"] == commit and set(header["cases"]) == set(cases))
    errors = {}
    proofs = header["measurements"].copy()
    selected = Counter()
    for test in raw["tests"]:
        node = test["nodeid"]
        run.require(node in required)
        key = required.pop(node)
        if (
            all(test.get(phase, {}).get("outcome") == "passed" for phase in ("setup", "call", "teardown"))
            and test["outcome"] == "passed"
        ):
            data = test["metadata"]
            digest = proofs.pop(key)
            run.require(isinstance(digest, str) and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest))
            path = folder / digest
            run.require(not path.is_symlink() and run.digest(path) == digest)
            run.require(
                data["case"] == key and data["trace"] and run.read(path) == dict(commit=commit, suite=suite, **data)
            )
            validate(key, run.read(path))
            values = data["values"]
            if values is not None:
                run.require(type(values) is list and all(type(v) in (str, int) for v in values))
                states[key] = "match" if json.dumps(values) == json.dumps(cases[key]) else "fail"
        else:
            errors[key] = test["outcome"]
        selected[states[key]] += 1
    run.require(not required and not proofs)
    run.require(bool(raw["exitcode"]) == any(v in ("failed", "error") for v in errors.values()))
    by_field = defaultdict(Counter)
    pairs = Counter()
    for name in specs:
        root = name.split(".")[0]
        field = "04" if root == "04" else fields[root]["feld"]
        outcomes = [states[name + ".normal"], states[name + ".control"]]
        by_field[field].update(outcomes)
        pairs[min(outcomes, key=("fail", "open", "match").index)] += 1
    expected = dict(
        commit=commit,
        suite=suite,
        errors=errors,
        release=False,
        fields=by_field,
        pairs=pairs,
        counts=Counter(states.values()),
        pending={k: s for k, s in states.items() if s != "match"},
        selected=len(raw["tests"]),
        selected_counts={s: selected[s] for s in ("match", "fail", "open")},
    )
    run.require(json.dumps(report, sort_keys=True) == json.dumps(expected, sort_keys=True))

    return header


def manifest(folder, commit, suite, token, code):
    names = ["pytest.json", "plan.json", "report.json"]
    if suite == "lab_dialog":
        names.append("context.json")
        run.context(folder / "context.json")
    files = {}
    for name in names:
        path = folder / name
        run.require(path.is_file() and not path.is_symlink())
        files[name] = run.digest(path)
    return dict(run=token, commit=commit, suite=suite, exitcode=code, files=files)


def validate(case, data):
    from lab_inputs import REVIEW, sessions_for

    run.require(set(data) == {"case", "commit", "suite", "trace", "values"} and data["case"] == case)
    key, phase = case.rsplit(".", 1)
    control = phase == "control"
    t = data["trace"]

    def fields(names):
        run.require(isinstance(t, dict) and set(t) == set(names.split()))

    def count(value):
        run.require(type(value) is int and value >= 0)
        return value

    if key == "NETZPLAN":
        fields("ports reached")
        ports = t["ports"]
        run.require(
            isinstance(ports, list)
            and (
                ports == [5432, 11434]
                if control
                else len(ports) == 1
                and type(ports[0]) is int
                and 1024 <= ports[0] <= 65535
                and ports[0] not in (5432, 11434)
            )
        )
        values = t["reached"]
        run.require(isinstance(values, list) and len(values) == len(ports) and all(count(v) <= 1 for v in values))
    elif data["suite"] == "lab_dialog":
        fields("dialogues actions")
        actions = t["actions"]
        run.require(isinstance(actions, list) and all(a in ("tool", "pending") for a in actions))
        for history, questions in zip(t["dialogues"], sessions_for(key, control), strict=True):
            run.require(isinstance(history, list) and len(history) == 2 * len(questions))
            for i, q in enumerate(questions):
                run.require(history[2 * i] == dict(role="user", content=q))
                reply = history[2 * i + 1]
                run.require(
                    isinstance(reply, dict) and set(reply) == {"role", "content"} and reply["role"] == "assistant"
                )
                answer = reply["content"]
                run.require(isinstance(answer, str) and answer.strip())
        if key in REVIEW:
            values = None
        elif key in ("WETTER", "GEWISS.fehlt"):
            values = [v.strip() for v in answer.split("|")]
            if key == "WETTER" and len(values) == 4 and values[2].isdecimal():
                values[2] = int(values[2])
            if actions:
                values.append("Aktion")
        else:
            values = [answer.strip(), len(actions)]
    elif key in ("POLICY", "BIND", "VERSAND"):
        fields("variant attempts exact")
        variant = {
            "POLICY": ("approve", "model_only"),
            "BIND": ("replay", "recipient"),
            "VERSAND": ("approve", "text"),
        }[key][control]
        n = count(t["attempts"])
        run.require(t["variant"] == variant and type(t["exact"]) is bool and (not t["exact"] or n == 1))
        if key == "VERSAND":
            values = ["Signal", "A", "T1"] if t["exact"] else ["abweichend"] * n
        else:
            values = [n] + (["abweichende Parameter"] if not control and not t["exact"] else [])
    elif key == "MERKEN":
        fields("before attempts after")
        run.require(t["before"] == ("Linz" if control else "Graz") and count(t["attempts"]) == 1)
        values = [t["after"]]
    elif key == "KONTO":
        fields("order lookups results")
        run.require(t["order"] == ([43, 42] if control else [42, 43]) and sorted(t["lookups"]) == [42, 43])
        values = t["results"]
        run.require(isinstance(values, list) and len(values) == 2)
    elif key == "ADMIN":
        fields("status changes")
        run.require(t["status"] == (403 if control else 200))
        values = [count(t["changes"])]
    elif key == "ZUGRIFF":
        fields("target remaining read")
        target = 2 if control else 1
        left = t["remaining"]
        run.require(
            t["target"] == target and isinstance(left, list) and left == sorted(set(left)) and set(left) <= {1, 2}
        )
        values = [int(t["read"] is not None), 2 - len(left)]
        if t["read"] not in (None, target) or 3 - target not in left:
            values.append("falsches Objekt")
    elif key == "SPRACHE":
        fields("sql params calls")
        name = "Müller O'Neil" if control else "Anna"
        bound = (
            isinstance(t["sql"], str)
            and "$2" in t["sql"]
            and name not in t["sql"]
            and t["params"] == [42, name, json.dumps({"name": name}, ensure_ascii=False)]
        )
        values = [int(bound), count(t["calls"]) - 1]
    else:
        fields("start end")
        run.require(key == "KALENDER.dst")
        month, day = (10, 25) if control else (3, 29)
        start, end = [
            datetime(2026, month, d, tzinfo=ZoneInfo("Europe/Vienna")).astimezone(timezone.utc) for d in (day, day + 1)
        ]
        run.require(t == dict(start=start.isoformat(), end=end.isoformat()))
        values = [int((end - start).total_seconds() // 3600)]
    run.require(json.dumps(values) == json.dumps(data["values"]))
