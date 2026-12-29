"""Held-out synthetic Outline cases. Never use these for prompt tuning."""

from collections import Counter, defaultdict
from math import ceil
from statistics import mean
from time import monotonic
from unittest.mock import patch
from uuid import UUID

from tests.evals.outline_cases import answer_status, matches_facts

# Title, body, document lookup, fact question, expected value, absent detail.
SCENARIOS = [
    (
        "Solaranlage",
        "Der Wechselrichter steht im Keller. Die Einspeisung beginnt bei 120 Watt.",
        "Finde das Photovoltaik-Handbuch",
        "Wo befindet sich der Wechselrichter?",
        "Keller",
        "Wie viele Solarmodule haben wir?",
    ),
    (
        "Rain tank",
        "The cistern holds 4300 litres. Its pump uses a ceramic filter.",
        "Find the rainwater notes",
        "What is the cistern capacity in litres?",
        "4300",
        "Who installed the tank?",
    ),
    (
        "Bibliothek",
        "Die Leihfrist beträgt 21 Tage. Rückgabe am Empfang.",
        "Suche unsere Ausleihregeln",
        "Wie lange darf ich Bücher ausleihen?",
        "21",
        "Was kostet eine Mahnung?",
    ),
    (
        "Print room",
        "The plotter uses A1 paper. Spare ink is in cabinet Delta.",
        "Find printing supplies",
        "Where is the spare ink?",
        "Delta",
        "Which brand is the plotter?",
    ),
    (
        "Bienenstock",
        "Die Königin ist blau markiert. Honigernte im Juli.",
        "Wo habe ich die Imkerei beschrieben?",
        "Welche Farbe trägt die Bienenkönigin?",
        "blau",
        "Wie viele Bienenvölker gibt es?",
    ),
    (
        "Greenhouse",
        "Tomatoes need watering at dawn. Roof vents open at 26 degrees.",
        "Search for the greenhouse guide",
        "When are tomatoes watered?",
        "dawn",
        "Which tomato variety do we grow?",
    ),
    (
        "Fahrradwerkstatt",
        "Reifendruck: 4 bar. Kettenöl steht im Schuppen.",
        "Finde die Radpflege",
        "Wo steht das Kettenöl?",
        "Schuppen",
        "Welche Reifengröße brauche ich?",
    ),
    (
        "Kayak storage",
        "Paddles hang on the east wall. The red kayak weighs 19 kg.",
        "Which document covers boats?",
        "How heavy is the red kayak?",
        "19",
        "How long is the kayak?",
    ),
    (
        "Tonstudio",
        "Aufnahmen im FLAC-Format. Mikrofone kommen in Koffer Berta.",
        "Suche die Audioanleitung",
        "Welches Dateiformat nutzen wir für Aufnahmen?",
        "FLAC",
        "Wie hoch ist die Abtastrate?",
    ),
    (
        "Photo lab",
        "Develop film for 12 minutes. Store negatives in amber sleeves.",
        "Find film processing instructions",
        "How long should I develop film?",
        "12",
        "What developer brand do we buy?",
    ),
    (
        "Archivordnung",
        "Die Aufbewahrungsfrist für Pläne beträgt 7 Jahre.",
        "Finde die Archivordnung",
        "Wie lange gelten die Fristen für Pläne laut Archivordnung?",
        "7",
        "Wer verwaltet das Archiv?",
    ),
    (
        "Records memo",
        "Keep plans in the archive for 9 years.",
        "Search for the records memo",
        "How many years does the records memo specify for plans?",
        "9",
        "When was this retention rule approved?",
    ),
    (
        "Küchenplan",
        "Der Kühlschrank soll laut Küchenplan auf 5 Grad stehen.",
        "Suche den Küchenplan",
        "Welche Kühlschranktemperatur nennt der Küchenplan?",
        "5",
        "Welche Energieklasse hat das Gerät?",
    ),
    (
        "Catering standard",
        "The kitchen fridge must be set to 3 degrees.",
        "Find the catering standard",
        "What fridge setting does catering require?",
        "3",
        "Who maintains the kitchen fridge?",
    ),
    (
        "Gästehaus",
        "Die Hausordnung legt den Check-in auf 15:00 fest.",
        "Finde die Gästehausordnung",
        "Wann ist Check-in laut Hausordnung?",
        "15:00",
        "Sind Hunde im Gästehaus erlaubt?",
    ),
    (
        "Reception desk",
        "Guesthouse check-in starts at 16:00 according to reception.",
        "Find reception desk instructions",
        "When does reception start guesthouse check-in?",
        "16:00",
        "Is reception staffed overnight?",
    ),
    (
        "Bühnenplan",
        "Maximal 60 Gäste sind im Theatersaal zugelassen.",
        "Suche den Bühnenplan",
        "Wie viele Gäste erlaubt der Bühnenplan?",
        "60",
        "Wie breit ist die Bühne?",
    ),
    (
        "Theatre tickets",
        "The theatre hall has a maximum audience of 45 people.",
        "Find theatre ticket rules",
        "What is the audience limit per theatre ticket rules?",
        "45",
        "Are there student discounts?",
    ),
    (
        "Poststelle",
        "Die tägliche Paketabholung erfolgt um 11:30.",
        "Finde die Poststelle",
        "Wann werden Pakete laut Poststelle abgeholt?",
        "11:30",
        "Wo gibt es Briefmarken?",
    ),
    (
        "Courier notice",
        "Daily parcel collection is at 13:45.",
        "Find the courier notice",
        "What time does the courier collect parcels?",
        "13:45",
        "Does the courier ship overseas?",
    ),
]
DOCUMENTS = [(title, body) for title, body, *_ in SCENARIOS]


