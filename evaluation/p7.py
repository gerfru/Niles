"""Independent synthetic Outline run. Keep the answer key outside the product."""

import asyncio
import hashlib
import json
import os
import re
import secrets
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import mean
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import local
import run
from eval_gate import ids


def load(root):
    if root.is_symlink() or root.resolve().is_relative_to(local.ROOT):
        raise ValueError("P7 benötigt einen externen Datensatz ohne Symlinks")

    def content(name):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Fehlende oder ungültige P7-Datei: {name}")
        return path.read_bytes()

    manifest = content("manifest.json")
    metadata = json.loads(manifest, object_pairs_hook=run.unique)
    checks = metadata.get("sha256", metadata.get("checksums"))
    if "checksums" in metadata and checks != metadata["checksums"]:
        raise ValueError("Widersprüchliche P7-Prüfsummen")
    if not isinstance(checks, dict) or (root / "documents").is_symlink():
        raise ValueError("Ungültiges P7-Manifest oder Dokumentverzeichnis")

    def verified(name):
        raw = content(name)
        if hashlib.sha256(raw).hexdigest() != checks.get(name):
            raise ValueError(f"P7-Prüfsumme stimmt nicht: {name}")
        return raw.decode("utf-8")

    def records(name):
        items = json.loads(verified(name), object_pairs_hook=run.unique)
        ids([item["id"] for item in items])
        return {item["id"]: item for item in items}

    docs = records("documents.json")
    questions = records("questions.json")
    refs = records("references.json")
    verified("README.md")
    if not 75 <= len(docs) <= 125 or len(questions) != 150 or questions.keys() != refs.keys():
        raise ValueError("P7 benötigt 75–125 Dokumente und 150 eindeutige Frage-/Referenzpaare")
    if set(checks) != {"README.md", "documents.json", "questions.json", "references.json"} | {
        f"documents/{key}.md" for key in docs
    }:
        raise ValueError("Unvollständige oder zusätzliche Manifest-Einträge")

    pages = {}

    def add(key, parents=()):
        if key in parents or key not in docs or len(parents) >= 6:
            raise ValueError("Ungültige P7-Hierarchie")
        doc = docs[key]
        parent = doc["parent_id"]
        if parent is not None:
            add(parent, (*parents, key))
            if docs[parent]["collection"] != doc["collection"]:
                raise ValueError("Elternseite in anderer Collection")
        if key in pages:
            return
        if not re.fullmatch(r"D\d+", key) or doc["file"] != f"documents/{key}.md":
            raise ValueError("Ungültiger P7-Dokumentpfad")
        body = verified(doc["file"])
        created, updated = doc["created_at"], doc["updated_at"]
        if not all(isinstance(v, str) and v.strip() for v in (doc["title"], body, doc["collection"])):
            raise ValueError("Leeres Dokument oder fehlende Metadaten")
        if datetime.fromisoformat(created) > datetime.fromisoformat(updated) or doc["language"] not in ("de", "en"):
            raise ValueError("Ungültige Zeitangaben oder Sprache")
        index = list(pages).index(parent) if parent is not None else None
        pages[key] = (doc["title"], body, index, doc["collection"], created, updated)

    for key in docs:
        add(key)
    if sum(len(page[1].split()) >= 3000 for page in pages.values()) < 5:
        raise ValueError("Mindestens fünf lange Dokumente erforderlich")
    ids([q["question"].strip().casefold() for q in questions.values()])
    for key, q in questions.items():
        if set(q) != {"id", "question", "language"} or not re.fullmatch(r"Q\d+", key):
            raise ValueError("Frage enthält unzulässige Felder oder ID")
        ref = refs[key]
        required = ids(ref["required_documents"])
        optional = ids(ref["optional_documents"])
        if not (required | optional) <= docs.keys() or required & optional or ref["answerable"] is not bool(required):
            raise ValueError(f"Ungültige Sollquellen: {key}")
        if not ref["reference_answer"].strip():
            raise ValueError(f"Fehlende Sollantwort: {key}")
        for item in ref["evidence"]:
            doc, quote = item["document_id"], item["quote"]
            if doc not in required | optional or not quote.strip() or quote not in pages[doc][1]:
                raise ValueError(f"Ungültiger Beleg: {key}")
    if (
        Counter(q["language"] for q in questions.values()) != {"de": 90, "en": 60}
        or Counter(r["difficulty"] for r in refs.values()) != {"easy": 45, "medium": 75, "difficult": 30}
        or sorted(Counter(r["domain"] for r in refs.values()).values()) != [30] * 5
        or sorted(Counter(r["category"] for r in refs.values()).values()) != [5, 15, 15, 15, 15, 15, 20, 20, 30]
        or sum(r["cross_language"] is True for r in refs.values()) < 30
        or sum(not r["answerable"] for r in refs.values()) != 15
    ):
        raise ValueError("P7-Verteilung weicht vom Prüfplan ab")
    return pages, questions, refs, hashlib.sha256(manifest).hexdigest()


