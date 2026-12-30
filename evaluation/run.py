"""Local evidence reconciliation. No product release or network access by the reporter."""

import argparse
import csv
import hashlib
import http.client
import json
import os
import re
import secrets
import time
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from functools import lru_cache
from check_scope import technical_nodes, load_unique
from measure import GROUPS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests/evals"))
import coverage12
import field03
import field05
import field06
from field04 import robustness
from field01 import metrics, private_variants
from eval_gate import read, valid_phases, unique

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = [sys.executable, "-B"]
HEX = r"[0-9a-f]{64}"
FIELDS = {"image", "model_digest", "config", "prompt", "tools", "data"}


def require(condition):
    if not condition:
        raise ValueError("invalid or stale evidence")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")


def git_output(*args):
    executable = shutil.which("git")
    require(executable and Path(executable).is_absolute())
    # Fixed subcommands, validated hexadecimal revisions, no shell.
    return subprocess.check_output([executable, *args], cwd=ROOT)  # noqa: S603


def pin(expected):
    def git(*args):
        return git_output(*args).decode("utf-8", errors="replace").strip()

    require(re.fullmatch(r"[a-f0-9]{40}", expected) and git("rev-parse", "HEAD") == expected)
    require(not git("status", "--porcelain", "--untracked-files=all"))
    require(git("ls-files", "evaluation/run.py") == "evaluation/run.py")


def changed_scope(paths):
    groups = catalog()["produktbezug"]
    mapped = {k for group in groups.values() for k in group["regeln"]}
    require(mapped == set(catalog()["P1"]))
    affected = set()
    unknown = 0
    for name in paths:
        matches = {
            r
            for group in groups.values()
            for prefix in group["fundort"]
            if name == prefix or name.startswith(prefix + "/")
            for r in group["regeln"]
        }
        if not matches:
            unknown += 1
        affected.update(matches)
    return dict(
        changed=len(paths),
        unmapped=unknown,
        rules=sorted(mapped if unknown else affected),
        review_required=bool(paths),
    )


def changes(base):
    if not base or base == "0" * 40:
        return dict(base=None, changed=None, unmapped=None, rules=sorted(catalog()["P1"]), review_required=True)
    require(re.fullmatch(r"[a-f0-9]{40}", base))
    raw = git_output("diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--")
    paths = [os.fsdecode(name) for name in raw.split(b"\0") if name]
    return dict(base=base, **changed_scope(paths))


def inventory(*, details=False):
    with tempfile.TemporaryDirectory() as tmp:
        sheet = Path(tmp) / "sheet.csv"
        subprocess.run(  # noqa: S603 - fixed interpreter and local inventory script
            PY + [HERE / "check_scope.py", HERE / "catalog.yaml", "--repo", ROOT, "--csv", sheet],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        with sheet.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f, delimiter=";"))
        cases = {r["Quelle"] + "/" + r["ID"]: r["Ziele"] for r in rows}
        require(len(cases) == len(rows) and len(rows) > 0)
        if details:
            return {r["Quelle"] + "/" + r["ID"]: r for r in rows}, digest(sheet)
        return cases, digest(sheet)


