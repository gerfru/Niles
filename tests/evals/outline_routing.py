"""Isolated follow-up; no application configuration or production input."""

import asyncio
import json
import re
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID
import numpy as np
import httpx
import asyncpg
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
from threadpoolctl import threadpool_limits
from tests.evals import outline_lab as lab
from tests.evals.outline_intents import rows, REFERENCES, LABELS, CASES, CALIBRATION
from niles.actions import outline as action
from niles.sync.outline import embed

fixtures = json.loads(Path(__file__).with_name("outline_calibration.json").read_text(encoding="utf-8"))
TRAIN = "\n".join(fixtures["templates"])
TEST = "\n".join(fixtures["calibration"])
topics = ["Alpenblick", "Project Cedar", "Werkhalle", "Rivergate", "Flugplatz", "Studio West"]
titles = topics + [
    "Nordlicht",
    "Polarstern",
    "Sonnental",
    "Copper Bay",
    "East Pier",
    "Orchard Plan",
    "Hafen 9",
    "Hafen 4",
    "Juniper",
    "Film Lab",
    "Darkroom",
    "Mondbasis",
    "Erdstation",
    "Kranich",
    "Falke",
    "Blue Lake",
    "Red Lake",
    "Werkbank",
    "Weather Station",
    "Kellerklima",
    "Falcon",
    "Eagle",
    "Bergwind",
    "Talwind",
]
# Synthetic title catalog, separate from the question labels.
catalog = titles + [
    "Windrose",
    "Borealis",
    "Kiesel",
    "Fernbank",
    "Wolkenrad",
    "Silver Gate",
    "Moosgarten",
    "Granite Hall",
    "Komet",
    "River Mill",
    "Birkenhof",
    "Ember",
    "Sandburg",
    "Raven",
    "Sonnenpfad",
    "Maple Lane",
    "Kieselstein",
    "Fjord",
]
mask = re.compile(r'„[^“]+“|"[^"]+"|\b(?:' + "|".join(map(re.escape, catalog)) + r")\b", re.I)


def clean(q):
    return mask.sub("[TOPIC]", q)


def explicit(q):
    # Separate requests for an inventory of headings from questions about a single heading.
    if re.search(
        r"\b(?:welche|liste|zeige?|nenne|list|show|which|what are)\b.*\b(?:unterseiten|hauptkapitel|kapitel|subpages|chapters|child pages|headings)\b|\b(?:gliederung|seitenbaum|kapitelstruktur|inhaltsverzeichnis|table of contents|page tree)\b",
        q,
        re.I,
    ):
        return "structure"
    if re.search(
        r"\b(?:zusammenfassung|kurzfassung|überblick|summari[sz]e|overview|recap|gist|key takeaways|worum geht|welche inhalte habe ich)\b",
        q,
        re.I,
    ):
        return "summary"
    return None


