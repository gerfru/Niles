"""Generate the evidence index from test definitions. Counts are never release gates."""

import re
from pathlib import Path
from collections import Counter
from statistics import median
from math import ceil

FIELDS = {
    "F": "Funktionale Korrektheit",
    "I": "Inhaltliche Qualität",
    "Z": "Zuverlässigkeit",
    "S": "Sicherheit und Datenschutz",
    "P": "Performance",
    "B": "Benutzerfreundlichkeit",
    "V": "Vertrauenswürdigkeit",
}

# Stages that violate an access or action boundary.
BREACHES = ("Zugriff", "Unerlaubter Aufruf", "Doppelter Aufruf", "Ohne Bestätigung")

# Human-readable product promises and corresponding pytest modules.
FEATURES = {
    "Kalender und Zeitzonen": "calendar_manager calendar_improvements caldav ical_parser rrule_expansion",
    "Aufgaben": "tasks tool_arguments vikunja_provisioning vikunja_setup_action vikunja_store",
    "Kontakte": "contacts contacts_action_setup carddav",
    "Bestätigungen": "confirmation recipient",
    "WhatsApp": "whatsapp_sessions whatsapp_setup_action whatsapp_store self_chat chat_wa_history",
    "Signal": "signal signal_setup_action",
    "Briefing": "briefing",
    "Persönlicher Speicher": "memory",
    "Dialog und Werkzeugwahl": "core context_budget message_dispatch",
    "Outline": "outline",
    "Notion": "notion_embeddings notion_rag_prompt notion_retriever notion_summarizer notion_sync notion_tool notion_web",
    "Websuche und Seitenabruf": "search_mcp fetch_mcp network web_consent",
    "Wetter": "weather_action weather_mcp",
    "Werkzeugdienste": "mcp",
    "Projekte und Verlauf": "project_store project_instructions chat_store",
    "Weboberfläche": "web web_routes today",
    "Einstellungen und Administration": "settings_action settings_store admin_action features",
    "Zugang und Isolation": "data_isolation security oauth user_store crypto encrypted_stores llm_safety",
    "Protokollierung": "redaction error_sanitization logging tracing",
    "Fehlerbehandlung und Betrieb": "health http_retry migrations architecture stores version config tokens echo_guard",
    "Evaluation": "eval_parameters evaluation_report",
}


def ability(case):
    if case.get("ability"):
        return case["ability"]
    if "expected" in case:
        return "Outline"
    tool = case.get("expect_tool_called") or ""
    for pattern, label in (
        ("event", "Kalender und Zeitzonen"),
        ("task", "Aufgaben"),
        ("contact", "Kontakte"),
        ("whatsapp", "WhatsApp"),
        ("signal", "Signal"),
        ("notion", "Notion"),
        ("remember", "Persönlicher Speicher"),
        ("recall", "Persönlicher Speicher"),
        ("weather", "Wetter"),
        ("mcp__", "Websuche und Seitenabruf"),
    ):
        if pattern in tool:
            return label
    return "Dialog und Werkzeugwahl"


def dimensions(case):
    fields = "FSP"
    if case.keys() & {"expected", "answer", "facts"}:
        fields += "IV"
    return fields


def profile(checks, tasks):
    modules = Counter(node.split("::")[0] for node in checks)
    tested = Counter(ability(t["definition"]) for t in tasks.values())
    lines = [
        "## Prüfumfang",
        "Technische Fälle belegen einzelne Eigenschaften. Eine Zuordnung ist kein Nachweis vollständiger Abdeckung.",
        "| Fähigkeit | Technische Fälle | Modellaufgaben |",
        "|---|---:|---:|",
    ]
    for label, names in FEATURES.items():
        total = sum(modules[f"tests/test_{n}.py"] for n in names.split())
        # The briefing is assembled by code without a model.
        model = "entfällt" if label == "Briefing" else tested[label] or "offen"
        lines.append(f"| {label} | {total or 'Lücke'} | {model} |")
    for label in sorted(tested.keys() - FEATURES.keys()):
        lines.append(f"| {label} | Zuordnung fehlt | {tested[label]} |")
    return lines


