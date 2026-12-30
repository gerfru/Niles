"""Local wiki diagnostic. Observe real requests; expected IDs never enter retrieval."""

import asyncio
import json
import re
import sys
from collections import Counter
from math import ceil
from statistics import mean
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import asyncpg
import httpx

from niles.actions import outline
from niles.sync.outline import restore_splits
from niles.tokens import fit_excerpts
from tests.evals import outline_lab as lab
from tests.evals.outline_cases import matches_facts
from tests.evals.outline_wiki_cases import DEV, PROJECTS, wiki


def original_reading(chunks, digests):
    restore_splits(chunks, digests)
    if not all(key in chunks for key in digests):
        return None
    return outline.Reading("\n\n".join(chunks[key] for key in digests), "")


def original_budget(docs, readings, budget):
    return fit_excerpts([r.matches for r in readings], budget)


async def compare(transport, fixture, options, pages, cases, *, formats=None):
    origin = "https://wiki.example.invalid"
    settings = SimpleNamespace(
        llm_model="qwen3:8b",
        llm_timeout=120,
        llm_num_ctx=8192,
        timezone="Europe/Vienna",
        outline_free_text_answers=False,
    )
    async with (
        asyncpg.create_pool(**options) as pool,
        httpx.AsyncClient(base_url=origin, transport=transport) as api,
        httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False, timeout=120) as model,
    ):
        store = lab.OutlineStore(pool, lab.FieldEncryptor(lab.FieldEncryptor.generate_key()), origin)
        action = lab.Outline(store, api, model, settings)
        await action.connect(2, fixture["keys"][1])
        await action.sync()
        connection = await store.get(2)
        assert connection.indexed_at and not await store.fingerprints(connection, UUID(fixture["private"]))
        ids = {UUID(uid): i for i, uid in enumerate(fixture["ids"])}
        urls = {}
        read = action._document

        async def observe(key, uid):
            doc = await read(key, uid)
            urls[origin + doc.url] = ids[doc.id]
            return doc

        assert len({question for _, question, _ in cases}) == len(cases)
        with patch.object(action, "_document", observe):
            if "--prompts" in sys.argv or formats:
                from tests.evals.outline_prompts import wiki_failures

                return await wiki_failures(action, urls, pages, cases, formats=formats)
            with (
                patch.object(outline, "_reading", original_reading),
                patch.object(outline, "_fit_readings", original_budget),
            ):
                print("A: Treffer in Rangfolge")
                await evaluate(action, urls, pages, cases)
            print("B: Dokumentkontext")
            await evaluate(action, urls, pages, cases)


async def evaluate(action, urls, pages, cases):
    model = action.ollama
    scores = Counter()
    recalls, first, total = [], [], []
    for n, (group, question, facts) in enumerate(cases, 1):
        with patch.object(model, "post", wraps=model.post) as post:
            start = monotonic()
            stream = action.stream_outline(2, question)
            initial = await anext(stream)
            first.append(monotonic() - start)
            final = await anext(stream) if initial.pending else initial
            total.append(monotonic() - start)
            await stream.aclose()
        chats = [call.kwargs["json"] for call in post.await_args_list if call.args[0] == "/api/chat"]
        assert len(chats) <= 1 and "Bernstein" not in final.text
        assert not initial.pending or initial.hits == final.hits
        evidence = []
        if chats:
            message = chats[0]["messages"][1]["content"]
            assert "Bernstein" not in message
            evidence = json.loads(message.split("\n")[-2])
            scores["calls"] += 1
        hits = [urls[s["url"]] for s in initial.hits]
        cited = [urls[s["url"]] for s in final.sources]
        present = False
        if group in {"structure", "find"}:
            assert not chats
            passed = facts.keys() <= set(cited if group == "structure" else hits)
        elif not facts:
            passed = not cited and final.text in {
                "Keine passenden Outline-Dokumente gefunden.",
                "In den gefundenen Auszügen nicht belegt.",
            }
        else:
            recalls.append(len(facts.keys() & set(hits[:3])) / len(facts))
            present = all(
                any(
                    e["title"].split(" / ")[-1] == pages[i][0] and re.search(rf"\b{value}\b", e["text"], re.I)
                    for e in evidence
                )
                for i, value in facts.items()
            )
            scores["context"] += present
            passed = matches_facts(final.text, cited, facts)
        scores["passed"] += passed
        reason = "OK" if passed else "Treffer" if not facts.keys() <= set(hits + cited) else "Antwort"
        if facts and group not in {"structure", "find"} and reason == "Antwort" and not present:
            reason = "Kontext"
        print(f"{n:03} {group}: {reason}")
    p95 = ceil(len(cases) * 0.95) - 1
    print(
        f"Wert+Quelle/Navigation/Enthaltung {scores['passed']}/{len(cases)}, "
        f"Recall@3 {mean(recalls):.3f}, Kontext {scores['context']}/{len(recalls)}, "
        f"Chat {scores['calls']}, p95 Treffer {sorted(first)[p95]:.2f}s, Ende {sorted(total)[p95]:.2f}s"
    )


if __name__ == "__main__":
    pages = wiki(PROJECTS)
    with patch.object(lab, "CORPUS", pages), lab.lab() as (transport, fixture, _), lab.index_db() as options:
        asyncio.run(compare(transport, fixture, options, pages, DEV))