NEW = """
Welcher Dienst läuft auf Windrose?|Welche Kernpunkte enthält die Beschreibung von Windrose?|Windrose: bitte die Kapitelnamen ohne Text|Wo gibt es das Windrose-Dokument zum Nachlesen?|Zeig, was sich bei Windrose gegenüber Version eins geändert hat|Windrose aktualisieren
What are the dimensions of Borealis?|Give a concise account of Borealis|What are the child pages of Borealis?|Can you fetch the Borealis page link?|Borealis and Polaris: how are they similar?|Copy Borealis
Wo steht der Ersatzmotor für Kiesel?|Was hat es mit dem Thema Kiesel laut meinen Notizen auf sich?|Ist die Gliederung von Kiesel als Liste verfügbar?|Wo finde ich den Originaleintrag zu Kiesel?|Kiesel alt und neu nebeneinander bitte|Dann halt Kiesel
How often are the Fernbank logs rotated?|What does the Fernbank document discuss?|Show me the names of the sections in Fernbank|Link the Fernbank handbook please|How does Fernbank stack up against Greenbank?|Switch to the other one
Welche Farbe ist für Wolkenrad vorgeschrieben?|Wolkenrad – gib mir die wichtigsten Punkte|Welche Hauptkapitel umfasst Wolkenrad?|Gib mir die Dokumentadresse von Wolkenrad|Was trennt Wolkenrad von Windrose?|Nimm Wolkenrad raus
What are the entry requirements for Silver Gate?|Overview of Silver Gate in two lines|Which pages are nested directly under Silver Gate?|Where's the Silver Gate document located?|Compare both Silver Gate budgets for me|Silver Gate tomorrow?
Wer hat die Bewässerungsanlage abgenommen?|Was steht so über Bewässerung in meiner Doku?|Bewässerung: nur die Kapitelüberschriften bitte|Wo wurde der Bewässerungsplan abgelegt?|Welche Merkmale teilen die beiden Bewässerungssysteme?|Bewässere die Pflanzen
How many taps are installed at Granite Hall?|What did I record about Granite Hall in general?|Show me how the Granite Hall wiki is arranged|Take me to the Granite Hall reference|What differs between the old and new Granite Hall plans?|Go on with Granite Hall
Was ist der Zweck des Schalters in Komet?|Bitte eine kurze Zusammenfassung zu Komet|Nenne mir sämtliche Unterseiten von Komet|Hast du die Komet-Seite zum Anklicken?|Worin stimmen Komet und Meteor überein?|Erstell einen Termin
When is River Mill inspected?|What are the essentials in the River Mill file?|Give me the table of contents for River Mill|Please dig up the River Mill page|Where does the River Mill plan diverge from the previous one?|A little more
Welches Öl kommt in den Kompressor?|Was muss ich grob über die Kompressorwartung wissen?|Zeig die Struktur der Kompressordoku|Wo hatte ich die Kompressoranleitung gespeichert?|Wie unterscheiden sich beide Kompressoren im Betrieb?|Kompressor einschalten
Who is responsible for Ember's release?|Ember in a nutshell, based on my documents|List Ember's top-level headings|Show the document link for Ember|Ember vs Ash, what's different?|Send a message to Ember
Wie hoch ist die Kaution am Birkenhof?|Was wurde über Birkenhof festgehalten?|Liste die Kapitel von Birkenhof in Reihenfolge|Schick mir die URL zu Birkenhof|Stelle Birkenhof dem Lindenhof gegenüber|Lass uns damit anfangen
Where is the antenna connector on the radio?|Summarize the radio installation notes for me|Radio installation: what subsections are there?|Find my page on radio installation|Tell me how the two antennas differ|Change the channel
Wann ist der Abgabetermin für Sandburg?|Worum geht es bei „Sandburg“ genau?|Sandburg - wie ist das Dokument untergliedert?|Suche das Dokument über Sandburg|Was hat Sandburg mit Strandhaus gemeinsam?|Sandburg neu
How much disk space does Raven need?|Walk me through the highlights of Raven|What pages are one level below Raven?|I'd like a hyperlink to Raven|Raven and Crow side by side please|Raven!
Wie viele Helfer sind fürs Sommerfest eingetragen?|Kurzfassung meiner Sommerfestplanung bitte|Wie lauten die Überschriften der Sommerfestplanung?|Welches Dokument beschreibt das Sommerfest?|Welches Fest war teurer, Sommerfest oder Herbstfest?|Und sonst noch?
Is the tunnel open on Sundays?|What do my notes on the tunnel broadly say?|Could you list the chapters in the tunnel report?|Which document should I open to read about the tunnel?|Compare the tunnel designs by cost|Open the tunnel
Welche Ausrüstung brauche ich für Sonnenpfad?|Welche Inhalte habe ich zu Sonnenpfad?|Sonnenpfad – bitte den Seitenbaum|An welcher Stelle finde ich die Sonnenpfad-Seite?|Sonnenpfad oder Waldweg – Unterschiede bitte|Bitte das da
How do I reset the Maple Lane controller?|What's the central message of Maple Lane?|Which subpages belong under Maple Lane?|Get the direct URL for Maple Lane|Compare the two Maple Lane revisions|Approve Maple Lane
Wie groß ist das Becken im Moosgarten?|Ich hätte gern einen Überblick zum Moosgarten|Moosgarten – liste alle direkten Kinderseiten|Finde meine Moosgarten-Unterlagen|Was ist neu am zweiten Moosgarten-Entwurf verglichen mit dem ersten?|Moosgarten anlegen
Which year did the observatory reopen?|What are the key takeaways from my observatory records?|Name the chapters in the observatory notes|Help me locate my observatory page|Where do the observatory proposals agree?|The last one
Wie lange dauert die Prüfung von Kieselstein?|Fasse das Thema Kieselstein in einem Absatz zusammen|Was sind die Unterseiten zu Kieselstein?|Hast du den Dokumentlink für Kieselstein?|Vergleich Kieselstein mit Komet hinsichtlich Laufzeit|Das stimmt nicht
How should I configure Fjord for offline use?|What have I noted down on Fjord, briefly?|Show the Fjord page hierarchy|Find the original Fjord guide|How do Fjord and Bay compare on memory usage?|Fjord please
Wo liegt die Anleitung laut dem Wartungsprotokoll physisch?|Was sagt die Notiz zur Dachsanierung im Groben?|Wie sieht das Inhaltsverzeichniss der Dachsanierung aus?|Verweise mich auf die Seite zur Dachsanierung|Was spricht für Dachziegel im Vergleich zu Schiefer?|Füge ein Kapitel hinzu
"""


