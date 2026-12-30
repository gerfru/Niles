"""Supplement the full receipt. Never promote lab or pytest results to manual judgments."""

import hashlib
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import lab_runner
import local
import methods
import pairs
import probes
import progress
import run
import traceability


def selectors(targets):
    # A whole file subsumes individual nodes. S6 is already in the core receipt.
    chosen = set(targets)
    return sorted(t for t in chosen if "::test_s6_" not in t and ("::" not in t or t.partition("::")[0] not in chosen))


def measure(folder, prefix, env, targets):
    path = folder / "pytest.json"
    args = [
        *prefix,
        *local.PY,
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "--json-report",
        f"--json-report-file={path}",
        *targets,
    ]
    with (folder / "pytest.log").open("x") as log:
        code = progress.run_pytest(args, cwd=local.ROOT, env=env, log=log)
    raw = run.read(path)
    run.require(code in (0, 1) and code == raw["exitcode"])
    return raw


def technical(raw):
    states = {t["nodeid"]: t["outcome"] for t in raw["tests"]}
    summary = raw["summary"]
    run.require(states and len(states) == len(raw["tests"]) == summary["collected"] - summary.get("deselected", 0))
    run.require(not any("::test_s6_" in key for key in states))
    counts = Counter(states.values())
    run.require(len(states) == summary["total"] and all(summary[k] == v for k, v in counts.items()))
    run.require(bool(raw["exitcode"]) == bool(counts["failed"] + counts["error"]))
    return dict(counts=dict(counts), pending={k: v for k, v in states.items() if v != "passed"})


def outline(dest, port, *, production=False):
    args = [*local.PY, "-u", "-m", "tests.evals.outline_p5", str(dest), str(port)]
    if production:
        args.append("--production")
    local.command(args, check=True)
    return run.read(dest / "summary.json")


def outline_changes(before, after):
    if before["protocol"] != after["protocol"] or before["models"] != after["models"]:
        raise ValueError("Outline-Vergleich erfordert dasselbe Prüfblatt und dieselben Modelle")
    keys = ("variants",) if "variants" in after else ("JSON", "P4")
    if "changes" in after:
        keys += ("stable", "changes")
    return {key: [before[key], after[key]] for key in keys if before[key] != after[key]}


LABELS = {"correct", "irrelevant", "unsupported", "conflict", "partial", "abstention", "error"}


def shadow(folder, reviews):
    """Compare optional suggestions without contributing to human verdicts."""
    path = folder / "shadow.json"
    run.require(not path.is_symlink())
    pilot = run.read(path)
    run.require(pilot["blind_sha256"] == run.digest(folder / "blind.json"))
    run.require(re.fullmatch(run.HEX, pilot["model_digest"]) and re.fullmatch(r"v[1-9]\d*", pilot["rubric"]))
    blind = run.read(folder / "blind.json")
    sources = {row["id"]: len(row["sources"]) for row in blind}
    proposals = pilot["proposals"]
    run.require(len(sources) == len(blind) and isinstance(proposals, dict) and proposals.keys() <= sources.keys())
    counts = Counter(compared=0, false_accept=0, false_reject=0, unknown=0)
    for key, proposal in proposals.items():
        label, refs = proposal["label"], proposal["sources"]
        run.require(label in LABELS | {"unknown"} and isinstance(refs, list))
        run.require(all(type(i) is int and 1 <= i <= sources[key] for i in refs))
        run.require(label == "unknown" or refs or not sources[key])
        if label == "unknown":
            counts["unknown"] += 1
        elif key in reviews:
            counts["compared"] += 1
            counts["false_accept"] += label == "correct" and reviews[key] != "correct"
            counts["false_reject"] += label != "correct" and reviews[key] == "correct"
    return dict(counts, proposed=len(proposals), model_digest=pilot["model_digest"], rubric=pilot["rubric"])


