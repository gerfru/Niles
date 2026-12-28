# SPDX-License-Identifier: AGPL-3.0-only
"""Notion embedding pipeline — chunks pages and generates embeddings."""

from __future__ import annotations

import logging
import re
from typing import NamedTuple

from ..notion_store import EmbeddingRow, NotionStore
from .notion_summarizer import NotionSummarizer
from .ollama_embedder import OllamaEmbedder

logger = logging.getLogger(__name__)

# Chunk levels for hierarchical RAG
LEVEL_SUMMARY = 0  # One LLM-generated summary per page
LEVEL_DETAIL = 1  # Fine-grained chunks (existing behavior)

# Pages shorter than this skip summary generation (the detail chunk IS the summary)
_MIN_CONTENT_FOR_SUMMARY = 100

# Maximum ancestor depth for breadcrumb context
_MAX_BREADCRUMB_DEPTH = 2
_BATCH_SIZE = 200


class ChunkInfo(NamedTuple):
    """Metadata-enriched chunk returned by ``_chunk_text``."""

    text: str  # Full chunk with [prefix]
    page_title: str  # Breadcrumb title, e.g. "Wiki > Setup"
    heading_context: str  # Heading hierarchy, e.g. "# Main > ## Sub"


class NotionEmbeddingPipeline:
    """Chunks Notion pages and generates embeddings via Ollama.

    Supports hierarchical chunking with two levels:
    - Level 0 (summary): LLM-generated page summary (requires summarizer)
    - Level 1 (detail): Fine-grained character-based chunks (always generated)
    """

    def __init__(
        self,
        store: NotionStore,
        embedder: OllamaEmbedder,
        chunk_size: int = 600,
        chunk_overlap: int = 100,
        summarizer: NotionSummarizer | None = None,
    ):
        if not 0 <= chunk_overlap < chunk_size:
            raise ValueError("Chunk overlap must be nonnegative and smaller than chunk size")
        self._store = store
        self._embedder = embedder
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap
        self._summarizer = summarizer

    async def force_reembed(self) -> int:
        """Mark all pages for re-embedding by clearing embedded_at.

        Returns the number of pages marked. Call embed_pending() afterwards
        to actually regenerate the embeddings.
        """
        count = await self._store.reset_embedded_at()
        logger.info("Marked %d pages for re-embedding", count)
        return count

    async def _build_breadcrumbs(self) -> dict[str, str]:
        """Build page_id → breadcrumb string map from parent_id chain.

        Walks up to _MAX_BREADCRUMB_DEPTH ancestors.
        Example: page "Installation" under "Migration Guide" under "ThemisEcho"
        → "ThemisEcho > Migration Guide > Installation"
        """
        rows = await self._store.page_hierarchy()
        titles: dict[str, str] = {}
        parents: dict[str, str | None] = {}
        for row in rows:
            titles[row["id"]] = row["title"]
            parents[row["id"]] = row["parent_id"]

        breadcrumbs: dict[str, str] = {}
        for page_id, title in titles.items():
            parts = [title]
            current = page_id
            for _ in range(_MAX_BREADCRUMB_DEPTH):
                pid = parents.get(current)
                if not pid or pid not in titles:
                    break
                parts.append(titles[pid])
                current = pid
            parts.reverse()
            breadcrumbs[page_id] = " > ".join(parts)

        return breadcrumbs

    async def _embed_summary(
        self,
        content_text: str,
        title: str,
        breadcrumb: str,
    ) -> EmbeddingRow | None:
        """Prepare an optional level-0 summary."""
        if not self._summarizer:
            return None
        summary = await self._summarizer.summarize(content_text, title)
        if not summary:
            return None
        prefix = f"[{breadcrumb}] " if breadcrumb else ""
        summary_text = prefix + summary
        embedding = await self._embedder.embed(summary_text, prefix="search_document: ")
        if embedding is not None:
            return LEVEL_SUMMARY, 0, summary_text, embedding, breadcrumb, ""
        return None

    async def _embed_page(self, page: dict, breadcrumb: str, stats: dict) -> None:
        content = page["content_text"]
        chunks = self._chunk_text(content, breadcrumb)
        rows: list[EmbeddingRow] = []
        if chunks and self._summarizer and len(content.strip()) >= _MIN_CONTENT_FOR_SUMMARY:
            try:
                summary = await self._embed_summary(content, page["title"], breadcrumb)
                if summary:
                    rows.append(summary)
            except Exception:
                logger.exception("Summary failed for page %s", page["id"])
            if not rows:
                stats["summaries_failed"] += 1

        for idx, chunk in enumerate(chunks):
            embedding = await self._embedder.embed(chunk.text, prefix="search_document: ")
            if embedding is None:
                raise RuntimeError("Missing detail embedding")
            rows.append((LEVEL_DETAIL, idx, chunk.text, embedding, chunk.page_title, chunk.heading_context))

        if not await self._store.replace_embeddings(page["id"], page["synced_at"], rows):
            raise RuntimeError("Page changed during embedding")
        stats["pages_embedded"] += 1
        stats["chunks_created"] += len(chunks)
        stats["summaries_created"] += len(rows) - len(chunks)

    async def embed_pending(self, *, all_batches: bool = False) -> dict:
        """Process one batch, or visit each pending ID once for a full rebuild.

        Returns stats dict with pages_embedded, chunks_created,
        summaries_created, errors.
        """
        stats = {
            "pages_embedded": 0,
            "chunks_created": 0,
            "summaries_created": 0,
            "summaries_failed": 0,
            "errors": 0,
        }
        logger.info(
            "Embedding with model %s (dim check: query prefix='search_query: ', doc prefix='search_document: ')",
            self._embedder.model,
        )

        after_id = "" if all_batches else None
        while rows := await self._store.pending_pages(_BATCH_SIZE, after_id):
            breadcrumbs = await self._build_breadcrumbs()
            for row in rows:
                page_id = row["id"]
                try:
                    await self._embed_page(row, breadcrumbs.get(page_id, row["title"]), stats)
                except Exception:
                    logger.exception("Embedding failed for page %s", page_id)
                    stats["errors"] += 1
            if not all_batches or len(rows) < _BATCH_SIZE:
                break
            after_id = rows[-1]["id"]

        total_pending = await self._store.pending_count()
        if total_pending:
            logger.info("%d more pages pending embedding (batch limit %d)", total_pending, _BATCH_SIZE)
        logger.info(
            "Embedding complete: %d pages, %d chunks, %d summaries (%d failed), %d errors",
            stats["pages_embedded"],
            stats["chunks_created"],
            stats["summaries_created"],
            stats["summaries_failed"],
            stats["errors"],
        )
        return stats

    def _chunk_text(self, text: str, title: str = "") -> list[ChunkInfo]:
        """Split text into chunks, respecting heading boundaries.

        1. Split on heading lines (# / ## / ###) into sections.
        2. Track heading hierarchy for context prefix.
        3. Split each section by character limit (no cross-section overlap).
        4. Prefix each chunk with [Title > # Heading > ## Sub].

        Falls back to plain character splitting for pages without headings.
        Chunks that are mostly non-text (ASCII art, box-drawing) are dropped.

        Returns list of ChunkInfo with text, page_title, and heading_context.
        """
        if not text.strip():
            return []

        sections = self._split_by_headings(text)

        chunks: list[ChunkInfo] = []
        for heading_ctx, body in sections:
            # Build prefix: [Title > # Section > ## Sub]
            parts = [title] if title else []
            if heading_ctx:
                parts.append(heading_ctx)
            prefix = f"[{' > '.join(parts)}] " if parts else ""

            section_chunks = self._split_section(body)
            for raw in section_chunks:
                if self._is_useful_chunk(raw):
                    chunks.append(
                        ChunkInfo(
                            text=prefix + raw,
                            page_title=title,
                            heading_context=heading_ctx,
                        )
                    )

        return chunks

    @staticmethod
    def _mask_code_blocks(text: str) -> str:
        """Replace fenced code block contents with spaces, preserving length.

        Prevents lines like ``# comment`` inside ```...``` from being
        mistaken for markdown headings by _split_by_headings.
        Non-newline characters are replaced with spaces so that character
        positions in the masked string map 1:1 to the original text.
        """

        def _blank(m: re.Match) -> str:
            return re.sub(r"[^\n]", " ", m.group())

        return re.sub(
            r"^```[^\n]*\n.*?^```",
            _blank,
            text,
            flags=re.MULTILINE | re.DOTALL,
        )

    @staticmethod
    def _split_by_headings(text: str) -> list[tuple[str, str]]:
        """Split markdown text into sections at heading boundaries.

        Returns list of (heading_context, body) tuples.
        heading_context tracks hierarchy: "# Main > ## Sub".
        For text without headings, returns [("", full_text)].
        Headings inside fenced code blocks are ignored.
        """
        heading_re = re.compile(r"^(#{1,3})\s+(.+)$", re.MULTILINE)

        # Find headings on a masked copy (code blocks blanked out),
        # but extract body text from the original to preserve content.
        masked = NotionEmbeddingPipeline._mask_code_blocks(text)
        matches = list(heading_re.finditer(masked))
        if not matches:
            return [("", text.strip())]

        sections: list[tuple[str, str]] = []
        # Track current heading at each level (1-indexed)
        current_headings: dict[int, str] = {}

        # Text before the first heading (preamble)
        preamble = text[: matches[0].start()].strip()
        if preamble:
            sections.append(("", preamble))

        for i, match in enumerate(matches):
            level = len(match.group(1))  # 1, 2, or 3
            heading_text = match.group(0).strip()  # e.g. "## Sub Title"

            # Update hierarchy: set current level, clear deeper levels
            current_headings[level] = heading_text
            for deeper in range(level + 1, 4):
                current_headings.pop(deeper, None)

            # Build context string from hierarchy
            ctx_parts = []
            for lvl in sorted(current_headings):
                ctx_parts.append(current_headings[lvl])
            heading_ctx = " > ".join(ctx_parts)

            # Extract body text between this heading and the next
            body_start = match.end()
            body_end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body = text[body_start:body_end].strip()

            if body:
                sections.append((heading_ctx, body))

        return sections if sections else [("", text.strip())]

    def _split_section(self, text: str) -> list[str]:
        """Split a section body into character-limited chunks.

        Uses paragraph-aware splitting with overlap within a section.
        """
        chunks: list[str] = []
        start = 0
        while start + self._chunk_size < len(text):
            end = start + self._chunk_size
            boundary = text.rfind("\n", start + self._chunk_overlap, end)
            if boundary >= 0:
                end = boundary + 1
            chunks.append(text[start:end])
            start = end - self._chunk_overlap
        if start < len(text):
            chunks.append(text[start:])
        return chunks

    @staticmethod
    def _is_useful_chunk(chunk: str, min_ratio: float = 0.4) -> bool:
        """Return False for chunks that are mostly diagrams/box-drawing.

        Compares alphanumeric characters against non-whitespace characters
        so that space-padded ASCII art doesn't slip through.
        Expects raw chunk text WITHOUT title prefix.
        """
        non_ws = [c for c in chunk if not c.isspace()]
        if not non_ws:
            return False
        alnum_count = sum(1 for c in non_ws if c.isalnum())
        return (alnum_count / len(non_ws)) >= min_ratio
