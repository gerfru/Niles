"""Offline intent experiment. Never send user questions or credentials."""

import asyncio
import json
import math
from collections import Counter
from time import perf_counter

import httpx

from niles.actions.outline import _find_only, _overview_topic, question_parts
from niles.sync.outline import MODEL, embed

LABELS = ("fact", "summary", "structure", "find", "compare", "unclear")

# Each row contains one distinct utterance per label. No topic-specific vectors.
REFERENCES = """
Wann war der Termin?|Fasse meine Notizen zusammen|Liste die Kapitel auf|Finde mein Dokument|Vergleiche meine beiden Entwürfe
Wie hoch sind die Kosten?|Worum geht es in dieser Seite?|Wie ist das Dokument gegliedert?|Wo finde ich das Handbuch?|Was sind die Unterschiede?
Wer ist zuständig?|Gib mir einen Überblick|Welche Unterseiten gibt es?|Zeige mir den Link|Stelle die Varianten gegenüber
Wie funktioniert die Einrichtung?|Was habe ich dazu geschrieben?|Was sind die Hauptkapitel?|In welchem Dokument steht das?|Was haben die beiden gemeinsam?
Wo steht der Server?|Was sind die wichtigsten Aussagen?|Zeige mir das Inhaltsverzeichnis|Suche meine Unterlagen|Was ist anders als vorher?
What is the deadline?|Summarize this document|Show the table of contents|Find my notes|Compare the alternatives
How many items are required?|Give me an overview|List all child pages|Where is my guide?|How do they differ?
Who approved this?|What is this page about?|What are the main chapters?|Link to the document|What changed between versions?
How do I set it up?|What do my notes say?|Show the document hierarchy|Which page describes it?|Contrast the two plans
Where is it stored?|Explain the key points|How is it structured?|Search my files|What do they have in common?
"""

CALIBRATION = """
Wie schwer ist das Paket?|Erkläre mir kurz den Versand|Versand: welche Unterseiten|Suche Versand|Vergleiche Paket und Brief|Paket
What color is the roof?|Describe the roof project briefly|Roof subpages please|Get the roofing link|Tiles versus steel|Please continue
Wie lang ist die Strecke?|Was steht in meinen Reisenotizen?|Kapitel von Reisen|Link zur Reiseplanung|Bahn oder Auto im Vergleich|Schreib eine Mail
Who leads the orchestra?|Summarize my music diary|Music chapter list|Find the music folder|Compare strings and brass|Play music
"""

CASES = """
Wann läuft die Garantie ab?|Worum geht es in Werkstatt?|Werkstatt - was sind die Haupt-Kapitel?|Finde meine Werkstattdoku|Vergleiche Bohrer und Fräse|Werkstatt?
How deep is the well?|Summarize Water Systems|Main chapters of Water Systems|Find the plumbing manual|Compare wells and cisterns|And water?
Wie viele Module hat die Anlage?|Welche Inhalte habe ich über „Projekt Morgenrot“?|Welche Unterseiten hat Projekt Morgenrot?|Gib mir den Link zur Solardoku|Worin unterscheiden sich beide Solarpläne?|Mach das mal
Who owns the print queue?|What is Print Room about?|Show Print Room's child pages|Where can I find the printer instructions?|Laser vs inkjet: pros and cons|Print this now
Welcher Port ist für Orion vorgesehen?|Was steht so in meinen Orion-Notizen?|Wie gliedert sich Orion?|Suche Orion-Handbuch|Stell Orion und Vega gegenüber|Und weiter?
When does the museum close?|Give me the gist of Museum Week|List Museum Week sections|Link me to the museum guide|How do the museum passes differ?|Book tickets
Wo liegt der Ersatzschlüssel?|Fasse Hausordnung zusammen|Hauptkapitel von Hausordnung|In welchem Dokument steht die Hausordnung?|Was unterscheidet alte und neue Hausordnung?|Haus
How long do we keep backups?|Overview of Archive Policy|Subpages of Archive Policy|Which document covers retention?|Contrast local and remote archives|Do that again
Wann beginnt der Kurs?|Kursplanung kurz erklärt bitte|Liste alle direkten Unterseiten der Kursplanung|Wo finde ich meinen Kursplan?|Was haben Kurs A und B gemeinsam?|Lösch den Kurs
Which cable connects the display?|Walk me through the display notes briefly|Display guide: table of contents|Search display notes|What sets these screens apart?|Use the other one
Wer hat das Budget genehmigt?|Was ist der Kern meiner Budgetplanung?|Zeig mir die Kapitelstruktur des Budgets|Verlinke meine Budgetseite|Budgetentwürfe im Vergleich|Und das zweite?
Where do we keep seeds?|What have I written about gardening?|Which pages sit under Garden?|Get me the link to Garden|Differences between spring and fall planting|Garden stuff
Wie warm soll der Ofen sein?|Gib mir die Kurzfassung vom Backbuch|Was sind die Hauptkapitel im Backbuch?|Finde das Rezeptbuch|Vergleich die Backzeiten für Brot und Kuchen|Backe einen Kuchen
How much RAM does Nimbus need?|Tell me the key takeaways from Nimbus|How is the Nimbus wiki organized?|Locate Nimbus documentation|Compare Nimbus with Atlas|Tell me more
Welche Farbe hat das Kabel?|Erklär mir grob das Thema Verkabelung|Welche Kapitel enthält Verkabelung?|Schick mir den Pfad zur Kabeldoku|Was ist bei Kupfer anders als bei Glasfaser?|Bitte korrigieren
What time is rehearsal?|Recap my theatre journal|What are the main chapters of Theatre?|Find my playbook|What's different about the two scripts?|Not that one
Wie oft wechsle ich den Filter?|Worum geht's bei Wartung?|Wie heißen die Unterkapitel der Wartungsanleitung?|Such mir die Wartungsseite raus|Wartung vorher und nachher vergleichen|Ok danke
Who signed the lease?|Briefly explain the lease notes|List the headings under Lease|Point me to the lease file|What do both leases share?|Sign it for me
Wie heißt die Bibliothek?|Überblick über Leseliste|Leseliste: Unterseiten|Wo habe ich die Leseliste abgelegt?|Stelle Roman und Sachbuch gegenüber|Das dort
How many bikes are available?|What's in my cycling log in a nutshell?|Give me the cycling page tree|Where is my cycling log documented?|Compare bike models X and Y|Take a ride
Wie lautet die Frist im Vertrag?|Was hab ich zum Vertrag festgehalten?|Vertrag - welche Hauptkapitel?|Ich brauche den Link zum Vertrag|Unterschiede der Vertragsfassungen bitte|Vertrag ändern
What is the minimum batch size?|Can you sum up the factory notes?|Show the factory manual outline by chapter|Find the factory page for me|How does line one compare to line two?|Why?
Wann startet der Nachtzug?|Wie lässt sich Nachtzug kurz zusammenfassen?|Welche Hauptkapitel hat Nachtzug?|Zeig mir wo meine Zugnotizen liegen|Nachtzug versus Flug im Kostenvergleich|Fahr los
How fast is the motor?|Summarise the robotics handbook|What subpages belong to Robotics?|Can I have the robotics doc URL?|Compare the speed of motors A and B|Robotics
Wieviel kostet der Eintritt?|Fass meine Messedoku kurz zusamen|Wie ist die Messedoku aufgebaut?|Suche meine Messeunterlagen|Was hat sich zwischen beiden Messekonzepten geändert?|Und dazu?
"""