def prompt_review(folder):
    path = folder / "reviews.json"
    reviews = run.read(path) if path.exists() else {}
    rows = run.read(folder / "answers.json")
    run.require(
        isinstance(reviews, dict)
        and reviews.keys() <= {r[key] for r in rows for key in ("review_id", "raw_review_id") if key in r}
        and all(isinstance(v, str) and v in LABELS for v in reviews.values())
    )
    result = {}
    for mode in sorted({r["mode"] for r in rows}):
        group = [r for r in rows if r["mode"] == mode]

        def counts(items, key="review_id"):
            return Counter(reviews.get(r[key], "open") for r in items)

        if not group[0].get("holdout") and not group[0].get("retrieval_test"):
            result[mode] = dict(counts(group))
            continue
        primary = counts(r for r in group if r["seed"] == 42 and not r.get("intervention"))
        result[mode] = dict(
            primary=dict(primary),
            repeats=dict(counts(r for r in group if r["seed"] != 42)),
            accuracy=None if primary["open"] else primary["correct"] / primary.total(),
        )
        if group[0].get("retrieval_test"):
            result[mode]["interventions"] = dict(counts(r for r in group if r["intervention"]))
        if "raw_review_id" in group[0]:
            main = [r for r in group if r["seed"] == 42]
            raw = counts(main, "raw_review_id")
            result[mode].update(
                raw_primary=dict(raw),
                raw_accuracy=None if raw["open"] else raw["correct"] / raw.total(),
                raw_repeats=dict(counts((r for r in group if r["seed"] != 42), "raw_review_id")),
                correct_raw_rejected=None
                if raw["open"]
                else sum("rejection" in r and reviews[r["raw_review_id"]] == "correct" for r in main),
                incorrect_passed=None
                if primary["open"]
                else sum("rejection" not in r and reviews[r["review_id"]] != "correct" for r in main),
            )
            for key, subset in (
                ("conflicts", [r for r in main if r["group"] == "conflict"]),
                ("missing", [r for r in main if not r["expected"]]),
            ):
                result[mode][key] = dict(counts(subset))
    return result


def review_supplement(folder):
    result = {"review": prompt_review(folder)}
    path = folder / "reviews.json"
    reviews = run.read(path) if path.exists() else {}
    strata = {}
    seed = 42
    for row in run.read(folder / "answers.json"):
        if not row.get("retrieval_test") or row["seed"] != 42 or row["intervention"]:
            continue
        if reviews.get(row["review_id"]) != "correct":
            continue
        group = (row["mode"], row["lang"], row["group"])
        rank = hashlib.sha256(f"{seed}:{row['number']}".encode()).digest()
        if group not in strata or rank < strata[group][0]:
            strata[group] = (rank, row["review_id"])
    result["sample"] = dict(seed=seed, ids=[strata[k][1] for k in sorted(strata)])
    if (folder / "shadow.json").exists():
        result["shadow"] = shadow(folder, reviews)
    return result


def collect(folder, pin, prefix, env, targets, receipt):
    run.pin(pin)
    summary = dict(commit=pin, receipt=receipt, stages={}, files={})
    stages = summary["stages"]
    cases = probes.plan()
    sources = {}

    def stage(name, action):
        print(f"Prüfe {name} …", flush=True)
        dest = folder / (f"{name}-{folder.name}" if name in ("pairs", "probes") else name)
        dest.mkdir(mode=0o700)
        try:
            stages[name] = action(dest)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            stages[name] = dict(error=type(exc).__name__)
            print(f"{name} unvollständig. Prüfe {dest}", flush=True)

        stages[name]["folder"] = dest.name

    def lab(dest):
        name = dest.name
        model = name == "lab_dialog"
        if model:
            shutil.copyfile(folder / "context.json", dest / "context.json")
        lab_env = dict(env, NILES_LAB_OUTPUT=str(dest)) if model else env
        raw = measure(dest, prefix if model else offline, lab_env, [f"tests/evals/{name}.py"])
        result = lab_runner.collect(dest, cases, pin, name, raw, raw["exitcode"])
        var = methods.LABS[name]
        sources[var] = str(dest)
        sources[var + "_SHA"] = run.digest(dest / "lab.json")
        return dict(counts=result["selected_counts"], errors=result["errors"])

    def extra(dest):
        args = [*selectors(targets), "-k", "not test_s6_"]
        extra_env = env.copy()
        if "LAB_OFFLINE" in sources:
            extra_env["NILES_EVAL_OFFLINE_REPORT"] = str(folder / "lab/pytest.json")
        return technical(measure(dest, offline, extra_env, args))

    def plans(dest):
        rows, _ = run.inventory(details=True)
        catalog = run.catalog()
        trace = traceability.index(catalog, {k: v["Ziele"] for k, v in rows.items()}, cases, rows=rows)
        run.write(dest / "trace.json", trace)
        planned = pairs.plan(catalog, trace)
        pairs.prepare(dest, pin, "selfhost", planned)
        return dict(prepared=len(planned), status="open")

    def guided(dest):
        methods.prepare(dest, cases, pin, sources=sources)
        result = probes.assess(dest, cases, pin, sources=sources)
        run.write(dest / "report.json", result)
        return dict(counts=result["counts"], pending=result["pending"])

    offline = local.sandbox(offline=True)
    stage("lab", lab)
    stage("lab_dialog", lab)
    stage("technical", extra)
    stage("pairs", plans)
    stage("probes", guided)
    stage("outline", lambda dest: outline(dest, run.local_port(env["LLM_BASE_URL"]), production=True))
    run.pin(pin)
    for stage_info in stages.values():
        for path in (folder / stage_info["folder"]).iterdir():
            if not path.is_file() or path.suffix == ".log":
                continue
            if path.name not in ("reviews.json", "reference.json"):
                summary["files"][str(path.relative_to(folder))] = run.digest(path)
    return local.save(folder / "suite.json", summary)