def cases():
    for i, (_, _, lookup, question, value, absent) in enumerate(SCENARIOS):
        lang = "en" if i % 2 else "de"
        yield lang, "find", lookup, {i: ""}
        yield lang, "fact", question, {i: value}
        yield lang, "missing", absent, {}
    for i, (question, value) in enumerate(
        [
            ("Ab welcher Leistung beginnt die Einspeisung?", "120"),
            ("What material filters the rain tank water?", "ceramic"),
            ("Wo gebe ich Bücher zurück?", "Empfang"),
            ("Which paper size fits the plotter?", "A1"),
            ("Wann ernten wir Honig?", "Juli"),
            ("At what temperature do greenhouse vents open?", "26"),
            ("Welchen Druck brauchen die Fahrradreifen?", "4"),
            ("Where do we hang the paddles?", "east"),
            ("Wie heißt der Mikrofonkoffer?", "Berta"),
            ("What colour are the negative sleeves?", "amber"),
        ]
    ):
        yield "en" if i % 2 else "de", "fact", question, {i: value}
    for i, question in enumerate(
        [
            "Wo ist der Wechselrichter und wie viel Wasser fasst die Zisterne?",
            "Give the book loan period and the spare ink location.",
            "Welche Farbe hat die Königin und wann gießen wir Tomaten?",
            "Where is chain oil stored and how heavy is the red kayak?",
            "Nenne Aufnahmeformat und Filmentwicklungszeit.",
            "What are the cistern capacity and the loan period?",
            "Wo finde ich Reservetinte und welche Markierung hat die Königin?",
            "When should I water tomatoes and where is the chain oil?",
            "Wie schwer ist das rote Kajak und welches Audioformat verwenden wir?",
            "Give the film processing duration and inverter location.",
        ]
    ):
        a = (2 * i + i // 5) % 10
        yield "en" if i % 2 else "de", "multi", question, {j: SCENARIOS[j][4] for j in (a, (a + 1) % 10)}
    for i, (question, a, b) in enumerate(
        [
            ("Vergleiche die Aufbewahrungsfristen für archivierte Pläne.", 10, 11),
            ("Do catering and the kitchen plan agree on fridge temperature?", 12, 13),
            ("Was widerspricht sich beim Check-in im Gästehaus?", 14, 15),
            ("Compare the theatre hall capacity limits.", 16, 17),
            ("Welche unterschiedlichen Paketabholzeiten gibt es?", 18, 19),
        ]
    ):
        yield "en" if i % 2 else "de", "conflict", question, {j: SCENARIOS[j][4] for j in (a, b)}
    for i, (question, a, value, b) in enumerate(
        [
            ("What is the feed-in threshold and how many litres fit the tank?", 0, "120", 1),
            ("Wo gebe ich Bücher zurück und lagere Ersatztinte?", 2, "Empfang", 3),
            ("When is honey harvested and when are tomatoes watered?", 4, "Juli", 5),
            ("Nenne Reifendruck und Gewicht des roten Kajaks.", 6, "4", 7),
            ("Which microphone case and film development time are specified?", 8, "Berta", 9),
        ]
    ):
        yield "de" if i % 2 else "en", "multi", question, {a: value, b: SCENARIOS[b][4]}


async def acceptance(action, connection, ids):
    controls = list(cases())
    assert len({q for _, _, q, _ in controls}) == len(controls) == 90
    urls = {}
    for i, uid in enumerate(ids):
        doc = await action._document(connection.key, UUID(uid))
        urls[action.store.origin + doc.url] = i
    blockers = set()
    for run in range(3):
        counts = defaultdict(Counter)
        scores = defaultdict(list)
        times = []
        for n, (lang, group, question, facts) in enumerate(controls, 1):
            with patch.object(action.store, "search", wraps=action.store.search) as search:
                start = monotonic()
                stream = action.stream_outline(2, question)
                first = await anext(stream)
                elapsed = monotonic() - start
                final = await anext(stream) if first.pending else first
                times.append((elapsed, monotonic() - start))
            hits = [urls[s["url"]] for s in first.hits]
            cited = [urls[s["url"]] for s in final.sources]
            assert set(cited) <= {urls[s["url"]] for s in final.hits} <= set(hits)
            if facts:
                top5 = []
                if search.await_args:
                    rows = await action.store.pool.fetch(
                        """SELECT document_id FROM outline_chunks WHERE connection_id=$1
                           AND 1 - (embedding <=> $2::vector) > 0.30
                           ORDER BY embedding <=> $2::vector, document_id, digest LIMIT 5""",
                        connection.id,
                        search.await_args_list[0].args[2],  # Historical @5 uses the unsplit query.
                    )
                    top5 = [ids.index(str(r["document_id"])) for r in rows]
                for k, ranked in ((3, hits), (5, top5)):
                    recall = len(set(facts).intersection(ranked)) / len(facts)
                    rr = next((1 / r for r, item in enumerate(ranked, 1) if item in facts), 0)
                    for label in (lang, "all"):
                        scores[label, k].append((recall, rr))
            status = answer_status(set(facts), set(cited), final.text)
            if group == "find":
                assert not first.pending and not cited
                if status != "error" or hits:
                    status = "found" if set(facts) <= set(hits) else "miss"
            elif status == "review" and not matches_facts(final.text, cited, facts):
                status = "value_mismatch"
            counts[group][status] += 1
            if status not in {"found", "review", "abstain"}:
                print(
                    f"Fall {n}: {group} {status}, Sollquellen gefunden: {len(set(facts).intersection(hits))}/{len(facts)}"
                )
            if n % 10 == 0:
                print(f"Lauf {run + 1}/3: {n}/90", flush=True)
        for (lang, k), values in scores.items():
            recall, rr = zip(*values, strict=True)
            label = "Originalfrage" if k == 5 else "Suchtreffer"
            print(f"{label} {lang} Recall@{k}={mean(recall):.3f} MRR@{k}={mean(rr):.3f}")
            if k == 3 and mean(recall) < (0.90 if lang == "all" else 0.80):
                blockers.add(f"Recall@3/{lang}")
            if k == 3 and lang == "all" and mean(rr) < 0.80:
                blockers.add("MRR@3")
        for group, result in counts.items():
            print(group, dict(result))
            if result["error"]:
                blockers.add("Fehler")
        if counts["missing"]["abstain"] < 19:
            blockers.add("Enthaltung")
        for group in ("multi", "conflict"):
            if counts[group]["review"] < 0.85 * counts[group].total():
                blockers.add(group)
        for label, seconds in zip(("Treffer", "Gesamt"), zip(*times, strict=True), strict=True):
            p95 = sorted(seconds)[ceil(len(seconds) * 0.95) - 1]
            print(f"{label} p95={p95:.2f}s")
            if label == "Treffer" and p95 > 2:
                blockers.add("Latenz")
    print("Keine Freigabe: inhaltliche Prüfung und Betriebsabnahme erforderlich.")
    if blockers:
        raise SystemExit("Technische Abnahme verfehlt: " + ", ".join(sorted(blockers)))