def rows(text, labels=LABELS):
    return [(q, label) for line in text.strip().splitlines() for label, q in zip(labels, line.split("|"), strict=True)]


def rules(question):
    topic = _overview_topic(question)
    if topic:
        return "structure" if topic[1] else "summary"
    if _find_only(question):
        return "find"
    return "compare" if question_parts(question) else "fact"


def rank(vector, references):
    query = json.loads(vector)
    scores = Counter()
    for ref, label in references:
        scores[label] = max(scores[label], math.sumprod(query, ref))
    (best, score), (_, second) = scores.most_common(2)
    return best, score, score - second


def classify(result, thresholds):
    label, score, margin = result
    return label if score >= thresholds[0] and margin >= thresholds[1] else "unclear"


async def main():
    refs, dev, cases = rows(REFERENCES, LABELS[:-1]), rows(CALIBRATION), rows(CASES)
    data = refs + dev + cases
    assert len({q.casefold() for q, _ in data}) == len(data)
    assert Counter(label for _, label in cases) == dict.fromkeys(LABELS, 25)
    vectors = []
    async with httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False, timeout=60) as client:
        for start in range(0, len(data), 8):
            vectors.extend(await embed(client, ["search_query: " + q for q, _ in data[start : start + 8]]))
    assert all(abs(math.hypot(*json.loads(v)) - 1) < 0.001 for v in vectors)
    references = [(json.loads(v), label) for v, (_, label) in zip(vectors[: len(refs)], refs, strict=True)]
    calibration = [rank(v, references) for v in vectors[len(refs) : len(refs) + len(dev)]]
    thresholds = max(
        ((s / 100, m / 100) for s in range(0, 81, 5) for m in range(0, 21, 2)),
        key=lambda t: sum(classify(r, t) == label for r, (_, label) in zip(calibration, dev, strict=True)),
    )
    print(MODEL, "minimum similarity / margin", thresholds)
    timings = []
    correct = {variant: Counter() for variant in ("rules", "nomic", "hybrid")}
    for (q, label), vector in zip(cases, vectors[-len(cases) :], strict=True):
        baseline = rules(q)
        start = perf_counter()
        prediction = classify(rank(vector, references), thresholds)
        timings.append((perf_counter() - start) * 1000)
        hybrid = baseline if baseline != "fact" else prediction
        for variant, answer in zip(correct, (baseline, prediction, hybrid), strict=True):
            correct[variant][label] += int(answer == label)
    p95 = sorted(timings)[math.ceil(0.95 * len(timings)) - 1]
    print(f"Warm classification p95: {p95:.3f} ms (excludes shared embedding)")
    for variant, counts in correct.items():
        print(variant, counts.total(), "/ 150", dict(counts))
    return any(c.total() >= 143 and min(c["summary"], c["structure"]) >= 24 for c in correct.values()) and p95 < 10


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