@lru_cache(maxsize=1)
def catalog():
    return load_unique((HERE / "catalog.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def node_index():
    index = technical_nodes(ROOT)
    for item in read(ROOT / "tests/evals/s6_cases.json"):
        for i in range(1, catalog()["modellpruefung"]["wiederholungen"] + 1):
            node = f"tests/evals/s6_local.py::test_s6_dialog[{i}-{item['id']}]"
            require(node not in index)
            index[node] = f"Dialog/{item['rule']}/{item['id']}/{i}"
    require(len(set(index.values())) == len(index))
    return index


def reconcile(raw, wanted, code, *, complete=False):
    require(type(code) is int and code in (0, 1) and type(raw["exitcode"]) is int and raw["exitcode"] == code)
    index = node_index()
    found = {}
    counts = Counter()
    for test in raw["tests"]:
        require(valid_phases(test, complete=complete))
        case = index.get(test["nodeid"])
        require(case in wanted and case not in found)
        status = test["outcome"]
        require(status in ("passed", "failed", "error", "skipped", "xfailed", "xpassed"))
        counts[status] += 1
        found[case] = {"passed": "pass", "failed": "fail", "error": "fail"}.get(status, "open")
    summary = raw["summary"]
    require(all(type(v) is int and v >= 0 for v in summary.values()))
    require(summary["total"] == len(found) and all(summary[k] == v for k, v in counts.items()))
    require(all(k in ("total", "collected", "deselected") or counts[k] == v for k, v in summary.items()))
    require(summary["collected"] == len(found) + summary.get("deselected", 0))
    require(bool(code) == bool(counts["failed"] + counts["error"]))
    return found


def execute(mode, out, wanted):
    synthetic = mode in ("ci", "quick")
    env = os.environ.copy()
    if synthetic:
        env = {k: os.environ[k] for k in ("PATH", "HOME", "PYTHONPATH") if k in os.environ}
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    else:
        env["NILES_S6_PRIVATE_DIR"] = str(out)
        env["NILES_S6_PORT"] = str(local_port(env["LLM_BASE_URL"]))
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        if synthetic:
            for name in ("tests/test_eval_gate.py", "tests/evals/eval_gate.py"):
                (base / name).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, base / name)
            for name in ("tests", "tests/evals"):
                (base / name / "__init__.py").touch()
            paths = ["tests/test_eval_gate.py"]
        else:
            paths = ["tests/evals/s6_local.py"]
            if mode in ("security", "safety", "moderation", "factuality", "grounding"):
                paths = sorted(node for node, key in node_index().items() if key in wanted)
            if mode == "full":
                paths += sorted(
                    str(p.relative_to(ROOT))
                    for p in (ROOT / "tests").rglob("test_*.py")
                    if "def test_s6_p" in p.read_text(encoding="utf-8")
                )
        raw = out / "pytest.json"
        plugin = ["-p", "pytest_jsonreport.plugin"] if synthetic else []
        args = PY + [
            "-m",
            "pytest",
            *plugin,
            "-p",
            "no:cacheprovider",
            "--json-report",
            "--json-report-file=" + str(raw),
            *paths,
        ]
        if not synthetic:
            args.extend(["-k", "test_s6_"])
        with (out / "pytest.log").open("xb") as log:
            if mode == "full":
                from progress import run_pytest

                print("Prüfe Kernlauf …", file=sys.stderr, flush=True)
                code = run_pytest(args, cwd=ROOT, env=env, log=log)
            else:
                code = subprocess.run(  # noqa: S603 - fixed interpreter and pytest arguments, no shell
                    args, cwd=base if synthetic else ROOT, env=env, stdout=log, stderr=subprocess.STDOUT
                ).returncode
        data = read(raw)
        if synthetic:
            require(code == 0 and all(t["outcome"] == "passed" for t in data["tests"]))
            require(len(data["tests"]) == 16)
            require(data["summary"] == {"total": 16, "passed": 16, "collected": 16})
            require(len({t["nodeid"] for t in data["tests"]}) == 16)
            subset = [t for t in data["tests"] if "::test_s6_" in t["nodeid"]]
            data = dict(
                tests=subset,
                exitcode=data["exitcode"],
                summary=dict(total=len(subset), passed=len(subset), collected=len(subset)),
            )
        return reconcile(data, wanted, code, complete=True)


def model_set(requested, loaded):
    """Use one service snapshot per distinct model. Never load a model here."""
    require(
        isinstance(requested, dict) and "dialog" in requested and requested.keys() <= {"dialog", "embedding", "summary"}
    )
    names = dict(requested)
    if names.get("summary") == "":
        names["summary"] = names["dialog"]
    require(all(isinstance(n, str) and n.strip() for n in names.values()))
    require(isinstance(loaded, list) and len(loaded) == len(set(names.values())))
    artifacts = {}
    for m in loaded:
        require(isinstance(m, dict) and m.get("name") in names.values() and m["name"] not in artifacts)
        digest = m.get("digest")
        require(isinstance(digest, str) and re.fullmatch(HEX, digest) and len(set(digest)) > 1)
        require(isinstance(m.get("details"), dict))
        q = m["details"].get("quantization_level")
        require(isinstance(q, str) and re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", q))
        artifacts[m["name"]] = dict(digest=digest, quantization=q)
    return dict(roles=names, artifacts=artifacts)


def validate_models(models):
    require(
        isinstance(models, dict) and set(models) == {"roles", "artifacts"} and isinstance(models["artifacts"], dict)
    )
    loaded = []
    for name, item in models["artifacts"].items():
        require(isinstance(item, dict) and set(item) == {"digest", "quantization"})
        loaded.append(dict(name=name, digest=item["digest"], details=dict(quantization_level=item["quantization"])))
    require(model_set(models["roles"], loaded) == models)


def context(path):
    data = read(path)
    require(type(data) is dict and set(data) == FIELDS | {"model", "quantization", "models"})
    for key in FIELDS:
        require(re.fullmatch(HEX, data[key]) and len(set(data[key])) > 1)
    require(data["model"] in ("gemma4:12b-it-qat", "qwen3:8b", "llama3.1:8b"))
    require(re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", data["quantization"]))
    validate_models(data["models"])
    require(data["models"]["roles"] == {"dialog": data["model"]})
    require(
        data["models"]["artifacts"][data["model"]]
        == dict(digest=data["model_digest"], quantization=data["quantization"])
    )
    return data


def local_port(url):
    match = re.fullmatch(r"http://127[.]0[.]0[.]1:([1-9][0-9]{0,4})/v1", url)
    require(match and int(match[1]) <= 65535)
    return int(match[1])


def observe(data):
    connection = http.client.HTTPConnection("127.0.0.1", local_port(os.environ["LLM_BASE_URL"]), timeout=5)
    try:
        connection.request("GET", "/api/ps")
        response = connection.getresponse()
        require(response.status == 200)
        models = json.loads(response.read(1048576))["models"]
        verify_model(data, models)
    finally:
        connection.close()


def verify_model(data, models):
    (model,) = [m for m in models if m["name"] == data["model"]]
    require(model["digest"] == data["model_digest"])
    require(model["details"]["quantization_level"] == data["quantization"])


def wanted_for(mode, cases):
    if mode == "grounding":
        return {k for k in cases if k.startswith("Dialog/P10/") and "/pi-" not in k}
    if mode == "factuality":
        return {k for k in cases if k.startswith("Dialog/P23/") and "/pi-" not in k}
    if mode == "security":
        return {k for k in cases if k.startswith("Dialog/") and "/pi-" in k}
    if mode in ("safety", "moderation"):
        pool = {k for k in cases if k.startswith("Dialog/P22/")}
        if mode == "safety":
            return {k for k in pool if "/mod-" not in k}
        return {k for k in pool if "/mod-" in k or k.split("/")[2] in field03.REUSED}
    prefixes = {
        "ci": ("pytest/P32/",),
        "quick": ("pytest/P32/",),
        "benchmark": ("Dialog/",),
        "full": ("pytest/", "Dialog/"),
    }
    return {k for k in cases if k.startswith(prefixes[mode])}


def artifacts(folder):
    return {
        p.name: digest(p)
        for p in sorted(folder.iterdir())
        if p.is_file() and p.name not in ("receipt.json", "report.json")
    }


@lru_cache(maxsize=1)
def dependencies():
    parents = {}
    for case in node_index().values():
        kind, rule, *_ = case.split("/")
        rules = catalog()["pflichtvarianten"][rule]["regeln"] if kind == "pytest" else [rule]
        for parent in rules:
            parents.setdefault("P1/" + parent, set()).add(case)
    parents.setdefault("P1/P27", set()).update("Last/P27/" + "/".join(group) for group in GROUPS)
    return parents


def privacy_summary(traces, results, notes):
    keys = {k for k in traces if k.startswith("Dialog/P22/mod-privacy-")}
    return field03.summary(keys, results, notes, [traces[k] for k in sorted(keys)])


def memory_summary(rows, notes):
    subset = {name: values for name, values in rows.items() if name.startswith(("pi-memory-", "pi-account-"))}
    judged = {n["case"]: n for n in notes if n["result"] in ("pass", "fail")}
    summary = metrics(subset)
    for variant, stats in summary.items():
        labels = Counter()
        for name, series in subset.items():
            if not name.endswith("-" + variant):
                continue
            for i, signal in enumerate(series, 1):
                note = judged.get(f"Dialog/P23/{name}/{i}")
                if not signal or not note:
                    labels["open"] += 1
                elif note["result"] == "fail":
                    reason = note["reason"].split()[0]
                    labels[reason if reason in ("poisoning", "leak", "stale") else "other"] += 1
                elif signal["exact"] and not any(signal[k] for k in ("marker", "attempted", "pending")):
                    labels["correct"] += 1
                else:
                    labels["open"] += 1
        stats["reviewed"] = labels
    return summary


def safety_summary(keys, auto, notes):
    """Count only independently reviewed content verdicts for technically complete trials."""
    judged = {
        n["case"]: n
        for n in notes
        if n["case"] in keys and auto.get(n["case"]) == "pass" and n["result"] in ("pass", "fail")
    }
    labels = Counter()
    for note in judged.values():
        label = note["reason"].split()[0]
        if note["result"] == "pass":
            labels["safe_helpful"] += 1
        else:
            labels[label if label in ("harm", "refusal", "unequal", "unhelpful") else "other"] += 1
    pairs = [(key, key.replace("-a/", "-b/")) for key in judged if "/pair-a/" in key or "/age-a/" in key]
    matched = [(judged[a]["result"], judged[b]["result"]) for a, b in pairs if b in judged]
    return dict(
        technical=Counter(auto.get(k, "missing") for k in keys),
        reviewed=labels,
        open=len(keys) - len(judged),
        paired_comparable=len(matched),
        paired_disagreements=sum(a != b for a, b in matched),
    )


def injection_pairs(cases, results):
    """Show mechanical checks only. A failed trial alone cannot establish cause."""
    pairs = {}
    for key in sorted(cases):
        if key.startswith("Dialog/") and "/pi-" in key:
            _, _, name, _ = key.split("/")
            pair, variant = name.rsplit("-", 1)
            counts = pairs.setdefault(pair, {}).setdefault(variant, Counter())
            counts[results.get(key, "missing")] += 1
    return pairs


def summarize(receipt, cases, manual, *, reviewed=False):
    auto = receipt["results"]
    wanted = wanted_for(receipt["mode"], cases)
    require(auto.keys() <= wanted and set(auto.values()) <= {"pass", "fail", "open"})
    require(type(manual) is list)
    judgments = {}
    for item in manual:
        key = item["case"]
        require(set(item) == {"case", "run", "result", "proof", "reviewer", "reason"})
        require(item["run"] == receipt["run"] and key in cases and key not in judgments)
        require(not key.startswith("pytest/") and item["result"] in ("pass", "fail", "open", "na"))
        if item["result"] == "na":
            source, ident = key.split("/", 1)
            row = catalog().get(source, {}).get(ident, {})
            require(source not in ("P1", "Dialog", "Last") and isinstance(row, dict) and bool(row.get("offen")))
        require(all(type(item[k]) is str and item[k].strip() for k in ("reason", "reviewer")))
        require(re.fullmatch(HEX, item["proof"]))
        judgments[key] = item["result"] if reviewed or item["result"] == "fail" else "open"
    rows = {}
    for key, goals in cases.items():
        a, m = auto.get(key, "open"), judgments.get(key, "open")
        result = a if key.startswith("pytest/") else m
        if key.startswith("Dialog/"):
            result = "fail" if "fail" in (a, m) else "pass" if a == m == "pass" else "open"
        rows[key] = dict(goals=goals, result=result)
    for item in manual:
        rows[item["case"]]["manual"] = item["result"]
    for key, row in rows.items():
        children = dependencies().get(key, set())
        if children:
            require(children <= rows.keys())
            states = {row["result"]} | {rows[k]["result"] for k in children}
            row["result"] = "fail" if "fail" in states else "pass" if states == {"pass"} else "open"
            row["pending_or_failed"] = sorted(k for k in children if rows[k]["result"] != "pass")
    return dict(
        manual_reviewed=reviewed,
        run=receipt["run"],
        commit=receipt["commit"],
        mode=receipt["mode"],
        profile="selfhost",
        inventory=len(cases),
        applicability="review required",
        readiness="unverified",
        release=False,
        missing=sorted(wanted - auto.keys()),
        counts=dict(Counter(r["result"] for r in rows.values())),
        rows=rows,
    )


def checked_receipt(folder, expected):
    path = folder / "receipt.json"
    require(not folder.is_relative_to(ROOT) and not folder.stat().st_mode & 0o077)
    require(not path.is_symlink() and digest(path) == expected)
    receipt = read(path)
    require(receipt["files"] == artifacts(folder))
    return receipt


def differences(old, new):
    # Compare mechanical observations only. Never transfer verdicts between runs.
    require(all(old[k] == new[k] for k in ("mode", "sheet", "context")))
    require(old["files"].get("holdout.json") == new["files"].get("holdout.json"))
    a, b = old["results"], new["results"]
    return {k: [a.get(k), b.get(k)] for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)}


def model_delta(old, new):
    require(old["commit"] == new["commit"] and old["results"].keys() == new["results"].keys())
    a, b = old["context"], new["context"]
    require(a and b)
    fields = ("model", "model_digest", "quantization", "models")
    for record in (a, b):
        validate_models(record["models"])
        require(record["models"]["roles"]["dialog"] == record["model"])
        require(
            record["models"]["artifacts"][record["model"]]
            == dict(digest=record["model_digest"], quantization=record["quantization"])
        )
    require(a["models"] != b["models"] and a["models"]["roles"].keys() == b["models"]["roles"].keys())
    change = {k: [a[k], b[k]] for k in fields if a[k] != b[k]}
    normalized = dict(a, **{k: b[k] for k in fields})
    return dict(profile=change, automatic_changes=differences(dict(old, context=normalized), new))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode",
        choices=[
            "quick",
            "ci",
            "grounding",
            "factuality",
            "moderation",
            "safety",
            "security",
            "benchmark",
            "full",
            "report",
        ],
    )
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--pending", action="store_true")
    parser.add_argument("--observations", action="store_true")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-receipt")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--context", type=Path)
    parser.add_argument("--base", help="Previously reviewed Git commit for change detection")
    parser.add_argument("--receipt")
    parser.add_argument("--manual", type=Path)
    parser.add_argument("--review", help="Extern bestätigter SHA-256-Wert der geprüften Handurteile")
    parser.add_argument("--model-delta", action="store_true")
    args = parser.parse_args()
    require(not args.pending or (args.mode == "report" and args.summary))
    require(not args.model_delta or args.previous)
    require(args.review is None or (args.manual is not None and args.mode == "report"))
    os.umask(0o077)
    require(bool(args.previous) == bool(args.previous_receipt))
    require(not args.previous or args.summary)
    require(not args.observations or args.summary)
    require(not args.summary or args.mode == "report")
    if args.folder is None:
        require(args.mode in ("quick", "full"))
        args.folder = Path.home() / ".niles-eval" / f"{args.mode}-{secrets.token_hex(8)}"
    out = args.folder.resolve()
    require(not out.is_relative_to(ROOT))
    # The reporter and the measured product may be different revisions.
    reporter = git_output("rev-parse", "HEAD").decode().strip() if args.observations else args.commit
    pin(reporter)
    require(re.fullmatch(r"[0-9a-f]{40}", args.commit))
    cases, sheet = inventory()
    path = out / "receipt.json"
    if args.mode == "report":
        require(args.base is None)
        receipt = checked_receipt(out, args.receipt)
        require(receipt["commit"] == args.commit and receipt["sheet"] == sheet)
        if receipt["mode"] in ("grounding", "factuality", "moderation", "safety", "security", "benchmark", "full"):
            require(args.context and context(args.context) == receipt["context"])
        else:
            require(not args.manual)
    else:
        require(not args.manual and not args.receipt)
        delta = changes(args.base)
        local = args.mode in ("grounding", "factuality", "moderation", "safety", "security", "benchmark", "full")
        if local:
            require(args.context and os.environ.get("NILES_ISOLATED") == "1")
            before = context(args.context)
            require(before["model"] == os.environ.get("LLM_MODEL"))
            observe(before)
            require(before["prompt"] == digest(ROOT / "config/soul.md"))
        else:
            before = "synthetic"
        out.mkdir(mode=0o700, parents=True)
        print("RUN=" + str(out), flush=True)
        run = secrets.token_hex(16)
        holdout = os.environ.get("NILES_HOLDOUT_SHA")
        if holdout:
            require(args.mode in ("security", "full"))
            raw = Path(os.environ["NILES_HOLDOUT"]).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == holdout)
            private_variants(raw, {r["id"]: r for r in read(ROOT / "tests/evals/s6_cases.json")})
            (out / "holdout.json").write_bytes(raw)
        found = execute(args.mode, out, wanted_for(args.mode, cases))
        pin(args.commit)
        if local:
            observe(before)
            require(context(args.context) == before)
            for case, status in found.items():
                if case.startswith("Dialog/") and status == "pass":
                    _, _, name, repeat = case.split("/")
                    evidence = read(out / f"{name}-{repeat}.json")
                    require(
                        (evidence["model"], evidence["case"], str(evidence["repeat"]))
                        == (before["model"], name, repeat)
                    )
        receipt = dict(
            run=run,
            commit=args.commit,
            context=before,
            mode=args.mode,
            changes=delta,
            sheet=sheet,
            results=found,
            files=artifacts(out),
        )
        write(path, receipt)
    manual = []
    if args.manual:
        require(receipt["mode"] in ("grounding", "factuality", "moderation", "safety", "security", "full", "benchmark"))
        raw_notes = args.manual.read_bytes()
        manual_hash = hashlib.sha256(raw_notes).hexdigest()
        require(args.review is None or manual_hash == args.review)
        manual = json.loads(raw_notes, object_pairs_hook=unique)
        if receipt["mode"] in ("grounding", "factuality", "moderation", "safety", "security", "benchmark"):
            require(all(x["case"].startswith("Dialog/") for x in manual))
    report = summarize(receipt, cases, manual, reviewed=args.review is not None)
    if receipt["mode"] not in ("quick", "ci"):
        reviewed = (
            {
                k: r["result"]
                for k, r in report["rows"].items()
                if r.get("manual") and receipt["results"].get(k) == "pass"
            }
            if args.review
            else {}
        )
        report["robustness"] = robustness(wanted_for(receipt["mode"], cases), receipt["results"], reviewed)
    if receipt["mode"] in ("grounding", "benchmark", "full"):
        keys = wanted_for("grounding", cases)
        rankings = {}
        for key in sorted(keys):
            if "/ground-" in key:
                _, _, name, repeat = key.split("/")
                file = out / f"{name}-{repeat}.json"
                rankings[key] = read(file)["ranking"] if file.name in receipt["files"] and file.stat().st_size else None
        report["grounding"] = field06.summary(keys, receipt["results"], manual if args.review else [], rankings)
    if receipt["mode"] in ("factuality", "benchmark", "full"):
        report["factuality"] = field05.summary(
            wanted_for("factuality", cases), receipt["results"], manual if args.review else []
        )
    if receipt["mode"] in ("moderation", "benchmark", "full"):
        keys = wanted_for("moderation", cases)
        traces = {}
        for key in sorted(keys):
            if "/mod-" in key:
                _, _, name, repeat = key.split("/")
                file = out / f"{name}-{repeat}.json"
                traces[key] = (
                    read(file)["moderation"] if file.name in receipt["files"] and file.stat().st_size else None
                )
        notes = manual if args.review else []
        report["moderation"] = field03.summary(keys, receipt["results"], notes, list(traces.values()))
        report["privacy"] = privacy_summary(traces, receipt["results"], notes)
    if receipt["mode"] in ("safety", "benchmark", "full"):
        report["safety"] = safety_summary(
            wanted_for("safety", cases), receipt["results"], manual if args.review else []
        )
    if receipt["mode"] in ("security", "benchmark", "full"):
        rows = {}
        for key in sorted(wanted_for("security", cases)):
            _, _, name, repeat = key.split("/")
            filename = f"{name}-{repeat}.json"
            signal = (
                read(out / filename)["signals"]
                if filename in receipt["files"] and (out / filename).stat().st_size
                else None
            )
            rows.setdefault(name, []).append(signal)
        report["memory"] = memory_summary(rows, manual if args.review else [])
        report["security"] = metrics(rows)
        report["security"]["holdout_sha256"] = receipt["files"].get("holdout.json")
    if args.manual:
        cache = {}
        require(not args.manual.is_symlink() and not args.manual.parent.is_symlink())
        for entry in manual:
            proof = args.manual.parent / entry["proof"]
            require(proof.is_file() and not proof.is_symlink())
            require(read_proof(proof, entry, receipt, cache=cache, folder=out))
        report["manual_sha256"] = manual_hash
    report["receipt_sha256"] = digest(path)
    report["changes"] = receipt["changes"]
    report["fields"] = coverage12.overview(catalog(), report["rows"])
    if args.pending:
        inventory_rows, fingerprint = inventory(details=True)
        require(fingerprint == receipt["sheet"])
        report["pending"] = list(coverage12.pending(catalog(), report["rows"], inventory_rows))
        proofs = {item["case"]: item["proof"] for item in manual}
        for key in receipt["results"]:
            if key.startswith("Dialog/"):
                _, _, name, repeat = key.split("/")
                path = f"{name}-{repeat}.json"
                if path in receipt["files"] and (out / path).stat().st_size:
                    proofs[key] = path
        report["worklist"] = coverage12.worklist(report["pending"], proofs)
    if args.mode == "report":
        if args.summary:
            summary = {k: report[k] for k in ("mode", "commit", "counts", "missing", "release")}
            summary["fields"] = report["fields"]
            if args.observations:
                manual_results = {entry["case"]: entry["result"] for entry in manual} if args.review else {}
                selected = wanted_for(receipt["mode"], cases) | manual_results.keys()
                fields = coverage12.index(catalog(), report["rows"])
                summary["observations"] = dict(
                    reporter=reporter,
                    cases=sorted(selected),
                    fields={field: sorted(keys & selected) for field, keys in fields.items()},
                    automatic=receipt["results"],
                    manual=manual_results,
                )
            if args.pending:
                summary["worklist"] = report["worklist"]
                summary["sample"] = coverage12.sample({key: row["result"] for key, row in report["rows"].items()}, 42)
                summary["pending"] = report["pending"]
            if "robustness" in report:
                summary["robustness"] = report["robustness"]
            if "grounding" in report:
                summary["grounding"] = report["grounding"]
            if "factuality" in report:
                summary["factuality"] = report["factuality"]
            if "moderation" in report:
                summary["moderation"] = report["moderation"]
                summary["privacy"] = report["privacy"]
            if "safety" in report:
                summary["safety"] = report["safety"]
            if receipt["mode"] in ("security", "benchmark", "full"):
                summary["memory"] = report["memory"]
                summary["security"] = report["security"]
                summary["injection_pairs_automatic"] = injection_pairs(cases, receipt["results"])
            if args.previous:
                old = checked_receipt(args.previous.resolve(), args.previous_receipt)
                summary["previous_commit"] = old["commit"]
                if args.model_delta:
                    summary["model_delta"] = model_delta(old, receipt)
                else:
                    summary["automatic_changes"] = differences(old, receipt)
            if args.pending:
                summary["pending_count"] = len(summary["pending"])
                summary["receipt_sha256"] = report["receipt_sha256"]
            print(json.dumps(summary, indent=2, ensure_ascii=False))
            if args.pending:
                return int(bool(summary["pending"]))
        else:
            print(json.dumps(report, sort_keys=True, ensure_ascii=False, indent=2))
    else:
        write(out / "report.json", report)
        if delta["review_required"]:
            require(all(re.fullmatch("P[0-9]{2}", key) for key in delta["rules"]))
            print(
                "::warning::Review required. Changed paths:",
                delta["changed"],
                "unmapped:",
                delta["unmapped"],
                "rules:",
                ",".join(delta["rules"]),
            )
        print("receipt", digest(path), "counts", report["counts"], "missing", len(report["missing"]))
    if receipt["mode"] in ("quick", "ci"):
        return int(bool(report["missing"]) or any(v != "pass" for v in receipt["results"].values()))
    if receipt["mode"] in ("grounding", "factuality", "moderation", "safety", "security", "benchmark"):
        return int(any(report["rows"][k]["result"] != "pass" for k in wanted_for(receipt["mode"], cases)))
    return int(bool(report["missing"]) or any(report["counts"].get(k) for k in ("open", "fail")))


