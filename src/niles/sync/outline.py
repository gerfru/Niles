# SPDX-License-Identifier: AGPL-3.0-only
"""Local Outline vectors. Reconstruct passages from the authorized original."""

import hashlib
import json
import math
import re
from collections.abc import Iterable

import httpx

from ..tokens import count_tokens, truncate_to_tokens

MODEL = "nomic-embed-text-v2-moe"
_DIGEST_SIZE = hashlib.sha256().digest_size


def passages(title: str, text: str) -> dict[bytes, str]:
    result: dict[bytes, str] = {}
    headings: dict[int, str] = {}
    fence = ""
    table = ""
    block = ""
    prefix = ""

    def flush() -> None:
        if block.strip():
            body = (prefix + block).strip()
            digest = hashlib.sha256(f"{MODEL}\n{title}\n{body}".encode()).digest()
            result[digest] = body

    for line in text.splitlines(keepends=True):
        header = None if fence else re.match(r"^(#{1,6})\s+", line)
        if header:
            flush()
            block = table = ""
            depth = len(header[1])
            headings = {k: v for k, v in headings.items() if k < depth}
            headings[depth] = line.rstrip()
            prefix = truncate_to_tokens("\n".join(headings.values()), 80) + "\n"
            continue
        if not fence and not line.lstrip().startswith("|"):
            table = ""
        if block and count_tokens(prefix + block + line[:1200]) > 350:
            flush()
            block = table or (fence + "\n" if fence else "")
        if not fence and not table and line.lstrip().startswith("|"):
            table = truncate_to_tokens(line.rstrip(), 90) + "\n"
        if line.startswith(("```", "~~~")):
            fence = "" if fence == line[:3] else fence or line[:3]
        # Bound very long lines without losing characters at UTF-8 token boundaries.
        while len(line) > 1200 or count_tokens(prefix + block + line) > 350:
            size = min(1200, len(line))
            while size > 1 and count_tokens(prefix + block + line[:size]) > 350:
                size //= 2
            block += line[:size]
            flush()
            line = line[size:]
            block = table or (fence + "\n" if fence else "")
        block += line
    flush()
    return result


def _split(chunks: dict[bytes, str], key: bytes) -> list[bytes]:
    text = chunks.pop(key)
    middle = len(text) // 2
    if not middle:
        raise ValueError("Abschnitt nicht weiter teilbar")
    left, right = key + b"0", key + b"1"
    chunks[left], chunks[right] = text[:middle], text[middle:]
    return [left, right]


def restore_splits(chunks: dict[bytes, str], keys: Iterable[bytes]) -> None:
    # The suffix records the path through the split tree, not document content.
    parents = {key[:i] for key in keys for i in range(_DIGEST_SIZE, len(key))}
    for parent in sorted(parents, key=len):
        if parent in chunks:
            _split(chunks, parent)


async def embed_passages(
    client: httpx.AsyncClient, title: str, chunks: dict[bytes, str], batch: list[bytes]
) -> dict[bytes, str]:
    inputs = [f"search_document: {title[:100]}\n{chunks[key]}" for key in batch]
    try:
        vectors = await embed(client, inputs)
    except httpx.HTTPStatusError as exc:
        response = exc.response
        if response.status_code != 400:
            raise
        error = response.json()
        if not isinstance(error, dict) or error.get("error") != "input exceeds maximum context length":
            raise
        if len(batch) == 1:
            return await embed_passages(client, title, chunks, _split(chunks, batch[0]))
        middle = len(batch) // 2
        left = await embed_passages(client, title, chunks, batch[:middle])
        right = await embed_passages(client, title, chunks, batch[middle:])
        return left | right
    return dict(zip(batch, vectors, strict=True))


async def embed(client: httpx.AsyncClient, inputs: list[str]) -> list[str]:
    response = await client.post("/api/embed", json={"model": MODEL, "input": inputs, "truncate": False})
    response.raise_for_status()
    vectors = response.json()["embeddings"]
    if not isinstance(vectors, list) or len(vectors) != len(inputs):
        raise ValueError("Unvollständige Embeddings")
    for vector in vectors:
        if (
            not isinstance(vector, list)
            or len(vector) != 768
            or not any(vector)
            or not all(type(n) in (int, float) and math.isfinite(n) for n in vector)
        ):
            raise ValueError("Ungültiges Embedding")
    return [json.dumps(v, allow_nan=False) for v in vectors]
