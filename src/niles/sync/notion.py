# SPDX-License-Identifier: AGPL-3.0-only
"""Notion workspace sync — fetches pages and converts to plaintext."""

import hashlib
import logging
from datetime import datetime

from notion_client import AsyncClient
from notion_client.errors import APIErrorCode, APIResponseError

from ..notion_store import NotionStore

logger = logging.getLogger(__name__)

# Block types that contain readable text
_TEXT_BLOCK_TYPES = {
    "paragraph",
    "heading_1",
    "heading_2",
    "heading_3",
    "bulleted_list_item",
    "numbered_list_item",
    "to_do",
    "toggle",
    "callout",
    "quote",
    "code",
}

# Maximum pages per sync run (safety limit)
_MAX_PAGES = 2000

# Maximum block depth for recursive content fetch
_MAX_DEPTH = 5


def _next_cursor(response: dict, seen: set[str]) -> str | None:
    if not isinstance(response["results"], list):
        raise ValueError("Invalid Notion results")
    if response["has_more"] is False:
        return None
    cursor = response.get("next_cursor")
    if response["has_more"] is not True or not isinstance(cursor, str) or not cursor or cursor in seen:
        raise ValueError("Invalid Notion pagination")
    seen.add(cursor)
    return cursor


def _archived(page: dict) -> bool:
    flags = [page[key] for key in ("archived", "in_trash") if key in page]
    if not all(isinstance(flag, bool) for flag in flags):
        raise ValueError("Invalid Notion archive status")
    return any(flags)


