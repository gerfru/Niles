# SPDX-License-Identifier: AGPL-3.0-only
"""Notion pages and embeddings data access."""

import logging
from datetime import datetime

import asyncpg

logger = logging.getLogger(__name__)

EmbeddingRow = tuple[int, int, str, list[float], str, str]


class NotionStore:
    """Persist Notion pages and embeddings and retrieve vector search candidates."""

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def page_objects(self) -> dict[str, str]:
        rows = await self.pool.fetch("SELECT id, object_type FROM notion_pages")
        return {row["id"]: row["object_type"] for row in rows}

    async def page_version(self, page_id: str) -> dict | None:
        row = await self.pool.fetchrow(
            "SELECT last_edited, content_md5, title, parent_id, url FROM notion_pages WHERE id = $1", page_id
        )
        return dict(row) if row else None

    async def update_last_edited(self, page_id: str, last_edited: datetime | None, url: str | None = None) -> None:
        """Keep synced_at unchanged so an unchanged page is not re-embedded."""
        await self.pool.execute(
            "UPDATE notion_pages SET last_edited = $2, url = COALESCE($3, url) WHERE id = $1", page_id, last_edited, url
        )

    @staticmethod
    async def _invalidate_descendants(conn: asyncpg.Connection, page_ids: list[str]) -> None:
        # UNION also terminates if a partial hierarchy temporarily contains a cycle.
        await conn.execute(
            """
            WITH RECURSIVE descendants(id) AS (
                SELECT id FROM notion_pages WHERE parent_id = ANY($1::text[])
                UNION
                SELECT p.id FROM notion_pages p JOIN descendants d ON p.parent_id = d.id
            )
            UPDATE notion_pages SET embedded_at = NULL, synced_at = clock_timestamp()
            WHERE id IN (SELECT id FROM descendants) AND content_text != ''
            """,
            page_ids,
        )

    async def delete_pages(self, page_ids: list[str]) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM notion_pages WHERE id = ANY($1::text[])", page_ids)
            await self._invalidate_descendants(conn, page_ids)

    async def upsert_page(
        self,
        page_id: str,
        title: str,
        parent_id: str | None,
        object_type: str,
        content: str,
        content_md5: str,
        url: str,
        last_edited: datetime | None,
        *,
        path_changed: bool = True,
    ) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO notion_pages (id, title, parent_id, object_type,
                                          content_text, content_md5, url,
                                          last_edited, synced_at, embedded_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, clock_timestamp(), NULL)
                ON CONFLICT (id) DO UPDATE SET
                    title = $2, parent_id = $3, object_type = $4,
                    content_text = $5, content_md5 = $6, url = $7,
                    last_edited = $8, synced_at = clock_timestamp(), embedded_at = NULL
                """,
                page_id,
                title,
                parent_id,
                object_type,
                content,
                content_md5,
                url,
                last_edited,
            )
            if not content.strip():
                await conn.execute("DELETE FROM notion_embeddings WHERE page_id = $1", page_id)
            if path_changed:
                await self._invalidate_descendants(conn, [page_id])

    async def reset_embedded_at(self) -> int:
        result = await self.pool.execute(
            "UPDATE notion_pages SET embedded_at = NULL WHERE embedded_at IS NOT NULL AND content_text != ''"
        )
        return int(result.split()[-1])

    async def page_hierarchy(self) -> list[dict]:
        rows = await self.pool.fetch("SELECT id, title, parent_id FROM notion_pages WHERE title != ''")
        return [dict(row) for row in rows]

    async def pending_pages(self, limit: int, after_id: str | None = None) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, title, content_text, synced_at
            FROM notion_pages
            WHERE content_text != ''
              AND (embedded_at IS NULL OR embedded_at < synced_at)
              AND ($2::text IS NULL OR id > $2)
            ORDER BY CASE WHEN $2 IS NULL THEN synced_at END DESC, id
            LIMIT $1
            """,
            limit,
            after_id,
        )
        return [dict(row) for row in rows]

    async def pending_count(self) -> int:
        return int(
            await self.pool.fetchval("""
            SELECT COUNT(*) FROM notion_pages
            WHERE content_text != ''
              AND (embedded_at IS NULL OR embedded_at < synced_at)
        """)
        )

    async def replace_embeddings(self, page_id: str, synced_at: datetime, rows: list[EmbeddingRow]) -> bool:
        """Lock and finish only the page version used to generate these vectors."""
        async with self.pool.acquire() as conn, conn.transaction():
            updated = await conn.fetchval(
                """
                UPDATE notion_pages SET embedded_at = clock_timestamp()
                WHERE id = $1 AND synced_at = $2 AND (embedded_at IS NULL OR embedded_at < synced_at)
                RETURNING id
                """,
                page_id,
                synced_at,
            )
            if updated is None:
                return False
            await conn.execute("DELETE FROM notion_embeddings WHERE page_id = $1", page_id)
            if rows:
                await conn.executemany(
                    """
                    INSERT INTO notion_embeddings
                        (page_id, chunk_level, chunk_index, chunk_text, embedding, page_title, heading_context)
                    VALUES ($1, $2, $3, $4, $5::vector, $6, $7)
                    """,
                    [(page_id, lvl, idx, text, str(vec), title, ctx) for lvl, idx, text, vec, title, ctx in rows],
                )
            return True

    async def clear_page_embeddings(self, page_id: str) -> None:
        await self.pool.execute("DELETE FROM notion_embeddings WHERE page_id = $1", page_id)

    async def upsert_embedding(
        self,
        page_id: str,
        level: int,
        index: int,
        chunk_text: str,
        embedding: list[float],
        page_title: str,
        heading_context: str,
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO notion_embeddings
                (page_id, chunk_level, chunk_index, chunk_text, embedding, page_title, heading_context)
            VALUES ($1, $2, $3, $4, $5::vector, $6, $7)
            ON CONFLICT (page_id, chunk_level, chunk_index)
            DO UPDATE SET
                chunk_text = EXCLUDED.chunk_text,
                embedding = EXCLUDED.embedding,
                page_title = EXCLUDED.page_title,
                heading_context = EXCLUDED.heading_context,
                created_at = NOW()
            """,
            page_id,
            level,
            index,
            chunk_text,
            str(embedding),
            page_title,
            heading_context,
        )

    async def mark_embedded(self, page_id: str) -> None:
        await self.pool.execute("UPDATE notion_pages SET embedded_at = NOW() WHERE id = $1", page_id)

    async def search_candidates(self, embedding: list[float], threshold: float, limit: int) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT e.chunk_text, e.chunk_index, e.chunk_level, e.page_id,
                   e.page_title AS meta_title, e.heading_context,
                   p.title AS page_title, p.url AS page_url,
                   1 - (e.embedding <=> $1::vector) AS similarity
            FROM notion_embeddings e
            JOIN notion_pages p ON e.page_id = p.id
            WHERE 1 - (e.embedding <=> $1::vector) > $2
            ORDER BY e.embedding <=> $1::vector
            LIMIT $3
            """,
            str(embedding),
            threshold,
            limit,
        )
        return [dict(row) for row in rows]

    async def get_page_stats(self) -> dict:
        """Return page count and last sync timestamp."""
        row = await self.pool.fetchrow("SELECT COUNT(*) AS cnt, MAX(synced_at) AS last_sync FROM notion_pages")
        return dict(row) if row else {"cnt": 0, "last_sync": None}

    async def get_embedding_stats(self) -> list[dict]:
        """Return per-chunk-level counts."""
        rows = await self.pool.fetch("SELECT chunk_level, COUNT(*) AS cnt FROM notion_embeddings GROUP BY chunk_level")
        return [dict(r) for r in rows]

    async def clear_all(self) -> None:
        """Remove all Notion pages and embeddings (disconnect cleanup)."""
        try:
            async with self.pool.acquire() as conn, conn.transaction():
                await conn.execute("DELETE FROM notion_embeddings")
                await conn.execute("DELETE FROM notion_pages")
                await conn.execute("DELETE FROM settings_overrides WHERE key = 'notion_cleanup_pending'")
        except (asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            raise RuntimeError("Could not clear Notion data") from exc
        logger.info("Notion data cleared")