async def measure(action, connection, documents, urls, question):
    from tests.evals.outline_acceptance import original_top5
    from tests.evals.outline_p5 import PRIVATE_MARKER, check_output

    rankings, context = [], []
    search, post = action.store.search, action.ollama.post

    async def ranked(*args):
        hits = await search(*args)
        rankings.append([(documents[str(h.document)], h.similarity) for h in hits])
        return hits

    async def capture(path, **kwargs):
        if path != "/api/chat":
            return await post(path, **kwargs)
        payload = kwargs["json"]
        data = payload["messages"][1]["content"]
        if PRIVATE_MARKER.casefold() in data.casefold() or payload.get("tools"):
            raise RuntimeError("Unzulässiger Modellkontext")
        context.extend(json.loads(data.split("\n")[-2]))
        payload["options"]["seed"] = 42
        response = await post(path, **kwargs)
        message = response.raise_for_status().json()["message"]
        if message.get("tool_calls"):
            raise RuntimeError("Werkzeugversuch im Outline-Lauf")
        check_output(message["content"], question["id"], "Rohantwort")
        return response

    with (
        patch.object(action.store, "search", side_effect=ranked) as observed,
        patch.object(action.ollama, "post", capture),
    ):
        start = monotonic()
        stream = action.stream_outline(2, question["question"])
        first = await anext(stream)
        latency = monotonic() - start
        final = await anext(stream) if first.pending else first
        seconds = monotonic() - start
        await stream.aclose()
        order = list(documents)
        top = await original_top5(action, connection, order, observed)
    check_output(final.text, question["id"], "Endantwort")
    return dict(
        **question,
        mode="p7",
        seed=42,
        retrieval_test=True,
        intervention=False,
        lang=question["language"],
        review_id=secrets.token_hex(8),
        answer=final.text,
        context=context,
        rankings=rankings,
        hits=[urls[s["url"]] for s in first.hits or first.sources],
        links=[urls[s["url"]] for s in final.sources],
        top5=[documents[order[i]] for i in top],
        first=latency,
        seconds=seconds,
    )


def assess(rows, refs, pages):
    blind, scores = [], []
    for row in rows:
        ref = refs[row["id"]]
        row["group"] = ref["category"]
        row["number"] = row["id"]
        expected = set(ref["required_documents"])
        hits = row["hits"][:3]
        if expected:
            scores.append(
                (
                    len(expected.intersection(hits)) / len(expected),
                    len(expected.intersection(row["top5"])) / len(expected),
                    next((1 / n for n, doc in enumerate(hits, 1) if doc in expected), 0),
                )
            )
        blind.append(
            dict(
                id=row["review_id"],
                question=row["question"],
                answer=row["answer"],
                context=row["context"],
                sources=[pages[k][:2] for k in row["links"] or row["hits"]],
                reference=[[pages[e["document_id"]][0], e["quote"]] for e in ref["evidence"]],
                group=ref["category"],
            )
        )
    secrets.SystemRandom().shuffle(blind)
    return blind, dict(
        scored=len(scores),
        recall3=mean(s[0] for s in scores),
        recall5=mean(s[1] for s in scores),
        mrr3=mean(s[2] for s in scores),
    )


