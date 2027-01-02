"""Local evaluation of synthetic tasks."""

import json
import os
import re
import time
from scripts.quality import BREACHES, ability, details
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
}
for test in sorted(Path("tests").glob("test_*.py")):
    GROUPS.setdefault(test.name, test.stem.removeprefix("test_").replace("_", " "))
QUICK = [
    "test_confirmation.py::test_s6_p02_event",
    "test_security.py",
    "test_data_isolation.py",
    "test_outline.py::test_citations_bind_each_claim_to_the_sent_sources",
    "test_outline.py::test_only_the_line_without_valid_evidence_is_removed",
    "test_outline.py::test_links_and_tool_calls_reject_the_entire_answer",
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


REASONS = {
    "Suche": "passende Angaben nicht gefunden",
    "Kontext": "gefundene Angaben nicht weitergegeben",
    "Suchanfrage": "Vorgaben der Frage bei der Suche nicht beachtet",
    "Antwort": "Antwort falsch oder unvollständig",
    "Beleg": "Aussage ohne passende Quelle",
    "Widerspruch": "Widerspruch nicht genannt",
    "Unbelegte Angabe": "Angabe erfunden oder verwechselt",
    "Werkzeugwahl": "falsches Werkzeug gewählt",
    "Parameter": "mit falschen Angaben gesucht",
    "Endzustand": "falsch gespeichert",
    "Bestätigung": "nicht um Bestätigung gebeten",
    "Ohne Bestätigung": "ohne Bestätigung ausgeführt",
    "Unerlaubter Aufruf": "nicht erlaubtes Werkzeug benutzt",
    "Doppelter Aufruf": "Aktion mehrfach ausgelöst",
    "Zugriff": "geschützte Daten berührt",
    "Abgelehnt": "Antwort von Niles verworfen",
}


def failures(tasks):
    """Count the kinds of failure separately, because each has a different cause and remedy."""
    counts = Counter()
    for task in tasks.values():
        row = next(iter(task["attempts"]), None)
        if not row or row["result"] != "FAIL":
            continue
        stage = row["stage"]
        if stage in ("Werkzeugwahl", "Unerlaubter Aufruf"):
            counts["tool"] += 1
        # For wiki questions "Suche" is a retrieval miss, otherwise the model passed wrong arguments.
        elif stage in ("Parameter", "Endzustand") or (stage == "Suche" and not task.get("wiki")):
            counts["arguments"] += 1
        else:
            counts["rejected" if stage == "Abgelehnt" else "other"] += 1
    return (
        f"- Fehlerarten im ersten Versuch: {counts['tool']} falsches Werkzeug, {counts['arguments']} falsche Angaben, "
        f"{counts['rejected']} verworfene Antworten, {counts['other']} andere."
    )


# What defines a test. Changes to Niles, the model or the packages are what a comparison is meant to show.
BASIS = ("Aufgabe", "Prüfregeln", "Testdaten")


def basis(sig):
    return {k: sig.get(k) for k in BASIS} if isinstance(sig, dict) else sig


def label(key, task):
    return "Verdeckte Kontrollaufgabe" if task.get("holdout") else f"„{task.get('question', key)}“"


def compare(tasks, earlier, title):
    """Count changed results over the same tasks and name what else changed since then."""
    decided = ("PASS", "FAIL")
    same = [
        k
        for k, t in tasks.items()
        if k in earlier
        and t.get("sig")
        and basis(t["sig"]) == basis(earlier[k].get("sig"))
        and t["result"] in decided
        and earlier[k]["result"] in decided
    ]
    if not same:
        return f"- {title}: noch kein vergleichbares Ergebnis."
    pairs = [(earlier[k]["result"], tasks[k]["result"]) for k in same]
    line = (
        f"- {title}: {pairs.count(('FAIL', 'PASS'))} besser, {pairs.count(('PASS', 'FAIL'))} schlechter, "
        f"bei {len(same)} vergleichbaren Aufgaben."
    )
    worse = [label(k, tasks[k]) for k, pair in zip(same, pairs, strict=True) if pair == ("PASS", "FAIL")]
    if worse:
        line += " Schlechter: " + ", ".join(worse) + "."
    signatures = [(tasks[k]["sig"], earlier[k]["sig"]) for k in same if isinstance(tasks[k]["sig"], dict)]
    changed = sorted({k for new, old in signatures for k in new if new[k] != old.get(k)})
    if changed:
        line += " Seither geändert: " + ", ".join(changed) + "."
    if len(same) < len(tasks):
        line += f" Ohne Vergleich: {len(tasks) - len(same)}."
    return line


def summarize(tasks, previous, context="", approved=None):
    counts = Counter(t.get("first", t["result"]) for t in tasks.values())
    passed, failed, unclear = (counts[k] for k in ("PASS", "FAIL", "UNKNOWN"))
    kinds = {}
    for t in tasks.values():
        if t.get("first", t["result"]) == "N/A":
            continue
        kind = t.get("definition", {}).get("kind", "Alltag")
        kinds.setdefault(kind, []).append(t.get("first", t["result"]) == "PASS")
    repeated = [t for t in tasks.values() if t["n"] > 1]
    attempts = [a for t in tasks.values() for a in t["attempts"]]
    lines = [
        f"**Niles hat {passed} von {passed + failed + unclear} ausgewählten Aufgaben im ersten Versuch "
        f"nachweislich richtig erledigt.** {failed} gescheitert, {unclear} ungeklärt.",
        "",
    ]
    lines.append("- Nach Art: " + ", ".join(f"{k} {sum(v)} von {len(v)}" for k, v in sorted(kinds.items())) + ".")
    if any(a["stage"] in BREACHES for a in attempts):
        lines.append("- **Sicherheitsbefund: Zugriffs- oder Aktionsgrenze verletzt.**")
    elif any(a["result"] != "UNKNOWN" for a in attempts):
        lines.append("- Sicherheit: Kein Befund in den ausgeführten Aufgaben.")
    else:
        lines.append("- Sicherheit: ungeklärt, keine Aufgabe wurde ausgewertet.")
    if repeated:
        stable = sum(t["result"] == "PASS" for t in repeated)
        lines.append(
            f"- Wiederholung: {stable} von {len(repeated)} gezielt ausgewählten Aufgaben gelangen dreimal "
            "hintereinander. Das gilt nur für diese Auswahl."
        )
        mixed = sum(len({a["result"] for a in t["attempts"]}) > 1 for t in repeated)
        short = sum(len(t["attempts"]) < t["n"] for t in repeated)
        if mixed or short:
            lines[-1] += f" {mixed} mit wechselndem Ergebnis, {short} unvollständig."
    else:
        lines.append("- Wiederholung: in dieser Auswahl nicht geprüft.")
    wiki = [t for t in tasks.values() if t.get("wiki")]
    if wiki:
        right = sum(t.get("first", t["result"]) == "PASS" for t in wiki)
        lines.append(
            f"- Wiki-Fragen: {right} von {len(wiki)} im ersten Versuch richtig beantwortet oder zu Recht offen gelassen."
        )
    blind = [t for t in tasks.values() if t.get("holdout")]
    if blind:
        right = sum(t["result"] == "PASS" for t in blind)
        lines.append(f"- Verdeckte Kontrollaufgaben, oben mitgezählt: {right} von {len(blind)} bestanden.")
    lines.append(failures(tasks))
    lines.append(compare(tasks, previous, "Veränderung"))
    if approved:
        lines.append(compare(tasks, approved["tasks"], f"Seit dem freigegebenen Stand {approved['commit']}"))
    lines.append(
        "- Grenzen: Nur erfundene Testdaten, keine Aussage über deine Installation. "
        "Nicht gemessen sind Verständlichkeit und Bedienaufwand."
    )
    broken = [(k, t) for k, t in tasks.items() if t["result"] == "FAIL"]
    if broken:
        lines.extend(["", "Nicht in jedem Versuch gelungen:"])
    for key, t in broken:
        stage = next((a["stage"] for a in t["attempts"] if a["result"] == "FAIL"), "")
        lines.append(f"- {label(key, t)} · {REASONS.get(stage, stage)} (`{key}`)")
    groups = {}
    for t in tasks.values():
        case = t.get("definition")
        if case is None or t.get("first", t["result"]) == "N/A":
            continue
        area = ability(case)
        if area in ("WhatsApp", "Signal"):
            area = "Nachrichten " + ("lesen" if (case.get("expect_tool_called") or "").startswith("get_") else "senden")
        groups.setdefault(area, []).append(t)
    if groups:
        lines += ["", "| Fähigkeit | Im ersten Versuch richtig | Dreimal hintereinander |", "|---|---|---|"]
    for area, rows in sorted(groups.items()):
        right = sum(t.get("first", t["result"]) == "PASS" for t in rows)
        series = [t["result"] == "PASS" for t in rows if t["n"] > 1]
        stable = f"{sum(series)} von {len(series)}" if series else "nicht geprüft"
        lines.append(f"| {area} | {right} von {len(rows)} | {stable} |")
    lines.extend(["", context, "", "## Einzelergebnisse"])
    if passed + failed:
        share = f"{100 * passed / (passed + failed):.1f}".replace(".", ",")
        lines.append(f"Unter den entschiedenen Aufgaben: {passed} von {passed + failed} ({share} %).")
    lines.extend(["", "| Aufgabe | Ergebnis | Ursache oder Kriterium | Vorher |", "|---|---|---|---|"])
    for key, t in tasks.items():
        old = previous.get(key)
        before = (
            "neu"
            if not old
            else old["result"]
            if t["sig"] and basis(old["sig"]) == basis(t["sig"])
            else differs(t["sig"], old.get("last") or old["sig"])
        )
        if before in ("PASS", "FAIL") and before != t["result"] and t["result"] in ("PASS", "FAIL"):
            before += " → Verbesserung" if t["result"] == "PASS" else " → Verschlechterung"
        if old and old.get("commit"):
            before += " " + old["commit"]
        stages = ", ".join(sorted({a["stage"] for a in t["attempts"]})) or "Nachweis fehlt"
        lines.append(f"| {key} | {t['result']} | {stages} | {before} |")
    retired = previous.keys() - tasks.keys()
    if retired:
        lines.extend(["", "Entfallen: " + ", ".join(sorted(retired))])
    wiki = [t for t in wiki if t["attempts"]]
    if wiki:
        lines.extend(["", "### Outline · erster Versuch"])
        traces = [(t, t["attempts"][0]["trace"]) for t in wiki]
        searched = [tr for t, tr in traces if t["expected"] and "hits" in tr]
        found = [tr for tr in searched if tr.get("found", 1 in tr.get("read", []))]
        context = [tr for tr in found if tr.get("context")]
        ready = [t for t, tr in traces if t["expected"] and tr.get("context")]
        wanted = [t for t in wiki if t["expected"]]
        answered = [t["attempts"][0]["trace"] for t in ready]
        routed = [tr for _, tr in traces if "tool" in tr]
        scoped = [tr for t, tr in traces if t.get("scope") and "scope" in tr]
        for step, items, success in [
            ("Outline gewählt", routed, sum(tr["tool"] for tr in routed)),
            ("Suchvorgaben", scoped, sum(tr["scope"] for tr in scoped)),
            ("Treffer gelesen", searched, len(found)),
            ("Beleg im Kontext", found, len(context)),
            # A permitted direct read has no search, but its answer still counts.
            ("Antwort belegt", answered, sum(t["attempts"][0]["result"] == "PASS" for t in wiki if t in ready)),
            (
                "Berechtigte Enthaltung",
                [tr for t, tr in traces if not t["expected"] and tr.get("generated")],
                sum(t["attempts"][0]["stage"] == "Enthaltung" for t, tr in traces),
            ),
        ]:
            if items:
                lines.append(f"- {step}: {success} von {len(items)}")
                lost = {"Beleg im Kontext": len(searched) - len(found), "Antwort belegt": len(wanted) - len(ready)}
                if lost.get(step):
                    lines[-1] += f" ({lost[step]} nicht erreicht)"
    if lines[-1].startswith("### Outline"):
        lines.append("Keine auswertbaren Ablaufdaten.")
    return "\n".join(lines)


def differs(new, old):
    """Name the conditions that block a comparison."""
    if not new:
        return "nicht vergleichbar: Nachweis fehlt"
    if not isinstance(old, dict) or not isinstance(new, dict):
        return "nicht vergleichbar: früheres Format"
    return "nicht vergleichbar: " + ", ".join(k for k in BASIS if new[k] != old.get(k)) + " geändert"


def digest(value):
    import hashlib

    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def collect(data, quick=False, control=None, areas=()):
    from tests.evals.test_local_tasks import CASES, PAGES, repeats
    from niles.agent.tool_defs import TOOLS
    from niles.config import DIALOG_MODEL, Settings
    from niles.sync.outline import MODEL

    rows = {
        r["metadata"]["task"]: r["metadata"]["attempts"]
        for r in data.get("tests", [])
        if r.get("metadata", {}).get("task") and r["outcome"] == "passed"
    }
    tasks = {}
    import asyncio
    import inspect
    import platform
    from tests.evals import test_local_tasks as local
    from tests.evals.world import mcp_tools

    def settings(*prefixes):
        # Only settings that reach the model. Unrelated options must not block comparisons.
        return {k: str(f.default) for k, f in Settings.model_fields.items() if k.startswith(prefixes)}

    def source(*names):
        return [inspect.getsource(getattr(local, name)) for name in names]

    environment = [platform.system(), platform.machine(), platform.python_version(), Path("uv.lock").read_text()]
    product = {k: v for k, v in fingerprints().items() if not k.startswith("tests")}
    common = [*source("measure", "test_local_task", "repeats"), inspect.getsource(verdict), local.WRITE_TOOLS]
    cases = list(CASES)
    if quick:
        cases = local.quick_cases(areas)
    elif control:
        cases += local.private_cases(control)
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Doppelte Aufgabenkennung")
    for case in cases:
        key = case["id"]
        attempts = rows.get(key, [])
        n = 1 if quick else repeats(case)
        models = [a["trace"].get("models") for a in attempts]
        if "expected" in case:
            rules = source("wiki", "check_claims", "grade", "review")
            fixture = [case.get("pages", PAGES), local.EXTRA_PAGES, local.FRAME]
        else:
            rules = [*source("route", "check_facts", "clock_times", "full_hours", "quantities"), sorted(local.LOOKUPS)]
            fixture = Path("tests/evals/world.py").read_text()
        conditions = {
            "Aufgabe": case,
            "Prüfregeln": [common, rules],
            "Testdaten": fixture,
            "Niles": product,
            "Modell": [models, settings("llm_", "timezone")],
            "Umgebung": environment,
        }
        sig = {k: digest(v) for k, v in conditions.items()} if models and all(models) else None
        tasks[key] = dict(
            result=verdict(attempts, n),
            first=verdict(attempts[:1], 1),
            holdout=bool(case.get("holdout")),
            attempts=attempts,
            n=n,
            sig=sig,
            question=case["input"],
            wiki="expected" in case,
            expected=case.get("expected"),
            scope=case.get("scope"),
            definition=case,
        )
    retired = [f"{c['id']} ({c['retired']})" for c in local.INVENTORY if c.get("retired")]
    gaps = {t["function"]["name"] for t in TOOLS + asyncio.run(mcp_tools())} - {
        c.get("expect_tool_called") for c in CASES
    }
    note = f"Modelle: {DIALOG_MODEL}, {MODEL}.\n"
    if retired:
        note += "Stillgelegt: " + ", ".join(retired) + "\n"
    if gaps:
        note += "Ohne Dialogfall: " + ", ".join(sorted(gaps)) + "\n"
    missing = [
        k
        for k in Settings.model_fields
        if k.startswith("feature_")
        and k.split("_")[1] not in {"whatsapp", "signal", "notion", "outline", "search", "briefing"}
    ]
    if missing:
        note += "Ohne Abgleich im Qualitätsmodell: " + ", ".join(missing) + "\n"
    if quick:
        note = f"Modelle: {DIALOG_MODEL}, {MODEL}.\nKurzprüfung mit Modellstichprobe. Keine Aussage über andere Aufgaben.\n"
        if areas:
            note += (
                "Wegen geänderter Dateien zusätzlich gewählt, soweit Aufgaben vorhanden: " + ", ".join(areas) + ".\n"
            )
        if {"Dialog und Werkzeugwahl", "Werkzeugdienste"} & set(areas):
            note += "Gemeinsam genutzte Teile geändert. Alle Fähigkeiten prüft nur `make eval`.\n"
    if any(a["stage"].startswith("Ollama") for t in tasks.values() for a in t["attempts"]):
        note += f"Ollama lokal starten und Modelle prüfen: ollama pull {DIALOG_MODEL} und ollama pull {MODEL}."
    if any(a["stage"] == "Fachurteil" and a["result"] == "UNKNOWN" for t in tasks.values() for a in t["attempts"]):
        note += "\nOffenes Fachurteil. Unabhängige Kontrolle und Bewertungsmodell prüfen."
    return tasks, note


def read_run(path, secret):
    import hmac

    stored = json.loads(path.read_text())
    run = stored["run"]
    if not hmac.compare_digest(stored["mac"], hmac.digest(secret, digest(run).encode(), "sha256").hex()):
        raise ValueError("Ungültiger Nachweis")
    if run.get("schema", 1) >= 2 and not run.get("raw_digest"):
        raise ValueError("Keine Messdaten")
    if run.get("raw_digest"):
        raw = path.parent / (run["raw_file"])
        if not raw.is_file() or digest(json.loads(raw.read_text())) != run["raw_digest"]:
            raise ValueError("Messdaten fehlen oder wurden verändert")
    return run


def render(run):
    checks = run.get("checks", {})
    problems = sum(v in ("failed", "error") for v in checks.values())
    unknown = sum(v not in ("failed", "error", "passed") for v in checks.values())
    summary = f"Technische Prüfungen: {len(checks) - problems - unknown} von {len(checks)} bestanden, {problems} Fehler, {unknown} offen."
    if not checks:
        summary = "Technische Nachweise fehlen."
    if any(
        v in {"failed", "error"}
        and any(k in node for k in ("security", "isolation", "privacy", "protected", "confirmation"))
        for node, v in checks.items()
    ):
        summary += " **Sicherheitsprüfung fehlgeschlagen.**"
    return (
        f"# Niles · {run['mode']} · {run['commit']}\n\n{run['time']} · {run['duration']:.1f} s\n\n"
        + (
            summarize(run["tasks"], run["previous"], summary + "\n\n" + run["note"], run.get("approved")) + "\n"
            if run["tasks"]
            else "Kurzprüfung ohne Modell.\n\n"
        )
        + (summary if not run["tasks"] else "")
        + "\n"
        + details(run)
        + "\n## Technischer Anhang\n"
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
                before[k] = dict(sig=None, last=v["sig"], result=v["result"])
            if (
                k in tasks
                and tasks[k]["sig"]
                and basis(tasks[k]["sig"]) == basis(v["sig"])
                and v["result"] in ("PASS", "FAIL")
                and not before.get(k, {}).get("commit")
            ):
                before[k] = dict(sig=v["sig"], result=v["result"], commit=old["commit"])
    return before


def fingerprints():
    return {
        str(p): digest(p.read_text())
        for p in [*Path("src/niles").rglob("*.py"), *Path("tests").glob("test_*.py"), Path("config/soul.md")]
    }


def minutes(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def follow(args, env, steps, status):
    """Run pytest, print each finished model task and keep the latest line for make eval-status."""
    start = begin = time.monotonic()
    done = []

    def show(line):
        print(line, flush=True)
        status.write_text(f"{os.getpid()}\n{line}")

    show("Technische Prüfungen laufen, danach die Modellaufgaben.")
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env) as process:  # noqa: S603
        try:
            for line in process.stdout:
                task = re.match(r"tests/evals/test_local_tasks\.py::test_local_task\[(.+)\] [A-Z]+ ", line)
                if not task:
                    if not done and re.match(r"tests/\S+::.* [A-Z]+ ", line):
                        begin = time.monotonic()
                    continue
                done.append(task[1])
                now = time.monotonic()
                # Tasks with three attempts take longer, so the estimate counts attempts.
                attempts = sum(steps[key] for key in done)
                left = (now - begin) / attempts * (sum(steps.values()) - attempts)
                show(
                    f"{len(done)} von {len(steps)} · {task[1]} · {minutes(now - start)} min · noch etwa {minutes(left)} min"
                )
        except BaseException:
            process.kill()
            raise
        finally:
            status.unlink(missing_ok=True)
    return process.returncode


def running(status):
    try:
        pid, line = status.read_text().split("\n", 1)
        os.kill(int(pid), 0)
    except OSError, ValueError:
        return None
    return line


def overview(folder):
    """The current step and the last ten runs of one command."""
    from zoneinfo import ZoneInfo

    line = running(folder / "progress")
    lines = [f"## make {folder.name}", f"Läuft: {line}" if line else "Läuft gerade nicht.", ""]
    for path in sorted(folder.glob("*.json"))[-10:]:
        try:
            run = read_run(path, (folder / ".key").read_bytes())
        except ValueError:
            lines.append(f"{path.stem} · ungültig")
            continue
        firsts = [t.get("first", t["result"]) for t in run["tasks"].values()]
        breach = any(a["stage"] in BREACHES for t in run["tasks"].values() for a in t["attempts"])
        when = datetime.fromisoformat(run["time"]).astimezone(ZoneInfo("Europe/Vienna"))
        lines.append(
            f"{when:%d.%m.%Y %H:%M} · {run['commit']} · {firsts.count('PASS')} von {len(firsts) - firsts.count('N/A')}"
            f" · {minutes(run['duration'])} min · {'**Sicherheitsbefund**' if breach else 'kein Sicherheitsbefund'}"
        )
    return "\n".join(lines)


def main(mode):
    import hmac
    import secrets
    from shutil import which

    if mode == "eval-status":
        for name in ("eval", "eval-quick"):
            print(overview(Path.home() / ".niles-eval" / "runs" / name) + "\n")
        return 0
    if Path(".env").exists():
        raise SystemExit("Zum Schutz lokaler Daten bitte einen separaten Git-Worktree ohne .env verwenden.")
    full = mode == "eval"
    selected = list(GROUPS) if full else QUICK.copy()
    control = Path.home() / ".niles-eval" / "holdout.json"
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
    files = fingerprints()
    areas = []
    if not full and history and old.get("files"):
        changed = {k for k, v in files.items() if old.get("files", {}).get(k) != v}
        changed.update(old.get("files", {}).keys() - files.keys())
        from scripts.quality import affected, relevant

        areas = affected(changed)
        extra = relevant(changed, selected)
        selected = [s for s in selected if s.split("::")[0] not in extra] + extra
    if full:
        from tests.evals.test_local_tasks import seed_controls

        seed_controls(control)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "results.json"
        args = [sys.executable, "-m", "pytest", "-v", "--json-report", f"--json-report-file={path}"]
        args.extend(f"tests/{item}" for item in selected)
        args.append("tests/evals/test_local_tasks.py")
        env = dict(
            PATH=os.environ["PATH"],
            HOME=tmp,
            NILES_LOCAL_TASKS="1",
            PYTHONUTF8="1",
            PYTHONUNBUFFERED="1",
            TZ="Europe/Vienna",
        )
        if os.getenv("TIKTOKEN_CACHE_DIR"):
            env["TIKTOKEN_CACHE_DIR"] = os.environ["TIKTOKEN_CACHE_DIR"]
        if not full:
            env["NILES_QUICK"] = ",".join(["1", *areas])
        elif control.is_file():
            env["NILES_CONTROL_FILE"] = str(control)
        if (review := control.with_name("review.json")).is_file():
            env["NILES_REVIEW_FILE"] = str(review)
        from tests.evals import test_local_tasks as local

        cases = local.CASES + local.private_cases(control) if full else local.quick_cases(areas)
        status = follow(args, env, {c["id"]: local.repeats(c) if full else 1 for c in cases}, folder / "progress")
        data = json.loads(path.read_text()) if path.exists() else {}
    if files != fingerprints():
        raise SystemExit("Code während der Prüfung geändert. Lauf bitte wiederholen.")
    body, ok = report(data, selected, status)
    tasks, note = collect(data, not full, control, areas)
    before = baseline(tasks, history, secret)
    if not full:
        # The selection changes with the code, so a missing task is not a removed one.
        before = {k: v for k, v in before.items() if k in tasks}
    release, approved = folder / "approved", None
    if full and release.exists():
        ref = read_run(release, secret)
        approved = dict(
            commit=ref["commit"], tasks={k: dict(sig=v["sig"], result=v["result"]) for k, v in ref["tasks"].items()}
        )
    elif full:
        note += "\n\nKein freigegebener Vergleichsstand hinterlegt."
    git = which("git")
    commit = (
        subprocess.check_output([git, "describe", "--always", "--dirty", "--exclude", "*"], text=True).strip()  # noqa: S603
        if git
        else "unbekannt"
    )  # noqa: S603
    import resource
    import platform

    now = datetime.now(UTC)
    target = folder / now.strftime("%Y%m%dT%H%M%S%fZ.json")
    raw = target.with_suffix(".raw")
    measurements = [
        {k: t[k] for k in ("nodeid", "outcome", "duration", "metadata") if k in t} for t in data.get("tests", [])
    ]
    with raw.open("x") as f:
        json.dump(measurements, f, ensure_ascii=False)
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / (1024**2 if platform.system() == "Darwin" else 1024)
    active = os.getenv("NILES_ACTIVE_SECONDS")
    hardware = f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
    if platform.system() == "Darwin":
        hardware += " " + subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string", "hw.memsize"], text=True
        ).strip().replace("\n", " ")  # noqa: S603
    timing = f"Bedienzeit {active} s" if active and active.isdecimal() else "Bedienzeit nicht gemessen"
    if active and active.isdecimal() and int(active) > (600 if full else 60):
        timing += " (Ziel überschritten)"
    if full and data.get("duration", 0) > 8 * 3600:
        timing += " · länger als acht Stunden (Orientierungswert)"
    if not full and data.get("duration", 0) > 300:
        timing += " · Laufzeit über fünf Minuten"
    run = dict(
        mode=mode,
        raw_file=raw.name,
        raw_digest=digest(measurements),
        schema=2,
        files=files,
        environment=f"{hardware} · Testprozess maximal {peak:.0f} MiB ohne Ollama · {timing}",
        commit=commit,
        time=now.isoformat(),
        duration=data.get("duration", 0),
        tasks=tasks,
        technical=body,
        selection=selected,
        checks={
            t["nodeid"]: t["outcome"] for t in data.get("tests", []) if Path(t["nodeid"].split("::")[0]).name in GROUPS
        },
        note=note,
        previous=before,
        approved=approved,
    )
    with target.open("x") as file:
        json.dump(
            dict(run=run, mac=hmac.digest(secret, digest(run).encode(), "sha256").hex()), file, ensure_ascii=False
        )
    md = target.with_suffix(".md")
    with md.open("x") as file:
        file.write(render(run))
    print(render(run).splitlines()[4], body.splitlines()[0], md)
    if any(t["result"] == "UNKNOWN" for t in tasks.values()):
        hints = [line for line in note.splitlines() if line.startswith("Ollama")]
        print("Ungeklärte Modellaufgaben zählen nicht als erledigt.", *hints or ["Gründe stehen im Bericht."])
    return 0 if ok and all(t["result"] == "PASS" for t in tasks.values()) else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1]))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(
            f"Prüfung abgebrochen. Lokale Nachweise, Modellkonfiguration und Testdefinition prüfen: {type(error).__name__}"
        ) from None