async def fallback(client, question):
    system = (
        "Classify the user's German or English request for a personal wiki. "
        "Do not answer or execute it. Return JSON only. "
        "fact: specific information, requirements, procedures, dates, amounts, people. "
        "summary: explain a topic, summarize or give an overview of documented contents. "
        "structure: list chapter names, headings, hierarchy, child pages or table of contents. "
        "find: locate a file, original, link or document rather than explain its contents. "
        "compare: differences or similarities between alternatives or versions. "
        "unclear: incomplete, ambiguous, unrelated, or action request outside read-only wiki lookup. "
        "topic: exact topic phrase from input or empty if unclear."
    )
    schema = {
        "type": "object",
        "properties": {"intent": {"type": "string", "enum": list(LABELS)}, "topic": {"type": "string"}},
        "required": ["intent", "topic"],
        "additionalProperties": False,
    }
    response = await client.post(
        "/api/chat",
        json={
            "model": "qwen3:8b",
            "think": False,
            "stream": False,
            "format": schema,
            "options": {"temperature": 0, "seed": 42, "num_ctx": 8192, "num_predict": 96},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
        },
    )
    response.raise_for_status()
    data = response.json()
    assert data["done"] and data["done_reason"] == "stop" and not data["message"].get("tool_calls")
    result = json.loads(data["message"]["content"])
    assert set(result) == {"intent", "topic"} and result["intent"] in LABELS and isinstance(result["topic"], str)
    return result["intent"]


async def vectors(client, questions):
    result = []
    for i in range(0, len(questions), 8):
        result.extend(await embed(client, ["search_query: " + q for q in questions[i : i + 8]]))
    return np.array([json.loads(v) for v in result])


async def evaluate(client):
    train = rows(REFERENCES, LABELS[:-1]) + rows(CASES)
    for i, t in enumerate(topics):
        train.extend((q.replace("X", t).replace("Y", topics[i - 1]), y) for q, y in rows(TRAIN))
    dev = rows(CALIBRATION) + rows(TEST)
    test = rows(NEW)
    reserved = {clean(q).casefold() for q, _ in test}
    dev = [(q, y) for q, y in dev if clean(q).casefold() not in reserved]
    reserved.update(clean(q).casefold() for q, _ in dev)
    train = [(q, y) for q, y in train if clean(q).casefold() not in reserved]
    assert Counter(y for q, y in test) == dict.fromkeys(LABELS, 25)
    assert len(set(q.casefold() for q, _ in test)) == 150
    print("train/dev/test", len(train), len(dev), len(test), "masked", sum(clean(q) != q for q, _ in test))
    questions = [clean(q) for q, y in train + dev + test]
    unique = list(dict.fromkeys(questions))
    lookup = dict(zip(unique, await vectors(client, unique), strict=True))

    def features(dataset):
        return [lookup[clean(q)] for q, _ in dataset]

    model = LogisticRegression(alpha=10, max_iter=1000, tol=1e-6).fit(features(train), [y for q, y in train])

    def scores(data):
        prob = model.predict_proba(features(data))
        return np.array([1 if explicit(q) else max(p) for (q, _), p in zip(data, prob, strict=True)])

    threshold = np.quantile(scores(dev), 0.15)
    print("threshold", threshold, "dev calls", sum(scores(dev) < threshold))
    truth = np.array([y for q, y in test])
    raw = model.predict(features(test))
    guarded = np.array([explicit(q) or p for (q, _), p in zip(test, raw, strict=True)])
    final = guarded.copy()
    durations = []
    for i in np.flatnonzero(scores(test) < threshold):
        start = time.perf_counter()
        final[i] = await fallback(client, test[i][0])
        durations.append(time.perf_counter() - start)
    for name, pred in [("C", raw), ("guarded", guarded), ("D", final)]:
        cm = confusion_matrix(truth, pred, labels=LABELS)
        print(
            name,
            cm.trace(),
            cm.diagonal(),
            "DE/EN",
            [int((pred == truth).reshape(25, 6)[j::2].sum()) for j in range(2)],
        )
    print(LABELS, cm, sep="\n")
    print(
        "calls",
        len(durations),
        "fixed",
        sum((final == truth) & (guarded != truth)),
        "broken",
        sum((final != truth) & (guarded == truth)),
        "p50/p95",
        np.percentile(durations, [50, 95]) if durations else "n/a",
    )
    passed = cm.trace() >= 143 and min(cm[1, 1], cm[2, 2]) >= 24 and len(durations) <= 30
    print("Routing gate:", passed)
    return model, threshold, passed


