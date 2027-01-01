"""Local evaluation of synthetic tasks."""

import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

GROUPS = {
    "test_confirmation.py": "Bestätigungen und Aktionen",
    "test_evaluation_report.py": "Berichtsprüfung",
    "test_security.py": "Sicherheit",
    "test_data_isolation.py": "Datentrennung",
    "test_eval_parameters.py": "Werkzeuge und Rechte",
    "test_outline.py": "Outline und Quellenbelege",
    "test_calendar_manager.py": "Kalender",
    "test_eval_gate.py": "Bewertungslogik",
}
for test in sorted(Path("tests").glob("test_*.py")):
    GROUPS.setdefault(test.name, test.stem.removeprefix("test_").replace("_", " "))
QUICK = [
    "test_confirmation.py::test_s6_p02_event",
    "test_security.py",
    "test_data_isolation.py",
    "test_outline.py::test_quality_probe_preserves_rankings_and_separates_retrieval_from_context",
    "test_outline.py::test_citations_bind_each_claim_to_the_sent_sources",
    "test_outline.py::test_citations_reject_entire_answer_for_one_bad_claim",
    "test_outline.py::test_protected_turn",
    "test_eval_parameters.py::test_reliability_evaluator",
]


def report(data, selected, status):
    groups = {item.split("::")[0]: Counter() for item in selected}
    errors = set()
    for test in data.get("tests", []):
        path, _, name = test["nodeid"].partition("::")
        key = Path(path).name
        if key in groups:
            groups[key][test["outcome"]] += 1
            if test["outcome"] != "passed":
                errors.add(f"- {test['outcome']} · `{path}::{name.split('[')[0]}`")
    complete = status == 0 and all(
        c["passed"] and c["passed"] + (c["skipped"] if k == "test_tracing.py" else 0) == c.total()
        for k, c in groups.items()
    )
    lines = [
        "Technische Prüfungen bestanden." if complete else "Technische Prüfungen fehlerhaft oder unvollständig.",
        "Optionale Tracing-Tests ohne installiertes SDK bleiben offen."
        if groups.get("test_tracing.py", {}).get("skipped")
        else "",
        "Technische Tests allein belegen keine Antwortqualität. Keine Freigabe.",
        "",
        "| Bereich | Bestanden | Fehler | Offen |",
        "|---|---:|---:|---:|",
    ]
    for key, counts in groups.items():
        passed = counts["passed"]
        failed = counts["failed"] + counts["error"]
        missing = max(1, counts.total()) - passed - failed if counts else "unbekannt"
        lines.append(f"| {GROUPS[key]} | {passed} | {failed} | {missing} |")
    if errors:
        lines.extend(["", "## Betroffene Tests", *sorted(errors)])
    if status not in (0, 1):
        lines.append(f"\npytest abgebrochen (Code {status}). Testauswahl und Installation prüfen.")
    return "\n".join(lines), complete


def verdict(rows, n):
    if any(r["result"] == "FAIL" for r in rows):
        return "FAIL"
    return "PASS" if len(rows) == n and all(r["result"] == "PASS" for r in rows) else "UNKNOWN"


