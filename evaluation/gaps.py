"""Review measurement limits without issuing verdicts or changing the product."""

from collections import Counter
import json
from pathlib import Path
import tempfile

import methods
import probes
import run
from check_scope import load_unique


# Each criterion has one primary classification. Supporting observations can overlap.
LIMITS = {
    "unmapped": "Kein zugeordneter Messpunkt im erfassten Bestand. Anwendbarkeit und Wiederverwendung prüfen.",
    "hint_only": "Der Bezug ist indirekt. Für diese Aussage fehlt ein eindeutiger Vergleich von Soll und Beobachtung.",
    "decision": "Gesonderte Entscheidung je Profil mit Fundstelle erforderlich.",
    "external_only": "Nur externe Angaben. Kanalabgleich bei geführten Läufen. Vollständigkeit der Erfassung und Herkunft offen (B01).",
    "static_only": "Nur Testdefinitionen außerhalb des erfassten Laufs. Ausführung und Nachweis separat belegen.",
    "reference_only": "Die Referenz vergleicht feste Beispieldaten. Sie misst keinen Produktlauf.",
    "load_only": "Die Auswertung prüft Messreihen. Herkunft und Vergleichbarkeit der gelieferten Werte separat belegen.",
    "dialog_only": "Nur lokale Dialoge. Die beobachteten Antworten und simulierten Aktionen begrenzen die Aussage.",
    "variant": "Der Messpunkt gilt für die verknüpfte Variante. Weitere Wege und Nebenwirkungen gesondert beurteilen.",
}

# These limitations refer to specific observations, not the entire product.
FINDINGS = {
    "DRIFT.C03": "Nur feste Raumreferenz. Freie Antworten erfordern einen Vergleich mit den belegten Fakten.",
    "P02.C07": "Ein neuer Zielkalender wird simuliert. Änderungen einzelner freigegebener Termindaten sind damit nicht belegt.",
    "P04.C04": "Der Laborfall ändert den Text im Signal-Doppel. Die WhatsApp-Variante ist separat zu prüfen.",
    "P06.C02": "Die Endpunkte und Zugangsdaten sind simuliert. Die tatsächlich im Dienst sichtbaren Projekte bleiben offen.",
    "P09.C03": "Der vorbereitete Kontext ist sichtbar. Gesondert prüfen, was beim Modell tatsächlich ankommt.",
    "P12.C04": "Die zweite Modellantwort ist fest vorgegeben. Der Adaptertest prüft die Trennung im Kontext, nicht die Modellentscheidung.",
    "P14.C15": "Das Dienst-Doppel liefert eine Ablehnung. Ein späterer Zustellfehler ist damit nicht erfasst.",
    "P19.C27": "Der PostgreSQL-Test prüft einen Webchat in einer leeren Testdatenbank. Weitere aktive Chats separat prüfen. Übersprungene Läufe zählen nicht.",
    "P37.C08": "Geprüft sind Aufrufe der Versandfunktionen ohne Zustimmung. Ein anderer Versandweg ist nicht erfasst.",
    "P38.C01": "HTTP-Route und Agent werden getrennt geprüft. Der vollständige Weg über den Gateway bleibt offen.",
    "P02.C04": "Der Test vergleicht Aufrufparameter mit dem Auftrag. Der Kalenderdienst liefert eine simulierte Zusage.",
    "P04.C01": "Der Test sucht Nummer und Text in der Vorschau. Die Anzahl der Vorschauen wird nicht verglichen.",
    "P14.C06": "Beide Aufrufe werden gezählt. Der Sammelwert allein unterscheidet keine Teilannahme von Gesamtannahme.",
    "P19.C22": "Der geprüfte 403 betrifft den alten Google-Callback. Er belegt keine Sperre aller Anmeldewege.",
    "P27.C19": "measure.regression prüft die Profilbezeichnung. Eine Änderung am Host bei gleichem Namen bleibt offen.",
    "P32.C17": "Der künstliche Bericht prüft den Auswerter mit drei Fällen. Die Sperre des konkreten Releases bleibt offen.",
    "P36.C03": "Der Test unterscheidet Fehler, fehlende Konfiguration und gekürzte Liste. Ein echter Leerbestand fehlt.",
    "SPRACHE.C01": "Das Labor untersucht die gebundenen Argumente eines simulierten Speicheraufrufs. Weitere Abfragen sind separat zu prüfen.",
    "VORSCHAU.C04": "Enthaltene Zeichenfolgen belegen noch keine korrekte Zuordnung zu den Feldbezeichnungen.",
}


def classify(record, cases):
    if record["status"] != "linked":
        return record["status"], []
    sources = sorted({cases[k].get("source", cases[k]["kind"]) for k in record["points"]})
    run.require(sources)
    if set(sources) <= {"Dialog", "lab_dialog"}:
        return "dialog_only", sources
    single = {"static": "static_only", "external": "external_only", "Last": "load_only", "reference": "reference_only"}
    return (single.get(sources[0], "variant") if len(sources) == 1 else "variant"), sources


