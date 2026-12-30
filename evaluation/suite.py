"""Supplement the full receipt. Never promote lab or pytest results to manual judgments."""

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


def prompt_review(folder):
    path = folder / "reviews.json"
    reviews = run.read(path) if path.exists() else {}
    rows = run.read(folder / "answers.json")
    labels = {"correct", "irrelevant", "unsupported", "conflict", "partial", "abstention", "error"}
    run.require(
        isinstance(reviews, dict)
        and reviews.keys() <= {r[key] for r in rows for key in ("review_id", "raw_review_id") if key in r}
        and all(isinstance(v, str) and v in labels for v in reviews.values())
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
    return data["stages"]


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
        changes.update({f"outline/{k}": v for k, v in outline_changes(a, b).items()})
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