def checked(folder, record):
    path = folder / "suite.json"
    run.require(run.digest(path) == record["suite"])
    data = run.read(path)
    run.require(data["commit"] == record["pin"] and data["receipt"] == record["receipt"])
    for name, digest in data["files"].items():
        run.require(run.digest(folder / name) == digest)
    required = {"lab", "lab_dialog", "technical", "pairs", "probes"}
    run.require(set(data["stages"]) in (required, required | {"outline"}))
    for name, files in (("probes", ("plan.json",)), ("outline", ("answers.json", "blind.json"))):
        stage = data["stages"].get(name)
        if stage and "error" not in stage and (name == "probes" or "variants" in stage):
            run.require(all(f"{stage['folder']}/{file}" in data["files"] for file in files))
    return data["stages"]


def probe_worklist(folder, stages):
    stage = stages["probes"]
    if "error" in stage:
        return [dict(action="investigate", stage="probes", error=stage["error"])]
    dest = folder / stage["folder"]
    plan = run.read(dest / "plan.json")
    tasks = []
    for key, state in sorted(stage["pending"].items(), key=lambda item: (item[1] != "fail", item[0])):
        case = plan["cases"][key]
        proof = plan["measurements"].get(key)
        if state == "fail":
            action = "investigate"
        elif case["source"] == "external":
            action = "manual" if case["method"] == "manual" else "external"
        elif proof and case["method"] == "hybrid":
            run.require(re.fullmatch(run.HEX, proof) and run.digest(dest / proof) == proof)
            action = "review"
        else:
            action = "measure"
        tasks.append(dict(id=key, action=action, evidence_ref=proof, method=case["method"]))
    return tasks


def outline_delta(before, after):
    different = [key for key in ("protocol", "models") if before[key] != after[key]]
    if different:
        return dict(status="not_comparable", reasons=different)
    return outline_changes(before, after)


def changes(previous, current):
    """Compare only recorded outcomes. Missing nodes are not passes."""

    def outcomes(record):
        folder = Path(record["run"]).parent
        stages = checked(folder, record)
        if any("error" in stage for stage in stages.values()):
            return None
        tests = run.read(folder / "technical/pytest.json")["tests"]
        states = {"technical/" + t["nodeid"]: t["outcome"] for t in tests}
        plan = run.read(folder / stages["probes"]["folder"] / "plan.json")
        states.update({"probes/" + key: stages["probes"]["pending"].get(key, "match") for key in plan["cases"]})
        return states, stages.get("outline")

    if "suite" not in previous:
        return None
    before, after = outcomes(previous), outcomes(current)
    if before is None or after is None:
        return None
    before, a = before
    after, b = after
    changes = {
        k: [before.get(k), after.get(k)] for k in sorted(before.keys() | after.keys()) if before.get(k) != after.get(k)
    }
    if a and b:
        changes.update({f"outline/{k}": v for k, v in outline_delta(a, b).items()})
    elif a or b:
        changes["outline"] = [bool(a), bool(b)]
    return changes


def status(stages):
    if any("error" in data for data in stages.values()):
        return 2
    return int(
        any(
            data.get("pending")
            or data.get("errors")
            or data.get("status") == "open"
            or any(n for key, n in data.get("counts", {}).items() if key not in ("passed", "match"))
            for data in stages.values()
        )
    )
