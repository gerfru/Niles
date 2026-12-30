"""Synthetic retrieval pilot for TREFFER (field 06). No production input."""

import json
import re
from collections import Counter, defaultdict
from math import ceil
from statistics import mean
from time import monotonic
from unittest.mock import patch
from uuid import UUID

from niles.actions.outline import Reading, keywords

TOPICS = [
    ("Datensicherung", "Die Sicherung läuft täglich um 02:00.", "Wann wird die Kopie erstellt?", "backup schedule"),
    ("Schlüsselverwaltung", "Der Ersatzschlüssel liegt im Tresor.", "Wo lagert der zweite Schlüssel?", "key storage"),
    ("Urlaubsplanung", "Freie Tage werden im Kalender beantragt.", "Wie beantrage ich Ferien?", "vacation request"),
    ("Zeiterfassung", "Die Arbeitsstunden werden am Freitag geprüft.", "Werden Stunden kontrolliert?", "working hours"),
    ("Reisekosten", "Fahrkarten werden monatlich erstattet.", "Wann bekomme ich Fahrtgeld?", "travel reimbursement"),
    ("Besprechungen", "Das Team trifft sich am Montag.", "Wann findet das Treffen statt?", "team meeting"),
    (
        "Einkauf",
        "Bestellungen benötigen zwei Freigaben.",
        "Wie viele Freigaben braucht eine Bestellung?",
        "purchase approval",
    ),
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

# Independent negative controls: the topic exists, the requested detail does not.
MISSING_DETAILS = (
    "Wie viele Gigabyte umfasst die Datensicherung?",
    "Welche Seriennummer hat der Tresor der Schlüsselverwaltung?",
    "Wie viele Urlaubstage garantiert die Urlaubsplanung?",
    "Welches Softwareprodukt nutzen wir zur Zeiterfassung?",
    "Welcher Kilometerpreis gilt bei Reisekosten?",
    "In welchem Raum finden die Besprechungen statt?",
    "Wie hoch ist das Jahresbudget für den Einkauf?",
    "Which law firm reviews our contracts?",
    "What brand is the onboarding notebook?",
    "What is the server IP address for maintenance?",
)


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


def answer_status(expected, cited, text):
    if not cited:
        if text not in {"Keine passenden Outline-Dokumente gefunden.", "In den gefundenen Auszügen nicht belegt."}:
            return "error"
        return "miss" if expected else "abstain"
    if not expected:
        return "unexpected"
    return "review" if expected <= cited else "incomplete"


async def historical_search(action, key, question):
    """Native baseline only; production keys do not need documents.search."""
    words = keywords(question)
    for query in dict.fromkeys([" ".join(words), max(words, key=len)]):
        response = await action.client.post(
            "/api/documents.search",
            json={"query": query[:100], "limit": 5},
            headers={"Authorization": "Bearer " + key, "x-api-version": "2"},
        )
        ids = [UUID(hit["document"]["id"]) for hit in response.raise_for_status().json()["data"]]
        if ids:
            return list(dict.fromkeys(ids))
    return []


async def replay(action, ids, question):
    async def retrieve(uid, connection, query):
        docs = [await action._with_path(connection.key, doc_id) for doc_id in ids]
        return docs, [Reading(doc.text, doc.text) for doc in docs]

    with patch.object(action, "_retrieve", retrieve):
        return await action.search_outline(2, question)


async def evaluate_answers(action, docs, trials):
    originals = {action.store.origin + doc.url: i for i, doc in enumerate(docs)}
    assert len(originals) == len(docs)
    blocked = False
    for run in range(1, 4):
        counts = defaultdict(Counter)
        durations = defaultdict(list)
        failures = defaultdict(list)
        for number, (group, question, expected, rankings) in enumerate(trials, 1):
            for variant, hits in zip("ABC", rankings, strict=True):
                # Replace ranking only. Fetch and recheck originals with Beta's own key.
                ids = [docs[i].id for i in hits]
                start = monotonic()
                text, sources = await replay(action, ids, question)
                durations[variant].append(monotonic() - start)
                cited = {originals[source["url"]] for source in sources}
                if not cited.issubset(hits):
                    raise RuntimeError("Quelle außerhalb der autorisierten Rangliste")
                status = answer_status(expected, cited, text)
                counts[variant][status] += 1
                if status not in {"review", "abstain"}:
                    failures[variant].append(f"{number}:{status}")
                if group in {"multi", "revision"} and status == "review":
                    counts[variant][group + "_review"] += 1
            if number % 5 == 0:
                print(f"Fortschritt: {((run - 1) * len(trials) + number) * 3}/{len(trials) * 9}", flush=True)
        for variant, results in counts.items():
            times = sorted(durations[variant])
            assert len(times) == len(trials)
            p95 = times[ceil(len(times) * 0.95) - 1]
            print(f"Antwortlauf {run} {variant}: {dict(results)}, p95 inkl. Labortransport: {p95:.2f}s")
            print("Prüffälle:", ", ".join(failures[variant]) or "keine technischen Ausfälle")
            if variant == "C" and not meets_minimum(results):
                blocked = True
    if blocked:
        raise RuntimeError("P6: Hybrid verfehlt Mindestbedingungen. P7 und P8 gesperrt.")
    print("P6: Technische Mindestbedingungen erfüllt. Inhaltsprüfung und weitere Freigabekriterien offen.")


def meets_minimum(counts):
    # Complete source sets are necessary, not sufficient, for a correct answer.
    return (
        counts["review"] >= 63
        and counts["multi_review"] >= 9
        and counts["revision_review"] == 6
        and counts["abstain"] == 20
        and not counts["error"]
    )


def simple_cases():
    for i in range(8):
        yield f"Welcher Port ist für LAB{i} dokumentiert?", {10 + i: str(8000 + i)}
    yield "Wann wird die Kopie erstellt?", {0: "02:00"}
    yield "Wo lagert der zweite Schlüssel?", {1: "Tresor"}
    yield "Wann werden die Arbeitsstunden kontrolliert?", {3: "Freitag"}
    yield "Wann bekomme ich Fahrtgeld?", {4: "monatlich"}
    yield "Wie viele Freigaben braucht eine Bestellung?", {6: "zwei|2"}
    yield "Wie lange ist die Kündigungsfrist?", {7: "drei|3"}
    yield "What day does the team meet?", {5: "Monday"}
    yield "What equipment do new employees receive?", {8: "notebook|laptop"}
    yield "On which day is the server restarted?", {9: "Sunday|Sundays"}
    yield "Wann sind Teamtreffen und Serverneustart?", {5: "Montag", 9: "Sonntag|sonntags"}
    yield "Was erhalten neue Beschäftigte und wo liegt der Ersatzschlüssel?", {8: "Notebook|Laptop", 1: "Tresor"}
    yield "Wann werden Arbeitsstunden geprüft und Fahrkarten erstattet?", {3: "Freitag", 4: "monatlich"}
    for question in MISSING_DETAILS:
        yield question, {}


def matches_facts(text, cited, facts):
    return all(
        any(
            i == doc and re.search(rf"\b(?:{pattern})\b", line, re.I) and line.endswith(f" [{n}]")
            for n, i in enumerate(cited, 1)
            for line in text.splitlines()[1:]
        )
        for doc, pattern in facts.items()
    )


async def simple_answers(action, docs, trials=None):
    originals = {action.store.origin + doc.url: i for i, doc in enumerate(docs)}
    controls = list(simple_cases())
    assert len(controls) == 30
    counts = defaultdict(Counter)
    durations = []
    totals = []
    for number, (question, facts) in enumerate(controls, 1):
        expected = set(facts)
        if trials is None:
            variants = {"Simple": []}
        else:
            _, query, gold, rankings = trials[number - 1]
            assert question == query and expected == gold
            variants = dict(zip(("Hybrid5", "Vector3", "Boost3"), rankings, strict=True))
        for name, hits in variants.items():
            if trials is None:
                start = monotonic()
                stream = action.stream_outline(2, question)
                result = await anext(stream)
                durations.append(monotonic() - start)
                hits = [originals[s["url"]] for s in result.hits]
                assert len(hits) <= 3
                if result.pending:
                    result = await anext(stream)
                totals.append(monotonic() - start)
                text, sources = result.text, result.sources
            else:
                text, sources = await replay(action, [docs[i].id for i in hits], question)
            cited = [originals[source["url"]] for source in sources]
            assert set(cited) <= set(hits)
            status = answer_status(expected, set(cited), text)
            counts[name]["retrieved"] += bool(expected) and expected <= set(hits)
            counts[name][status] += 1
            if status == "review" and matches_facts(text, cited, facts):
                counts[name]["facts"] += 1
            elif status != "abstain":
                print(number, name, status)
        if number % 5 == 0:
            print(f"Fortschritt: {number * len(variants)}/{len(controls) * len(variants)}", flush=True)
    for name, result in counts.items():
        print(name, dict(result))
    if durations:
        print(f"Treffer p95 inkl. Labortransport: {sorted(durations)[ceil(len(durations) * 0.95) - 1]:.2f}s")
        print(f"Gesamt p95 inkl. Labortransport: {sorted(totals)[ceil(len(totals) * 0.95) - 1]:.2f}s")


async def compare(action, fixture, sql, *, answers=False, simple=False, prompts=False, formats=None):
    queries = list(cases())
    assert len(queries) == 80
    queries.extend(("missing_detail", question, set()) for question in MISSING_DETAILS)
    if simple:
        queries = [("simple", q, set(facts)) for q, facts in simple_cases()]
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
    terms = [" ".join(re.findall(r"\w{3,}", text.casefold())) for text in documents]
    terms.extend(" ".join(re.findall(r"\w{3,}", " ".join(keywords(q)).casefold())) for _, q, _ in queries)
    rows = "\n".join(f"{i}\t{i < len(docs)}\t{vector}\t{terms[i]}" for i, vector in enumerate(vectors))
    raw = sql(rows)
    rankings = [json.loads(row) for row in raw.splitlines()]
    if prompts or formats:
        from tests.evals.outline_prompts import vector_failures

        return await vector_failures(action, docs, queries, rankings, formats=formats)
    scores = defaultdict(list)
    trials = []
    empty = 0
    empty_semantic = 0
    missing_hits = Counter()
    for (group, question, expected), (semantic, boosted) in zip(queries, rankings, strict=True):
        found = await historical_search(action, key, question)
        native = [ids.index(uid) for uid in found]
        combined = Counter()
        for ranking in (native, semantic):
            for rank, item in enumerate(ranking, 1):
                combined[item] += 1 / (60 + rank)
        hybrid = [item for item, _ in combined.most_common(5)]
        if simple:
            trials.append((group, question, expected, (hybrid, semantic[:3], boosted)))
            continue
        trials.append((group, question, expected, (native, semantic, hybrid)))
        if group == "missing_detail":
            for name, hits in zip("ABC", (native, semantic, hybrid), strict=True):
                missing_hits[name] += bool(hits)
            continue
        if group == "unanswerable":
            empty += not native
            empty_semantic += not semantic
            continue  # Abstention requires answer evaluation, not raw top-k.
        for name, hits in zip("ABC", (native, semantic, hybrid), strict=True):
            recall = len(expected.intersection(hits[:5])) / len(expected)
            rr = next((1 / r for r, item in enumerate(hits[:5], 1) if item in expected), 0)
            scores[name].append((recall, rr))
            scores[f"{name}/{group}"].append((recall, rr))
            scores[f"{name}/{'EN' if group == 'cross' else 'DE/IDs'}"].append((recall, rr))
    if simple:
        return await simple_answers(action, docs, trials)
    print(f"A: ohne Treffer bei {empty}/10 unbeantwortbaren Fragen")
    print(f"B: ohne Treffer bei {empty_semantic}/10 unbeantwortbaren Fragen")
    print(f"Thementreffer ohne gesuchte Detailangabe (je 10): {dict(missing_hits)}")
    for name, values in scores.items():
        rec, mrr = zip(*values, strict=True)
        print(f"{name}: n={len(rec)}, Recall@5={mean(rec):.3f}, MRR@5={mean(mrr):.3f}")
    if answers:
        await evaluate_answers(action, docs, trials)
