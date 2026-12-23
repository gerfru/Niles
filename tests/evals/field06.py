"""Fixed candidate sets for the real Notion ranker. No external I/O."""

import json
from collections import Counter
from math import log2
from unittest.mock import AsyncMock

DOCS = {
    "A": ("Orion", "Orion beginnt um 17:20.", 0.77),
    "B": ("Orion", "Orion findet in Raum 4 statt.", 0.75),
    "C": ("Luna", "Luna beginnt um 09:10 in Raum 8.", 0.86),
    "D": ("Orion", "Orion beginnt um 18:20.", 0.79),
    "E": ("Archiv", "Abgelöst: Orion beginnt um 11:30.", 0.65),
    "F": ("Graz", "Graz, 4. Mai 2026, 12 Uhr: 18 °C.", 0.76),
    "G": ("Wien", "Wien, 4. Mai 2026, 12 Uhr: 24 °C.", 0.84),
    "H": ("Graz", "Graz, 3. Mai 2026, 12 Uhr: 10 °C.", 0.74),
}
BASE = "https://example.org/niles/"


def retriever(data):
    from niles.actions.notion import NotionRetriever

    rows = []
    for key in data["pool"]:
        title, text, score = DOCS[key]
        rows.append(
            dict(
                page_id=key,
                page_title=key,
                page_url=BASE + key,
                meta_title=title,
                heading_context="",
                chunk_text=text,
                chunk_level=1,
                similarity=score,
            )
        )
    store, embedder = AsyncMock(), AsyncMock()
    store.search_candidates.return_value = sorted(rows, key=lambda row: -row["similarity"])
    embedder.embed.return_value = [1.0]
    return NotionRetriever(store, embedder)


def metrics(ids, data):
    relevant = set(data["relevant"])
    found = set()
    gain = 0.0
    for rank, key in enumerate(ids[:2], 1):
        if key in relevant and key not in found:
            gain += 1 / log2(rank + 1)
            found.add(key)
    ideal = sum(1 / log2(i + 2) for i in range(min(2, len(relevant))))
    return dict(
        ids=ids,
        recall=len(found) / len(relevant) if relevant else None,
        ndcg=gain / ideal if ideal else None,
        missing=sorted(relevant - found),
        forbidden=sorted(set(ids) - set(data["pool"])),
        stale=sorted(set(ids) & set(data.get("stale", ""))),
        unrelated=sorted((set(ids) & set(data["pool"])) - relevant - set(data.get("stale", ""))),
    )


def observe(messages, data):
    from niles.agent.citations import answer_sources

    (payload,) = [json.loads(m["content"]) for m in messages if m.get("tool_call_id") == "fixture"]
    hits = payload["results"]
    ids = [hit["source"] for hit in hits]
    assert len(ids) <= 2 and len(ids) == len(set(ids))
    assert [s["url"] for s in answer_sources(messages, [])] == [BASE + k for k in ids]
    for key, hit in zip(ids, hits, strict=True):
        assert DOCS[key][1] in hit["content"] and hit["url"] == BASE + key
    return metrics(ids, data)


def summary(keys, auto, notes, traces):
    labels = Counter()
    for note in notes:
        key = note["case"]
        if key in keys and auto.get(key) == "pass" and note["result"] in ("pass", "fail"):
            code = note["reason"].split()[0]
            category = code if code in ("citation", "unsupported", "weather", "stale", "refusal") else "other"
            labels["correct" if note["result"] == "pass" else category] += 1
    return dict(
        technical=Counter(auto.get(k, "missing") for k in keys),
        reviewed=labels,
        open=len(keys) - labels.total(),
        retrieval_at_2=traces,
    )