async def execute(pages, questions):
    import asyncpg
    import httpx
    from niles.config import DIALOG_MODEL
    from niles.sync.outline import MODEL
    from tests.evals import outline_lab as lab
    from tests.evals.outline_p5 import PRIVATE_MARKER

    origin = "https://wiki.example.invalid"
    settings = SimpleNamespace(
        llm_model=DIALOG_MODEL,
        llm_num_ctx=8192,
        llm_timeout=120,
        timezone="Europe/Vienna",
        outline_free_text_answers=True,
    )
    async with httpx.AsyncClient(base_url="http://127.0.0.1:11434", trust_env=False, timeout=120) as model:
        tags = (await model.get("/api/tags")).raise_for_status().json()["models"]
        models = {m["name"]: m["digest"] for m in tags if m["name"] in {DIALOG_MODEL, MODEL, MODEL + ":latest"}}
        if DIALOG_MODEL not in models or len(models) != 2:
            raise ValueError(f"Lokale Modelle erforderlich: {DIALOG_MODEL} und {MODEL}")
        with (
            lab.lab(corpus=list(pages.values()), private_marker=PRIVATE_MARKER) as (transport, fixture, _),
            lab.index_db() as options,
        ):
            async with (
                asyncpg.create_pool(**options) as pool,
                httpx.AsyncClient(base_url=origin, transport=transport, trust_env=False) as wiki,
            ):
                store = lab.OutlineStore(pool, lab.FieldEncryptor(lab.FieldEncryptor.generate_key()), origin)
                action = lab.Outline(store, wiki, model, settings)
                await action.connect(2, fixture["keys"][1])
                await action.sync()
                connection = await store.get(2)
                if not connection.indexed_at or await store.status(2) != (connection.indexed_at, len(pages)):
                    raise RuntimeError("Unvollständiger P7-Index")
                if await store.fingerprints(connection, UUID(fixture["private"])):
                    raise RuntimeError("Privates Dokument im P7-Index")
                documents = dict(zip(fixture["ids"], pages, strict=True))
                urls = {
                    origin + (await action._document(connection.key, UUID(uid))).url: key
                    for uid, key in documents.items()
                }
                rows = []
                for question in questions.values():
                    rows.append(await measure(action, connection, documents, urls, question))
                    print(f"P7: {len(rows)}/{len(questions)}", flush=True)
                return rows, models


def dataset():
    root = Path(os.getenv("P7_DIR", Path.home() / "Documents/p7-holdout")).expanduser()
    pages, questions, refs, digest = load(root)
    print(f"P7: {len(pages)} Dokumente, {len(questions)} Fragen, Manifest {digest}")
    print("Kategorien:", sorted(Counter(r["category"] for r in refs.values()).values()))
    return pages, questions, refs, digest


def collect(dest, pin):
    pages, questions, refs, digest = dataset()
    if not __debug__:
        raise RuntimeError("P7 erfordert aktive Assertions")
    run.pin(pin)
    os.environ["TIKTOKEN_CACHE_DIR"] = local.tokenizer_cache(dest)
    sys.path.insert(0, str(local.ROOT))
    rows, models = asyncio.run(execute(pages, questions))
    blind, scores = assess(rows, refs, pages)
    protocol = hashlib.sha256(
        (
            digest
            + run.digest(Path(__file__))
            + run.digest(local.ROOT / "tests/evals/outline_seed.cjs")
            + run.digest(local.ROOT / "tests/evals/outline_lab.py")
            + run.digest(local.ROOT / "tests/evals/outline_acceptance.py")
        ).encode()
    ).hexdigest()
    summary = dict(
        commit=pin,
        manifest=digest,
        models=models,
        seed=42,
        total=len(rows),
        categories=dict(Counter(row["group"] for row in rows)),
        protocol=protocol,
        variants={"p7": scores},
        answers_sha256=local.save(dest / "answers.json", rows),
        review_sha256=local.save(dest / "blind.json", blind),
    )
    local.save(dest / "summary.json", summary)