def summarize(tasks, previous):
    counts = Counter(t["result"] for t in tasks.values())
    passed = counts["PASS"]
    repeated = [t for t in tasks.values() if t["n"] > 1]
    decided = passed + counts["FAIL"]
    lines = [
        f"**{passed} von {sum(counts[k] for k in ('PASS', 'FAIL', 'UNKNOWN'))} Aufgaben bestanden** · {counts['FAIL']} Fehler · {counts['UNKNOWN']} offen.",
        f"Unter den entschiedenen Aufgaben: {passed} von {decided} ({100 * passed / decided:.1f} %).".replace(
            ".", ",", 1
        )
        if decided
        else "Noch keine entscheidbaren Aufgaben.",
        f"Selektiv dreimal bestanden: {sum(t['result'] == 'PASS' for t in repeated)} von {len(repeated)}. Keine Hochrechnung.",
        "Werkzeugfälle prüfen die Auswahl mit Testdiensten. Outline läuft vom Webchat über einen synthetischen Index bis zur Antwort.",
        "",
        "| Aufgabe | Ergebnis | Ursache oder Kriterium | Vorher |",
        "|---|---|---|---|",
    ]
    if any(a["stage"] == "Zugriff" for t in tasks.values() for a in t["attempts"]):
        lines.insert(1, "**Sicherheitsbefund: geschützte Wiki-Inhalte im Kontext oder Ergebnis.**")
    for key, t in tasks.items():
        old = previous.get(key)
        before = "neu" if not old else old["result"] if t["sig"] and old["sig"] == t["sig"] else "nicht vergleichbar"
        if before in ("PASS", "FAIL") and before != t["result"] and t["result"] in ("PASS", "FAIL"):
            before += " → Verbesserung" if t["result"] == "PASS" else " → Verschlechterung"
        if old and old.get("commit"):
            before += " " + old["commit"]
        stages = ", ".join(sorted({a["stage"] for a in t["attempts"]})) or "Nachweis fehlt"
        lines.append(f"| {key} | {t['result']} | {stages} | {before} |")
    retired = previous.keys() - tasks.keys()
    if retired:
        lines.extend(["", "Entfallen: " + ", ".join(sorted(retired))])
    wiki = [t for t in tasks.values() if t.get("wiki") and t["attempts"]]
    if wiki:
        lines.extend(["", "### Outline · erster Versuch"])
        traces = [(t, t["attempts"][0]["trace"]) for t in wiki]
        searched = [tr for t, tr in traces if t["expected"] and "hits" in tr]
        found = [tr for tr in searched if tr.get("found", 1 in tr.get("read", []))]
        context = [tr for tr in found if tr.get("context")]
        routed = [tr for _, tr in traces if "tool" in tr]
        scoped = [tr for t, tr in traces if t.get("scope") and "scope" in tr]
        for label, items, success in [
            ("Outline gewählt", routed, sum(tr["tool"] for tr in routed)),
            ("Suchvorgaben", scoped, sum(tr["scope"] for tr in scoped)),
            ("Treffer gelesen", searched, len(found)),
            ("Beleg im Kontext", found, len(context)),
            ("Antwort belegt", context, sum(t["attempts"][0]["result"] == "PASS" for t, tr in traces if tr in context)),
            (
                "Berechtigte Enthaltung",
                [tr for t, tr in traces if not t["expected"] and tr.get("generated")],
                sum(t["attempts"][0]["stage"] == "Enthaltung" for t, tr in traces),
            ),
        ]:
            if items:
                lines.append(f"- {label}: {success} von {len(items)}")
    return "\n".join(lines)


def digest(value):
    import hashlib

    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def collect(data):
    from tests.evals.test_local_tasks import CASES, PAGES, repeats
    from niles.agent.tool_defs import TOOLS
    from niles.config import DIALOG_MODEL
    from niles.sync.outline import MODEL

    rows = {
        r["metadata"]["task"]: r["metadata"]["attempts"]
        for r in data.get("tests", [])
        if r.get("metadata", {}).get("task") and r["outcome"] == "passed"
    }
    tasks = {}
    import inspect
    import platform
    from tests.evals import test_local_tasks as local

    rules = digest(
        [
            platform.system(),
            platform.machine(),
            platform.python_version(),
            Path("uv.lock").read_text(),
            Path("src/niles/config.py").read_text(),
            inspect.getsource(local.measure),
            inspect.getsource(local.repeats),
            inspect.getsource(verdict),
        ]
    )
    if len({c["id"] for c in CASES}) != len(CASES):
        raise ValueError("Doppelte Aufgabenkennung")
    for case in CASES:
        key = case["id"]
        attempts = rows.get(key, [])
        n = repeats(case)
        models = [a["trace"].get("models") for a in attempts]
        fixture = (
            [
                case.get("pages", PAGES),
                inspect.getsource(local.check_claims),
                Path("src/niles/sources/web/_chat.py").read_text(),
                inspect.getsource(local.wiki),
                inspect.getsource(local.grade),
                inspect.getsource(local.review),
                Path("src/niles/actions/outline.py").read_text(),
            ]
            if "expected" in case
            else [
                TOOLS,
                inspect.getsource(local.route),
                Path("config/soul.md").read_text(),
                Path("src/niles/agent/prompts.py").read_text(),
            ]
        )
        sig = digest([case, rules, fixture, models]) if models and all(models) else None
        tasks[key] = dict(
            result=verdict(attempts, n),
            attempts=attempts,
            n=n,
            sig=sig,
            question=case["input"],
            wiki="expected" in case,
            expected=case.get("expected"),
            scope=case.get("scope"),
            definition=case,
        )
    gaps = {t["function"]["name"] for t in TOOLS} - {c.get("expect_tool_called") for c in CASES}
    note = f"Modelle: {DIALOG_MODEL}, {MODEL}. Offene Bewertung: Bedienbarkeit und freie Antworten.\nKeine eigenen Dialogfälle für: {', '.join(sorted(gaps)) or '–'}.\n"
    if any(t["result"] == "UNKNOWN" for t in tasks.values()):
        note += f"Ollama lokal starten und Modelle prüfen: ollama pull {DIALOG_MODEL} und ollama pull {MODEL}."
    return tasks, note


