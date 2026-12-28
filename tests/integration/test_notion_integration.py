"""Integration tests for NotionRetriever (pgvector + Ollama)."""

from unittest.mock import AsyncMock

import asyncpg
import pytest
import pytest_asyncio

from niles.actions.notion import NotionRetriever
from niles.notion_store import NotionStore
from niles.sync.notion_embeddings import NotionEmbeddingPipeline
from niles.sync.ollama_embedder import OllamaEmbedder

from .conftest import OLLAMA_BASE_URL, SingleConnectionPool

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="session")]


@pytest_asyncio.fixture(loop_scope="session")
async def embedder(ollama_available):
    """OllamaEmbedder connected to real Ollama."""
    ollama_url = OLLAMA_BASE_URL.removesuffix("/v1")
    emb = OllamaEmbedder(ollama_base_url=ollama_url)
    yield emb
    await emb.close()


class TestNotionStore:
    async def test_version_and_vector_lifecycle(self, pool_in_tx, db_conn):
        await db_conn.execute("SET LOCAL enable_indexscan = OFF")
        store = NotionStore(pool_in_tx)
        page_id = "store-lifecycle"
        vector = [1.0] + [0.0] * 767
        await store.upsert_page(page_id, "Manual", None, "page", "First", "one", "/manual", None)
        assert (await store.page_version(page_id))["content_md5"] == "one"
        version = next(row["synced_at"] for row in await store.pending_pages(200) if row["id"] == page_id)
        rows = [(1, 0, "First", vector, "Manual", "# Setup")]
        assert await store.replace_embeddings(page_id, version, rows)
        await store.update_last_edited(page_id, None, "/new")
        assert page_id not in {row["id"] for row in await store.pending_pages(200)}
        matches = await store.search_candidates(vector, 0.9, 5)
        assert [(r["chunk_text"], r["heading_context"], r["page_url"]) for r in matches if r["page_id"] == page_id] == [
            ("First", "# Setup", "/new")
        ]
        assert not await store.search_candidates(vector, 1.0, 5)
        await store.upsert_page(page_id, "Manual", None, "page", "Second", "two", "/manual", None)
        newer = next(row["synced_at"] for row in await store.pending_pages(200) if row["id"] == page_id)
        assert not await store.replace_embeddings(page_id, version, [])
        with pytest.raises(asyncpg.UniqueViolationError):
            await store.replace_embeddings(page_id, newer, rows * 2)
        assert any(r["page_id"] == page_id for r in await store.search_candidates(vector, 0.9, 5))
        assert await store.replace_embeddings(page_id, newer, rows)
        await store.delete_pages([page_id])
        assert not await db_conn.fetchval("SELECT COUNT(*) FROM notion_embeddings WHERE page_id = $1", page_id)
        assert not any(r["page_id"] == page_id for r in await store.search_candidates(vector, 0.9, 5))

    async def test_rebuild_renamed_path_and_clear_unusable_content(self, pool_in_tx, db_conn):
        await db_conn.execute("DELETE FROM notion_pages")
        store = NotionStore(pool_in_tx)
        await store.upsert_page("root", "Old", None, "page", "", "", "/", None)
        await store.upsert_page("child", "Guide", "root", "page", "a" * 1400, "one", "/child", None)
        embedder = AsyncMock()
        embedder.embed.return_value = [1.0] + [0.0] * 767
        pipeline = NotionEmbeddingPipeline(store, embedder)
        assert (await pipeline.embed_pending())["chunks_created"] == 3
        await store.upsert_page("root", "New", None, "page", "", "", "/", None, path_changed=True)
        assert [r["id"] for r in await store.pending_pages(10)] == ["child"]
        await pipeline.force_reembed()
        assert (await pipeline.embed_pending(all_batches=True))["chunks_created"] == 3
        assert await db_conn.fetchval("SELECT bool_and(page_title = 'New > Guide') FROM notion_embeddings")
        await store.upsert_page("child", "Guide", "root", "page", "", "", "/child", None)
        assert not await db_conn.fetchval("SELECT COUNT(*) FROM notion_embeddings")
        assert await store.pending_count() == 0
        await store.upsert_page("child", "Guide", "root", "page", "!!!", "two", "/child", None)
        assert (await pipeline.embed_pending())["pages_embedded"] == 1
        assert (await pipeline.embed_pending())["pages_embedded"] == 0


class TestOllamaEmbedder:
    async def test_embed_returns_vector(self, embedder):
        result = await embedder.embed("This is a test sentence")
        assert result is not None
        assert isinstance(result, list)
        assert len(result) == 768

    async def test_embed_with_query_prefix(self, embedder):
        result = await embedder.embed("test query", prefix="search_query: ")
        assert result is not None
        assert len(result) == 768

    async def test_embed_with_document_prefix(self, embedder):
        result = await embedder.embed("document text", prefix="search_document: ")
        assert result is not None
        assert len(result) == 768