class NotionSync:
    """Synchronizes Notion workspace content into PostgreSQL."""

    def __init__(self, store: NotionStore, token: str):
        self._store = store
        self._client = AsyncClient(auth=token)
        self._stats = {"pages_synced": 0, "pages_unchanged": 0, "errors": 0}

    async def close(self) -> None:
        await self._client.aclose()

    async def sync_all(self) -> dict:
        """Full sync: discover all pages, fetch content, upsert.

        Returns stats dict with pages_synced, pages_unchanged, errors.
        """
        self._stats = {"pages_synced": 0, "pages_unchanged": 0, "errors": 0}

        pages = await self._discover_pages()
        stored = await self._store.page_objects()
        removed = []
        seen: set[str] = set()

        for page in pages:
            page_id = page["id"].replace("-", "")
            if not page_id or page_id in seen or page.get("object") not in {"page", "database", "data_source"}:
                raise ValueError("Invalid Notion search result")
            seen.add(page_id)
            stored.pop(page_id, None)
            if _archived(page):
                removed.append(page_id)
                continue
            try:
                await self._sync_page(page)
            except Exception:
                logger.exception("Failed to sync page %s", page.get("id", "?"))
                self._stats["errors"] += 1

        # Search is eventually consistent. Stage all removals until every check succeeds.
        if not self._stats["errors"]:
            for page_id, object_type in stored.items():
                if await self._confirmed_removed(page_id, object_type):
                    removed.append(page_id)
            if removed:
                await self._store.delete_pages(removed)

        logger.info(
            "Notion sync complete: %d synced, %d unchanged, %d errors",
            self._stats["pages_synced"],
            self._stats["pages_unchanged"],
            self._stats["errors"],
        )
        return self._stats

    async def _confirmed_removed(self, page_id: str, object_type: str) -> bool:
        try:
            if object_type == "page":
                obj = await self._client.pages.retrieve(page_id=page_id)
            elif object_type == "database":
                obj = await self._client.databases.retrieve(database_id=page_id)
            elif object_type == "data_source":
                obj = await self._client.data_sources.retrieve(data_source_id=page_id)
            else:
                raise ValueError("Unknown stored Notion object type")
        except APIResponseError as exc:
            # A 403 may indicate a missing integration capability, not a page-level removal.
            if exc.status == 404 and exc.code == APIErrorCode.ObjectNotFound:
                return True
            raise
        if obj["id"].replace("-", "") != page_id or obj["object"] != object_type:
            raise ValueError("Mismatched Notion retrieval result")
        if "archived" not in obj and "in_trash" not in obj:
            raise ValueError("Missing Notion archive status")
        return _archived(obj)

    async def _discover_pages(self) -> list[dict]:
        """Search Notion for all accessible pages and databases."""
        results: list[dict] = []
        cursor = None
        seen: set[str] = set()
        while True:
            kwargs: dict = {"page_size": 100}
            if cursor:
                kwargs["start_cursor"] = cursor
            response = await self._client.search(**kwargs)
            cursor = _next_cursor(response, seen)
            results.extend(response["results"])
            if len(results) > _MAX_PAGES or (cursor and len(results) == _MAX_PAGES):
                raise RuntimeError("Notion search exceeded page limit")
            if not cursor:
                break
        logger.info("Discovered %d Notion objects", len(results))
        return results

    async def _sync_page(self, page: dict) -> None:
        """Fetch content for a single page and upsert if changed."""
        page_id = page["id"].replace("-", "")
        object_type = page["object"]
        title = self._extract_title(page)
        parent_id = self._extract_parent_id(page)
        url = page.get("url", "")
        last_edited_str = page.get("last_edited_time")
        last_edited = datetime.fromisoformat(last_edited_str) if last_edited_str else None

        existing = await self._store.page_version(page_id)
        path_changed = not existing or existing["title"] != title or existing["parent_id"] != parent_id
        if existing and not path_changed and last_edited and existing["last_edited"] == last_edited:
            if existing["url"] != url:
                await self._store.update_last_edited(page_id, last_edited, url)
            self._stats["pages_unchanged"] += 1
            return

        # Fetch block content (pages only, not databases)
        content = ""
        if object_type == "page":
            content = await self._fetch_page_content(page["id"])

        content_md5 = hashlib.md5(content.encode()).hexdigest()  # noqa: S324  # nosemgrep: insecure-hash-algorithm-md5

        # Skip if content hasn't actually changed
        if existing and not path_changed and existing["content_md5"] == content_md5:
            await self._store.update_last_edited(page_id, last_edited, url)
            self._stats["pages_unchanged"] += 1
            return

        await self._store.upsert_page(
            page_id,
            title,
            parent_id,
            object_type,
            content,
            content_md5,
            url,
            last_edited,
            path_changed=path_changed,
        )
        self._stats["pages_synced"] += 1

    async def _fetch_page_content(self, page_id: str, depth: int = 0) -> str:
        """Recursively fetch all text blocks of a page."""
        if depth > _MAX_DEPTH:
            return ""

        blocks: list[dict] = []
        cursor = None
        seen: set[str] = set()
        while True:
            kwargs: dict = {"block_id": page_id, "page_size": 100}
            if cursor:
                kwargs["start_cursor"] = cursor
            response = await self._client.blocks.children.list(**kwargs)
            cursor = _next_cursor(response, seen)
            blocks.extend(response["results"])
            if not cursor:
                break

        lines: list[str] = []
        for block in blocks:
            text = self._block_to_text(block)
            if text:
                lines.append(text)
            # Recurse into children (toggles, nested lists, etc.)
            if block.get("has_children"):
                child_text = await self._fetch_page_content(block["id"], depth + 1)
                if child_text:
                    lines.append(child_text)

        return "\n".join(lines)

    @staticmethod
    def _block_to_text(block: dict) -> str:
        """Extract markdown-formatted text from a single Notion block."""
        block_type = block.get("type", "")
        if block_type not in _TEXT_BLOCK_TYPES:
            return ""
        data = block.get(block_type, {})
        rich_text = data.get("rich_text", [])
        text = "".join(rt.get("plain_text", "") for rt in rich_text)
        if not text:
            return ""
        if block_type == "heading_1":
            return f"# {text}"
        if block_type == "heading_2":
            return f"## {text}"
        if block_type == "heading_3":
            return f"### {text}"
        if block_type == "bulleted_list_item":
            return f"- {text}"
        if block_type == "numbered_list_item":
            return f"1. {text}"
        if block_type == "to_do":
            checked = data.get("checked", False)
            return f"- [{'x' if checked else ' '}] {text}"
        if block_type == "quote" or block_type == "callout":
            return f"> {text}"
        if block_type == "code":
            lang = data.get("language", "")
            return f"```{lang}\n{text}\n```"
        return text

    @staticmethod
    def _extract_title(page: dict) -> str:
        """Extract title from page or database properties."""
        # Database title
        if page.get("object") in {"database", "data_source"}:
            title_parts = page.get("title", [])
            return "".join(t.get("plain_text", "") for t in title_parts)
        # Page title (property named "title" or "Name")
        props = page.get("properties", {})
        for prop in props.values():
            if prop.get("type") == "title":
                title_parts = prop.get("title", [])
                return "".join(t.get("plain_text", "") for t in title_parts)
        return ""

    @staticmethod
    def _extract_parent_id(page: dict) -> str | None:
        """Extract parent page/database ID."""
        parent = page.get("parent", {})
        parent_type = parent.get("type", "")
        if parent_type in {"page_id", "database_id", "data_source_id"}:
            return parent[parent_type].replace("-", "")
        return None

    async def test_connection(self) -> tuple[bool, str]:
        """Test Notion API connectivity. Returns (ok, message)."""
        try:
            response = await self._client.search(page_size=1)
            count = len(response.get("results", []))
            return True, f"Verbunden. {count}+ Seiten zugaenglich."
        except (APIResponseError, OSError) as exc:
            return False, f"Verbindung fehlgeschlagen: {exc}"
