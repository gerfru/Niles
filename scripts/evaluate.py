"""Local technical pilot. Persist only aggregates and test names, never pytest logs."""

import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

GROUPS = {
    "test_security.py": "Sicherheit",
    "test_data_isolation.py": "Datentrennung",
    "test_eval_parameters.py": "Werkzeuge und Rechte",
    "test_outline.py": "Outline und Quellenbelege",
    "test_calendar_manager.py": "Kalender",
    "test_eval_gate.py": "Bewertungslogik",
}
QUICK = [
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
    complete = status == 0 and all(c and c["passed"] == c.total() for c in groups.values())
    lines = [
        "Technische Prüfungen bestanden." if complete else "Technische Prüfungen fehlerhaft oder unvollständig.",
        "Antwortqualität und Zuverlässigkeit mit echtem Modell bleiben offen. Keine Freigabe.",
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


def main(mode):
    selected = QUICK if mode == "eval-quick" else list(GROUPS)
    folder = Path.home() / ".niles-eval" / "pilot" / mode
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "results.json"
        args = [sys.executable, "-m", "pytest", "-q", "--json-report", f"--json-report-file={path}"]
        result = subprocess.run(args + [f"tests/{item}" for item in selected], capture_output=True, check=False)  # noqa: S603
        data = json.loads(path.read_text()) if path.exists() else {}
    body, ok = report(data, selected, result.returncode)
    now = datetime.now(UTC)
    target = folder / now.strftime("%Y%m%dT%H%M%S%fZ.md")
    with target.open("x", encoding="utf-8") as file:
        file.write(
            f"# Niles · {mode} · technischer Pilot\n\n{now.isoformat()} · {data.get('duration', 0):.1f} s\n\n{body}\n"
        )
    print(body.splitlines()[0], target)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
