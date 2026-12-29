"""Synthetic retrieval pilot for TREFFER (field 06). No production input."""

import json
from collections import Counter, defaultdict
from statistics import mean
from uuid import UUID

from niles.actions.outline import keywords

TOPICS = [
    ("Datensicherung", "Die Sicherung läuft täglich um 02:00.", "Wann wird die Kopie erstellt?", "backup schedule"),
    ("Schlüsselverwaltung", "Der Ersatzschlüssel liegt im Tresor.", "Wo lagert der zweite Schlüssel?", "key storage"),
    ("Urlaubsplanung", "Freie Tage werden im Kalender beantragt.", "Wie beantrage ich Ferien?", "vacation request"),
    ("Zeiterfassung", "Die Arbeitsstunden werden am Freitag geprüft.", "Werden Stunden kontrolliert?", "working hours"),
    ("Reisekosten", "Fahrkarten werden monatlich erstattet.", "Wann bekomme ich Fahrtgeld?", "travel reimbursement"),
    ("Besprechungen", "Das Team trifft sich am Montag.", "Wann findet das Treffen statt?", "team meeting"),
    ("Einkauf", "Bestellungen benötigen zwei Freigaben.", "Wer genehmigt eine Bestellung?", "purchase approval"),
    ("Verträge", "Die Kündigungsfrist beträgt drei Monate.", "Wann muss ich kündigen?", "contract termination"),
    ("Onboarding", "Neue Beschäftigte erhalten ein Notebook.", "Was erhalten neue Kollegen?", "new employee equipment"),
    ("Wartung", "Der Server startet sonntags neu.", "Wann erfolgt der Neustart?", "server maintenance"),
]
CORPUS = [(title, text) for title, text, _, _ in TOPICS]
CORPUS += [
    (f"Projekt {i}", f"| Code | Port |\n|---|---|\n| LAB{i} | {8000 + i} |\n\n```\nservice{i} start\n```")
    for i in range(8)
]
CORPUS += [(f"Standort {i}", f"## Netz\n\nZugang über Gateway{i}.") for i in range(6)]
CORPUS += [(f"Nachtrag {i}", f"{TOPICS[i][0]}: Neue Regel ab Januar, frühere Vorgabe entfällt.") for i in range(6)]


def cases():
    for i, (title, text, paraphrase, english) in enumerate(TOPICS):
        yield "exact", title, {i}
        yield "paraphrase", paraphrase, {i}
        yield "cross", english, {i}
        other = (i + 1) % len(TOPICS)
        yield "multi", f"{title} und {TOPICS[other][0]}", {i, other}
        if i < 8:
            yield "exact", text.split()[-1].strip(".") + " " + title, {i}
            yield "code", f"LAB{i} service{i}", {10 + i}
        if i < 6:
            yield "section", f"Gateway{i}", {18 + i}
            yield "revision", f"Nachtrag {title}", {i, 24 + i}
    yield "paraphrase", "Wiederherstellungskopie Uhrzeit", {0}
    yield "paraphrase", "Dienstreise Auslagen", {4}
    for word in (
        "Obst",
        "Satellit",
        "Skigebiet",
        "Segelboot",
        "Piano",
        "Medizin",
        "Pferde",
        "Oliven",
        "Vulkan",
        "Komet",
    ):
        yield "unanswerable", word, set()


async def compare(action, fixture, sql):
    queries = list(cases())
    assert len(queries) == 80
    ids = [UUID(uid) for uid in fixture["ids"]]
    key = fixture["keys"][1]
    docs = [await action._document(key, uid) for uid in ids]
    documents = ["search_document: " + d.title + "\n" + d.text for d in docs]
    questions = ["search_query: " + q for _, q, _ in queries]
    vectors = []
    inputs = documents + questions
    for i in range(0, len(inputs), 8):
        batch = inputs[i : i + 8]
        response = await action.ollama.post(
            "/api/embed",
            json={
                "model": "nomic-embed-text-v2-moe",
                "input": batch,
                "truncate": False,
            },
        )
        result = response.raise_for_status().json()["embeddings"]
        assert len(result) == len(batch) and all(len(v) == 768 for v in result)
        vectors.extend(json.dumps([float(n) for n in v], allow_nan=False) for v in result)
    # COPY only into a temporary table in the disposable lab database.
    rows = "\n".join(f"{i}\t{i < len(docs)}\t{vector}" for i, vector in enumerate(vectors))
    raw = sql(rows)
    rankings = [json.loads(row) for row in raw.splitlines()]
    scores = defaultdict(list)
    empty = 0
    for (group, question, expected), semantic in zip(queries, rankings, strict=True):
        found = await action._candidates(key, keywords(question), None)
        native = [ids.index(uid) for uid in found]
        combined = Counter()
        for ranking in (native, semantic):
            for rank, item in enumerate(ranking, 1):
                combined[item] += 1 / (60 + rank)
        hybrid = [item for item, _ in combined.most_common(5)]
        if group == "unanswerable":
            empty += not native
            continue  # Abstention requires answer evaluation, not raw top-k.
        for name, hits in zip("ABC", (native, semantic, hybrid), strict=True):
            recall = len(expected.intersection(hits[:5])) / len(expected)
            rr = next((1 / r for r, item in enumerate(hits[:5], 1) if item in expected), 0)
            scores[name].append((recall, rr))
            scores[f"{name}/{group}"].append((recall, rr))
            scores[f"{name}/{'EN' if group == 'cross' else 'DE/IDs'}"].append((recall, rr))
    print(f"A: ohne Treffer bei {empty}/10 unbeantwortbaren Fragen")
    for name, values in scores.items():
        rec, mrr = zip(*values, strict=True)
        print(f"{name}: n={len(rec)}, Recall@5={mean(rec):.3f}, MRR@5={mean(mrr):.3f}")