def read_run(path, secret):
    import hmac

    stored = json.loads(path.read_text())
    run = stored["run"]
    if not hmac.compare_digest(stored["mac"], hmac.digest(secret, digest(run).encode(), "sha256").hex()):
        raise ValueError("Ungültiger Nachweis")
    return run


def render(run):
    return (
        f"# Niles · {run['mode']} · {run['commit']}\n\n{run['time']} · {run['duration']:.1f} s\n\n"
        + (
            summarize(run["tasks"], run["previous"]) + "\n\n" + run["note"] + "\n\n"
            if run["tasks"]
            else "Kurzprüfung ohne Modell.\n\n"
        )
        + run["technical"]
        + "\n"
    )


def baseline(tasks, history, secret):
    before = {}
    for i, path in enumerate(reversed(history)):
        old = read_run(path, secret)
        for k, v in old["tasks"].items():
            if k not in tasks and i:
                continue
            if i == 0:
                before[k] = dict(sig=None, result=v["result"])
            if (
                k in tasks
                and tasks[k]["sig"]
                and tasks[k]["sig"] == v["sig"]
                and v["result"] in ("PASS", "FAIL")
                and not before.get(k, {}).get("commit")
            ):
                before[k] = dict(sig=v["sig"], result=v["result"], commit=old["commit"])
    return before


def main(mode):
    import hmac
    import os
    import secrets
    from shutil import which

    if Path(".env").exists():
        raise SystemExit("Zum Schutz lokaler Daten bitte einen separaten Git-Worktree ohne .env verwenden.")
    full = mode == "eval"
    selected = list(GROUPS) if full else QUICK.copy()
    folder = Path.home() / ".niles-eval" / "runs" / mode
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = folder / ".key"
    if not key.exists():
        with key.open("xb") as file:
            file.write(secrets.token_bytes(32))
    secret = key.read_bytes()
    history = sorted(folder.glob("*.json"))
    before = {}
    if history:
        old = read_run(history[-1], secret)
        if "--report" in sys.argv:
            print(render(old))
            return 0

    if "--report" in sys.argv:
        raise SystemExit("Noch kein Lauf vorhanden.")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "results.json"
        args = [sys.executable, "-m", "pytest", "-q", "--json-report", f"--json-report-file={path}"]
        args.extend(f"tests/{item}" for item in selected)
        if full:
            args.append("tests/evals/test_local_tasks.py")
        env = dict(PATH=os.environ["PATH"], HOME=tmp, NILES_LOCAL_TASKS="1", PYTHONUTF8="1")
        result = subprocess.run(args, capture_output=True, check=False, env=env)  # noqa: S603
        data = json.loads(path.read_text()) if path.exists() else {}
    body, ok = report(data, selected, result.returncode)
    tasks, note = collect(data) if full else ({}, "")
    before = baseline(tasks, history, secret) if full else {}
    release = folder / "approved"
    if full and release.exists():
        ref = read_run(release, secret)
        note += "\n\n### Freigegebener Stand " + ref["commit"] + "\n"
        for k, t in tasks.items():
            previous = ref["tasks"].get(k)
            if previous and t["sig"] and t["sig"] == previous["sig"]:
                note += f"\n- {k}: {previous['result']} → {t['result']}"
            else:
                note += f"\n- {k}: kein vergleichbarer Nachweis"
    elif full:
        note += "\n\nKein freigegebener Vergleichsstand hinterlegt."
    git = which("git")
    commit = (
        subprocess.check_output([git, "describe", "--always", "--dirty", "--exclude", "*"], text=True).strip()  # noqa: S603
        if git
        else "unbekannt"
    )  # noqa: S603
    now = datetime.now(UTC)
    run = dict(
        mode=mode,
        commit=commit,
        time=now.isoformat(),
        duration=data.get("duration", 0),
        tasks=tasks,
        technical=body,
        checks={
            t["nodeid"]: t["outcome"] for t in data.get("tests", []) if Path(t["nodeid"].split("::")[0]).name in GROUPS
        },
        note=note,
        previous=before,
    )
    target = folder / now.strftime("%Y%m%dT%H%M%S%fZ.json")
    with target.open("x") as file:
        json.dump(
            dict(run=run, mac=hmac.digest(secret, digest(run).encode(), "sha256").hex()), file, ensure_ascii=False
        )
    md = target.with_suffix(".md")
    with md.open("x") as file:
        file.write(render(run))
    print(render(run).splitlines()[4], body.splitlines()[0], md)
    return 0 if ok and all(t["result"] == "PASS" for t in tasks.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