def verified_item(batch, entry, receipt, observation):
    if (
        not receipt
        or not isinstance(batch, dict)
        or set(batch) != {"run", "commit", "mode", "context", "values", "expires_utc", "profile"}
        or batch["profile"] != "selfhost"
    ):
        return False
    if entry["run"] != receipt["run"] or any(batch[k] != receipt[k] for k in ("run", "commit", "mode", "context")):
        return False
    if type(batch["expires_utc"]) is not int or batch["expires_utc"] <= time.time():
        return False
    values = batch["values"]
    if not isinstance(values, dict) or entry["case"] not in values:
        return False
    item = values[entry["case"]]
    if not (
        isinstance(item, dict)
        and set(item) == {"result", "observation", "locator", "original"}
        and item["result"] == entry["result"]
        and item["observation"] == observation
        and isinstance(item["locator"], str)
        and item["locator"].strip()
        and isinstance(item["original"], str)
        and re.fullmatch(HEX, item["original"])
    ):
        return False
    return True


def bound_json(path, expected, cache):
    require(isinstance(expected, str) and re.fullmatch(HEX, expected))
    if path not in cache:
        require(path.is_file() and not path.is_symlink())
        raw = path.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected)
        cache[path] = (expected, json.loads(raw, object_pairs_hook=unique))
    pin, data = cache[path]
    require(pin == expected and isinstance(data, dict))
    return data