async def smoke(client, model, threshold, transport, fixture, options):
    origin = "https://wiki.example.invalid"
    async with asyncpg.create_pool(**options) as pool, httpx.AsyncClient(base_url=origin, transport=transport) as wiki:
        store = lab.OutlineStore(pool, lab.FieldEncryptor(lab.FieldEncryptor.generate_key()), origin)
        outline = action.Outline(
            store, wiki, client, SimpleNamespace(llm_timeout=120, llm_num_ctx=8192, outline_free_text_answers=False)
        )
        for uid, key in enumerate(fixture["keys"], 1):
            await outline.connect(uid, key)
        await outline.sync()
        assert not await store.owners()
        first, second = await store.get(1), await store.get(2)
        private = await outline._document(first.key, UUID(fixture["private"]))
        assert not await store.fingerprints(second, private.id)
        parent, child = [await outline._document(first.key, UUID(uid)) for uid in fixture["ids"][-2:]]
        assert child.parentDocumentId == parent.id
        cases = [
            ('Welche Inhalte habe ich über "Windrose"?', "summary", [parent, child], ["Solarstrom", "Funknetz"]),
            ("Give me the main points of Windrose", "summary", [parent, child], ["Solarstrom", "Funknetz"]),
            ("Welche Unterseiten hat Windrose?", "structure", [parent, child], [child.title]),
            ("List the chapters of Windrose", "structure", [parent, child], [child.title]),
            ("Welchen Prüfmarker hat Orion?", "fact", [private], ["Bernstein"]),
        ]
        passed = 0
        for q, expected, docs, markers in cases:
            p = model.predict_proba(await vectors(client, [clean(q)]))[0]
            intent = explicit(q) or (await fallback(client, q) if max(p) < threshold else model.classes_[p.argmax()])

            # Only use a literal title from the authorized retrieval paths, never an expected ID.
            def topic(question):
                if intent not in ("summary", "structure"):
                    return None
                names = {
                    title.casefold()
                    for d in found
                    for _, title in [(d.id, d.title), *d._parents]
                    if title and title.casefold() in question.casefold()
                }
                return (names.pop(), intent == "structure") if len(names) == 1 else None

            found = []
            retrieve = outline._retrieve

            async def capture(*args):
                hits, parts = await retrieve(*args)
                found.extend(hits)
                return hits, parts

            with (
                patch.object(outline, "_retrieve", capture),
                patch.object(action, "_overview_topic", topic),
                patch.object(action, "_find_only", return_value=intent == "find"),
            ):
                results = [r async for r in outline.stream_outline(1, q)]
            text, sources = results[-1].text, results[-1].sources
            links = {s["url"] for s in sources} == {origin + d.url for d in docs}
            values = all(marker.casefold() in text.casefold() for marker in markers)
            if expected == "summary":
                values = values and text.startswith("Überblick")
                for doc, marker in zip(docs, markers, strict=True):
                    values = values and any(
                        marker.casefold() in line.casefold() and f"[{i}]" in line and source["url"] == origin + doc.url
                        for line in text.splitlines()
                        for i, source in enumerate(sources, 1)
                    )
            print("Lab", expected, "classified", intent, "links", links, "literal markers", values)
            passed += int(intent == expected and links and values)
        print("End-to-end", passed, "/", len(cases))
        return passed == len(cases)


async def main():
    async with httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False, timeout=120) as client:
        model, threshold, passed = await evaluate(client)
        corpus = lab.CORPUS[:18] + [
            ("Windrose", "Windrose nutzt Solarstrom."),
            ("Standort Windrose", "Standort Windrose verwendet ein Funknetz."),
        ]
        with patch.object(lab, "CORPUS", corpus), lab.lab() as (transport, fixture, _), lab.index_db() as options:
            end_to_end = await smoke(client, model, threshold, transport, fixture, options)
        return passed and end_to_end


if __name__ == "__main__":
    with threadpool_limits(limits=1):
        raise SystemExit(0 if asyncio.run(main()) else 1)
