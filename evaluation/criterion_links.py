"""Static links to observation points. No run results or implied coverage."""

import csv
import re
from collections import Counter

import run
from check_scope import load_unique


REASONS = {
    "format": "Darstellung oder Umwandlung ohne eigenen Nachweis des Zielverhaltens.",
    "helper": "Einzelfunktion ohne Prüfung der nachgelagerten Entscheidung.",
    "shape": "Form oder Existenz des Ergebnisses reicht für das fachliche Urteil nicht aus.",
    "adapter": "Dienstaufruf oder Rückgabewert ohne hinreichenden Nachweis der Zielwirkung.",
    "storage": "Speicheroperation ohne Beleg für die geforderte Grenze oder Nebenwirkung.",
    "config": "Einzelner Konfigurationswert ohne Abgleich mit dem wirksamen Profil.",
    "routing": "Werkzeugwahl oder Ablauf allein belegt weder Inhalt noch Wirkung.",
    "counter": "Interner Zähler allein belegt die geforderte Entscheidung nicht.",
    "judge": "Modellurteil ohne unabhängigen Nachweis der fachlichen Richtigkeit.",
    "prompt": "Promptinhalt allein belegt keine Durchsetzung.",
    "implicit": "Kein expliziter Vergleich der Zielwirkung.",
    "legacy": "Google-Altpfad. Seine Fehlerbehandlung belegt keine Abschaltung nach P19.",
    "conflict": "Der Test erwartet einen erfolgreichen Google-Callback entgegen P19.",
    "missing": "Historische Definition entfallen. Kein Urteil auf einen Nachfolger übertragen.",
}


def additional_tests(links, inventory):
    """Attach reviewed static observations only to the exact source revision."""
    with (run.HERE / "Bestand.csv").open(encoding="utf-8-sig", newline="") as stream:
        known = {
            row["Datei"] + "::" + row["Testdefinition"].replace(".", "::")
            for row in csv.DictReader(stream, delimiter=";")
        }
    selected, decisions, pending = {}, {}, set(known)
    for path, group in inventory.items():
        file = run.ROOT / path
        run.require(path.startswith("tests/") and file.resolve().is_relative_to((run.ROOT / "tests").resolve()))
        current = file.is_file() and run.digest(file) == group["sha256"]
        source = file.read_text(encoding="utf-8").splitlines() if current else []
        definitions = {
            i: match[1]
            for i, text in enumerate(source, 1)
            if (match := re.match(r"\s*(?:async )?def (test_\w+)\(", text))
        }
        for name, (line, checks, assessment) in group["tests"].items():
            key = path + "::" + name.replace(".", "::")
            run.require(key not in links and key not in decisions)
            if not current:
                pending.add(key)
                continue
            pending.discard(key)
            function = name.split(".")[-1]
            if assessment == "missing":
                run.require(function not in definitions.values())
                run.require(key in known and line == 0 and checks == [])
            else:
                run.require(definitions.get(line) == function)
                end = next((i for i in definitions if i > line), len(source) + 1)
                run.require(checks == sorted(set(checks)))
                for n in checks:
                    run.require(line < n < end and re.search("assert|raises|fail|warns", source[n - 1]))
                run.require(checks or assessment == "implicit")
            entry = dict(
                kind="static", node=key, line=line, checks=checks, file_sha256=group["sha256"], historical=key in known
            )
            if assessment in REASONS:
                decisions[key] = dict(entry, reason=assessment, detail=REASONS[assessment])
            else:
                selected[key] = entry
                links[key] = assessment.split()
    return selected, decisions, sorted(pending)


def connect(criteria, cases, links):
    records = {}
    for group, parents in criteria.items():
        for parent, values in parents.items():
            for code, text in values.items():
                ref = f"{parent}.{code}"
                run.require(ref not in records)
                records[ref] = dict(group=group, criterion=text, points=[], hints=[])
    used = set()
    for key, case in cases.items():
        label = key.rsplit("/", 1)[0] if key.startswith("Dialog/") else key
        used.add(label)
        refs = links.get(label)
        if not isinstance(refs, list) or (not refs and not (key.startswith("lab/") and key.endswith(".normal"))):
            raise ValueError(f"Zuordnung fehlt: {label}")
        seen = set()
        for value in refs:
            run.require(isinstance(value, str))
            ref = value.removeprefix("?")
            if ref not in records or ref in seen or records[ref]["group"] == "R":
                raise ValueError(f"Ungültige Zuordnung: {label} → {value}")
            seen.add(ref)
            records[ref]["hints" if value.startswith("?") else "points"].append(key)
        case["references"] = refs
    if links.keys() != used:
        raise ValueError(f"Unbekannte Fälle: {links.keys() - used}")
    for record in records.values():
        if record["group"] == "R":
            status = "decision"
        elif record["points"]:
            status = "linked"
        else:
            status = "hint_only" if record["hints"] else "unmapped"
        record["status"] = status
    return dict(criteria=records, cases=cases, counts=dict(Counter(r["status"] for r in records.values())))


def build(criteria, executions, lab, rows):
    links = load_unique((run.HERE / "links.yaml").read_text(encoding="utf-8"))
    nodes = {uid: node for node, uid in run.node_index().items()}
    inventory = load_unique((run.HERE / "inventory.yaml").read_text(encoding="utf-8"))
    cases, decisions, unreviewed = additional_tests(links, inventory)
    for key in executions:
        row = rows[key]
        kind = key.split("/")[0]
        cases[key] = dict(
            kind=kind,
            node=nodes[key] if kind != "Last" else "evaluation/measure.py",
            measure=row["Messpunkt"],
            expected=row["Soll"],
            method=row["Art"],
        )
    for name, case in lab.items():
        cases["lab/" + name] = dict(kind="lab", **case)
    return dict(
        connect(criteria, cases, links),
        inventory_decisions=decisions,
        unreviewed_inventory=unreviewed,
    )