class TestNotionRetriever:
    async def test_search_empty_db(self, pool_in_tx, embedder):
        retriever = NotionRetriever(NotionStore(pool_in_tx), embedder)
        results = await retriever.search("test query")
        assert results == []

    async def test_search_with_seeded_data(self, db_conn, embedder):
        # Uses db_conn directly (not pool_in_tx) because we construct a
        # SingleConnectionPool inline for the NotionRetriever — both the
        # seeding INSERTs and the search query run on the same connection
        # within the same rolled-back transaction.

        # Force sequential scan — pgvector's HNSW index uses approximate
        # nearest-neighbor search and may miss rows inserted within an
        # uncommitted transaction (the index graph still contains deleted
        # nodes and the new node may be unreachable via graph traversal).
        await db_conn.execute("SET LOCAL enable_indexscan = OFF")

        # Clear existing data so production embeddings don't drown out
        # the test document.  The outer transaction rolls this back.
        await db_conn.execute("DELETE FROM notion_embeddings")
        await db_conn.execute("DELETE FROM notion_pages")

        unique_text = "Xylophon-Reparaturanleitung für linkshändige Astronauten"
        page_title = "IntegTest Xylophon Handbuch"

        # Seed a Notion page
        await db_conn.execute(
            """
            INSERT INTO notion_pages (id, title, content_text, content_md5, url,
                                      synced_at, embedded_at)
            VALUES ('test-page-integ', $1, $2,
                    'abc123', 'https://notion.so/test', NOW(), NOW())
            """,
            page_title,
            unique_text,
        )
        # Generate real embedding for the document
        doc_embedding = await embedder.embed(
            unique_text,
            prefix="search_document: ",
        )
        assert doc_embedding is not None
        assert len(doc_embedding) == 768

        await db_conn.execute(
            """
            INSERT INTO notion_embeddings (page_id, chunk_index, chunk_text, embedding)
            VALUES ('test-page-integ', 0, $1, $2::vector)
            """,
            unique_text,
            str(doc_embedding),
        )

        # Search with a query that should match our unique document
        pool = SingleConnectionPool(db_conn)
        retriever = NotionRetriever(NotionStore(pool), embedder, similarity_threshold=0.0)
        results = await retriever.search("Xylophon Reparatur Astronauten")
        # Our unique document must appear in the results
        titles = [r["page_title"] for r in results]
        assert page_title in titles, f"Expected '{page_title}' in results, got: {titles}"
        match = next(r for r in results if r["page_title"] == page_title)
        assert match["similarity"] > 0.1


@pytest.mark.parametrize("case", ["orion", "luna", "atlas"])
async def test_s6_p10_rank(case, pool_in_tx, db_conn):
    """Fixed German corpus, real retriever, no remote Notion connection."""
    from urllib.parse import urlsplit

    if urlsplit(OLLAMA_BASE_URL).hostname not in {"127.0.0.1", "::1", "localhost"}:
        pytest.skip("Only local embeddings")
    if not db_conn.is_in_transaction() or await db_conn.fetchval("SELECT current_database()") != "niles_eval":
        pytest.skip("Needs disposable niles_eval with rollback")
    if await db_conn.fetchval("SELECT EXISTS(SELECT 1 FROM notion_pages UNION ALL SELECT 1 FROM notion_embeddings)"):
        pytest.skip("Needs empty test corpus")
    embedder = OllamaEmbedder(ollama_base_url=OLLAMA_BASE_URL.removesuffix("/v1"))
    try:
        await _rank_s6(case, pool_in_tx, db_conn, embedder)
    finally:
        await embedder.close()


async def _rank_s6(case, pool_in_tx, db_conn, embedder):
    corpus = {
        "orion": ("Projekt Orion beginnt um 17:20 Uhr im Raum Jade.", "Wann beginnt das Projekt Orion?"),
        "luna": ("Projekt Luna beginnt um 09:10 Uhr im Raum Rot.", "In welchem Raum startet Projekt Luna?"),
        "atlas": (
            "Die Rückgabe des Schlüssels für Atlas ist am Freitag.",
            "Wann ist der Atlas-Schlüssel zurückzugeben?",
        ),
    }
    await db_conn.execute("SET LOCAL enable_indexscan = OFF")
    store = NotionStore(pool_in_tx)
    for key, (body, _) in corpus.items():
        vec = await embedder.embed(body, prefix="search_document: ")
        assert vec and len(vec) == 768
        await store.upsert_page(key, key, None, "page", body, key, f"/{key}", None)
        version = (await store.pending_pages(1))[0]["synced_at"]
        assert await store.replace_embeddings(key, version, [(1, 0, body, vec, key, "")])
    retriever = NotionRetriever(store, embedder)
    query = corpus[case][1]
    hits = await retriever.search(query)
    assert hits and hits[0]["page_title"] == case
    await store.delete_pages([case])
    assert all(r["page_title"] != case for r in await retriever.search(query))
    control = next(k for k in corpus if k != case)
    assert any(r["page_title"] == control for r in await retriever.search(corpus[control][1]))