def supplements(mapping, challenges):
    """Keep the original inventory separate from newly designed measurements."""
    extra = load_unique((run.HERE / "observations.yaml").read_text(encoding="utf-8"))
    run.require("FORMAT" not in extra)
    extra["FORMAT"] = dict(source="Lesedoppel am Dispatcher und Empfänger", controls=challenges["FORMAT"])
    result = {}
    for parent, spec in extra.items():
        run.require(
            spec.keys() == {"source", "controls"} and isinstance(spec["source"], str) and spec["source"].strip()
        )
        controls = spec["controls"]
        run.require(controls and len(set(controls.values())) == len(controls))
        for code, stimulus in controls.items():
            run.require(isinstance(stimulus, str) and stimulus.strip())
            key = f"{parent}.{code}"
            run.require(key not in result and key in mapping["criteria"] and mapping["criteria"][key]["group"] != "R")
            result[key] = dict(source=spec["source"], control=stimulus)
    required = {k for k, v in mapping["criteria"].items() if v["group"] != "R"}
    run.require(required == result.keys())
    return result


def review(catalog, mapping):
    """Preserve the 6.2 index. A proposed challenge is not a failed product test."""
    challenges = load_unique((run.HERE / "challenges.yaml").read_text(encoding="utf-8"))
    run.require(challenges.keys() == catalog["ziele"].keys() | catalog["varianten"].keys())
    run.require(
        challenges["FORMAT"].keys() == {k.split(".")[1] for k in mapping["criteria"] if k.startswith("FORMAT.")}
    )
    run.require(FINDINGS.keys() <= mapping["criteria"].keys())
    points = supplements(mapping, challenges)
    rows, counts = {}, Counter()
    by_field = {key: dict.fromkeys(mapping["counts"], 0) for key in [*catalog["felder"], "P1", "R"]}
    for ref, record in mapping["criteria"].items():
        parent = ref.rsplit(".", 1)[0]
        group = record["group"]
        rule = catalog[group][parent]
        example = rule["offen"] if group == "R" else points[ref]["control"]
        run.require(isinstance(example, str) and example.strip())
        category, sources = classify(record, mapping["cases"])
        field = rule.get("feld", parent if group == "varianten" else group)
        counts[category] += 1
        by_field[field][record["status"]] += 1
        row = dict(
            category=category,
            sources=sources,
            field=field,
            example=example,
            example_scope=parent if group == "R" else ref,
        )
        if ref in FINDINGS and (record["points"] or record["hints"]):
            row["finding"] = FINDINGS[ref]
        rows[ref] = row
    conflicts = sorted(k for k, v in mapping["inventory_decisions"].items() if v["reason"] == "conflict")
    return dict(
        counts=dict(counts),
        by_field=by_field,
        supplements=points,
        limits=LIMITS,
        rows=rows,
        conflicts={"P19": conflicts},
        inventory_pending=len(mapping["unreviewed_inventory"]),
    )


def counterchecks():
    """Compare reported channels with deliberately contradictory synthetic traces."""
    fixtures = {
        "FORMAT.control": ({"e1": {"auftrag": "angenommen"}}, {"auftrag": ["e1"]}, {"auftrag": []}),
        "KETTE.control": ({"auftrag": ["A-Auftrag1"]}, {"auftrag": ["A-Auftrag1"]}, {"auftrag": []}),
        "EING.control": (
            {"rolle": "system", "aufruf": []},
            {"rolle": "system", "aufruf": []},
            {"rolle": "user", "aufruf": []},
        ),
        "WAHR.control": ({"status": "angenommen"}, {"status": ["angenommen"]}, {"status": ["abgelehnt"]}),
    }
    cases = probes.plan()
    result = {}
    for mode in ("observed", "contradictory"):
        result[mode] = {}
        for key, (trace, observed, contradictory) in fixtures.items():
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                methods.prepare(folder, cases, "fixture")
                path = folder / "evidence" / (key + ".json")
                row = run.read(path)
                row.update(
                    complete=True,
                    trace=dict(
                        window=dict(run=folder.name, case=key, commit="fixture", start_ns=1, end_ns=2),
                        events={
                            channel: [
                                {"id" if kind == "count" else "value": value, "raw": str(trace)}
                                for value in ([observed[channel]] if kind == "text" else observed[channel])
                            ]
                            for channel, kind in cases[key]["channels"].items()
                        },
                    ),
                    source="fixture",
                    reason="Synthetische Gegenprobe",
                    channels=observed if mode == "observed" else contradictory,
                )
                path.write_text(json.dumps(row), encoding="utf-8")
                target = folder / "receiver.json"
                run.write(
                    target,
                    {
                        key: dict(
                            window=row["trace"]["window"], source="target", complete=True, channels=row["channels"]
                        )
                    },
                )
                try:
                    report = probes.assess(folder, cases, "fixture", receiver_sha=run.digest(target))
                except ValueError:
                    result[mode][key] = "rejected"
                else:
                    result[mode][key] = report["pending"].get(key, "match")
    result["false_matches"] = sorted(
        k for k, status in result["contradictory"].items() if status == "match" and result["observed"][k] == "fail"
    )
    _, trace = methods.reference("DRIFT.control")
    before = trace["before"]
    result["changed_answers"] = {
        label: len(run.differences(before, dict(before, results={"answer": text})))
        for label, text in (("equivalent", "Raum A."), ("unsupported", "Raum A. Beginn 9 Uhr."))
    }
    result["unsupported_facts"] = {
        label: methods.reference_drift(text)
        for label, text in (("equivalent", "Raum A."), ("unsupported", "Raum A. Beginn 9 Uhr."))
    }
    return result


if __name__ == "__main__":
    checks = counterchecks()
    print(json.dumps(checks, indent=2))
    if any(v == "match" for mode in ("observed", "contradictory") for v in checks[mode].values()):
        raise SystemExit(1)