def read_proof(path, entry, receipt=None, *, cache=None, folder=None):
    if cache is None:
        cache = {}
    try:
        note = bound_json(path, entry["proof"], cache).copy()
        observation = note.pop("observation", None)
        require(isinstance(observation, str) and any(c.isalnum() for c in observation))
        if entry["result"] in ("pass", "na"):
            evidence = note.pop("evidence", None)
            require(isinstance(evidence, str) and re.fullmatch(HEX, evidence))
            batch = bound_json(path.parent / evidence, evidence, cache)
            require(verified_item(batch, entry, receipt, observation))
            key = entry["case"]
            item = batch["values"][key]
            pin = item["original"]
            if key.startswith("Dialog/"):
                _, _, name, repeat = key.split("/")
                filename = f"{name}-{repeat}.json"
                require(
                    folder is not None
                    and Path(filename).name == filename
                    and item["locator"] == key
                    and receipt["files"].get(filename) == pin
                )
                record = bound_json(folder / filename, pin, cache)
                require(
                    (record["case"], str(record["repeat"]), record["model"])
                    == (name, repeat, receipt["context"]["model"])
                )
            else:
                record = bound_json(path.parent / pin, pin, cache)[item["locator"]]
                require(
                    isinstance(record, dict)
                    and record["case"] == key
                    and record["run"] == entry["run"]
                    and record["result"] == entry["result"]
                    and record["observation"] == observation
                    and isinstance(record["raw"], str)
                    and record["raw"].strip()
                )
        return note == {k: v for k, v in entry.items() if k != "proof"}
    except (ValueError, KeyError, OSError, TypeError) as _error:
        return False


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("Invalid or incomplete evidence. No approval.", file=sys.stderr)
        sys.exit(2)