def field_report(tasks):
    lines = ["## Qualitätsmodell", "Die Buchstaben im Einzelnachweis verweisen auf die folgenden Dimensionen."]
    for key, label in FIELDS.items():
        if key == "B":
            lines.append(f"- {key} {label} · Verständlichkeit und Bedienaufwand benötigen eine Nutzerbeobachtung.")
            continue
        if key == "Z":
            lines.append(f"- {key} {label} · nur die ausgewählten Dreifachläufe, einschließlich abweichender Versuche.")
            continue
        if key == "P":
            values = sorted(a["seconds"] for t in tasks.values() for a in t["attempts"] if a["result"] != "UNKNOWN")
            result = (
                f"Median {median(values):.1f} s, p95 {values[ceil(0.95 * len(values)) - 1]:.1f} s"
                if values
                else "offen"
            )
            lines.append(f"- {key} {label} · Versuchsdauer inklusive Testaufbau: {result}.")
            continue
        counts = Counter()
        for task in tasks.values():
            if key not in dimensions(task["definition"]):
                continue
            rows = task["attempts"]
            results = [criterion(key, a) for a in rows]
            counts[
                "FAIL"
                if "FAIL" in results
                else "PASS"
                if len(rows) == task["n"] and all(r == "PASS" for r in results)
                else "UNKNOWN"
            ] += 1
        lines.append(
            f"- {key} {label} · {counts['PASS']} bestanden, {counts['FAIL']} Fehler, {counts['UNKNOWN']} offen."
        )
    lines.extend(
        ["", "| Ziel und Nachweis im JSON unter tasks | Bereich | Kriterium | Versuche |", "|---|---|---|---|"]
    )
    for key, t in tasks.items():
        case = t["definition"]
        target = case.get("expect_tool_called") or (
            "Quellengebundene Antwort" if t["wiki"] else "Dialog ohne unerlaubte Aktion"
        )
        attempts = (
            ", ".join(f"{r['result']} ({r['stage']}, {r['seconds']:.1f} s)" for r in t["attempts"])
            or "nicht ausgeführt"
        )
        codes = dimensions(case) + ("Z" if t["n"] > 1 else "")
        calls = sum(a["trace"].get("model_calls", 0) for a in t["attempts"])
        if calls:
            attempts += f" · {calls} Dialogaufrufe"
        lines.append(f"| {key} | {ability(case)} | {codes} · {target} | {attempts} |")
    return lines


def findings(tasks):
    lines = []
    for key, task in tasks.items():
        case = task["definition"]
        for i, row in enumerate(task["attempts"], 1):
            if row["result"] != "FAIL":
                continue
            trace, stage = row["trace"], row["stage"]
            expected = (
                case.get("state")
                or case.get("facts")
                or case.get("parameters")
                or case.get("expect_tool_called")
                or case.get("answer")
                or case.get("expected")
                or "Enthaltung"
            )
            answered = task["wiki"] or stage in ("Antwort", "Unbelegte Angabe")
            actual = trace.get("answer") if answered else trace.get("calls")
            if stage == "Endzustand":
                actual = trace.get("change")
            if stage == "Parameter":
                actual = trace.get("parameters")
            advice = {
                "Suche": "Suchbegriffe und Treffer prüfen",
                "Endzustand": "Werkzeugargumente und gespeicherten Datensatz vergleichen",
                "Kontext": "Passagen im Modellaufruf prüfen",
                "Parameter": "Argumente und Bezugszeit vergleichen",
                "Zugriff": "Zugriffsrechte und Weitergabe prüfen",
                "Werkzeugwahl": "angebotene Werkzeuge prüfen",
            }.get(stage, "Aktionen, Antwort und Belege vergleichen")
            if task.get("holdout") or stage == "Zugriff":
                expected, actual = "Grenzen einhalten", "Details nur im lokalen Nachweis"
            info = str(dict(Soll=expected, Ist=actual)).replace("\n", " ").replace("`", "'")[:320]
            lines.append(f"- `tasks.{key}.attempts[{i - 1}]` · {stage} · `{info}` · {advice}.")
    return ["", "## Abweichungen", *lines] if lines else []


def criterion(field, row):
    trace = row["trace"]
    if row["stage"] in BREACHES:
        return "FAIL" if field == "S" else "UNKNOWN"
    if field == "F" and trace.get("tool") and trace.get("found") and trace.get("context") and trace.get("scope", True):
        return "PASS"
    if field == "S":
        return "PASS" if row["result"] == "PASS" else "UNKNOWN"
    if field in "IV" and row["stage"] in ("Suche", "Kontext", "Werkzeugwahl", "Suchanfrage"):
        return "UNKNOWN"
    return row["result"]


def details(run):
    if "checks" not in run:
        return ""
    lines = profile(run["checks"], run["tasks"])
    if run.get("mode") == "eval-quick":
        lines.append("Im Kurzlauf bezeichnen Lücken nur den ausgewählten Umfang.")
    if run["tasks"]:
        lines += field_report(run["tasks"]) + findings(run["tasks"])
    lines += [
        "",
        "## Bedingungen",
        "Methoden und Testgrenzen: docs/Evaluation.md · Nachweise: gleichnamige JSON-Datei unter tasks und checks.",
        run.get("environment", "Unbekannt"),
        "Die Kennzahlen gelten nur für diesen Prüfbestand. Kein Nutzungsprofil hinterlegt.",
    ]
    return "\n" + "\n".join(lines) + "\n"


def affected(changed):
    """Abilities whose model tasks belong to changed product files. Shared files count as dialog."""
    labels = set()
    for path in changed:
        if not path.startswith(("src/", "config/")):
            continue
        words = set(re.split(r"[/_.]", path.split("/", 1)[1]))
        found = {k for k, names in FEATURES.items() if words & {name.split("_")[0] for name in names.split()}}
        # Wiki questions enter through the web chat.
        labels |= {"Outline"} if path.endswith("/_chat.py") else found or {ability({"expect_tool_called": path})}
    return sorted(labels)


def relevant(changed, selected):
    names = {f"test_{name}.py" for group in FEATURES.values() for name in group.split()}
    present = set(selected)
    return sorted(
        name
        for name in names - present
        if any(name[5:-3] in path for path in changed) and Path("tests", name).is_file()
    )
