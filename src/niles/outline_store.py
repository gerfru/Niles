# SPDX-License-Identifier: AGPL-3.0-only
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

import asyncpg
from cryptography.fernet import InvalidToken

from .crypto import FieldEncryptor


@dataclass(frozen=True)
class Connection:
    workspace: UUID
    account: UUID
    key: str = field(repr=False)
    id: UUID | None = None
    indexed_at: datetime | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Hit:
    document: UUID
    revision: int
    digest: bytes
    similarity: float = field(compare=False)


class OutlineStore:
    def __init__(self, pool: asyncpg.Pool, encryptor: FieldEncryptor, origin: str):
        self.pool = pool
        self.encryptor = encryptor
        self.origin = origin

    async def save(self, uid: int, connection: Connection) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            # Rotation must discard all old vectors, including for the same account.
            await conn.execute("DELETE FROM outline_connections WHERE user_id=$1", uid)
            await conn.execute(
                """INSERT INTO outline_connections (user_id, origin, workspace_id, account_id, ciphertext)
               VALUES ($1, $2, $3, $4, $5)""",
                uid,
                self.origin,
                connection.workspace,
                connection.account,
                self.encryptor.encrypt(connection.key),
            )

    async def get(self, uid: int) -> Connection | None:
        row = await self.pool.fetchrow(
            """SELECT workspace_id, account_id, ciphertext, connection_id, indexed_at
               FROM outline_connections WHERE user_id=$1 AND origin=$2""",
            uid,
            self.origin,
        )
        if not row:
            return None
        if not row["ciphertext"].startswith("v1:"):
            raise InvalidToken
        return Connection(
            row["workspace_id"],
            row["account_id"],
            self.encryptor.decrypt(row["ciphertext"]),
            row["connection_id"],
            row["indexed_at"],
        )

    async def invalidate(self, uid: int, connection: Connection) -> None:
        # A late 401 must not disconnect a replacement key.
        await self.pool.execute(
            "DELETE FROM outline_connections WHERE user_id=$1 AND origin=$2 AND connection_id=$3",
            uid,
            self.origin,
            connection.id,
        )

    async def remove(self, uid: int) -> None:
        await self.pool.execute("DELETE FROM outline_connections WHERE user_id=$1", uid)

    async def status(self, uid: int) -> tuple[datetime | None, int] | None:
        row = await self.pool.fetchrow(
            """SELECT indexed_at, count(DISTINCT document_id) AS documents
               FROM outline_connections LEFT JOIN outline_chunks USING (connection_id)
               WHERE user_id=$1 AND origin=$2 GROUP BY indexed_at""",
            uid,
            self.origin,
        )
        return (row["indexed_at"], row["documents"]) if row else None

    async def owners(self) -> list[int]:
        rows = await self.pool.fetch(
            """SELECT user_id FROM outline_connections JOIN users ON users.id=user_id
               WHERE origin=$1 AND users.is_active AND (indexed_at IS NULL OR indexed_at < now() - interval '30 minutes')
               ORDER BY indexed_at NULLS FIRST""",
            self.origin,
        )
        return [row["user_id"] for row in rows]

    async def fingerprints(self, connection: Connection, document: UUID) -> dict[bytes, int]:
        rows = await self.pool.fetch(
            "SELECT digest, revision FROM outline_chunks WHERE connection_id=$1 AND document_id=$2",
            connection.id,
            document,
        )
        return {row["digest"]: row["revision"] for row in rows}

    async def replace(
        self, connection: Connection, document: UUID, revision: int, keep: list[bytes], new: dict[bytes, str]
    ) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            if not await conn.fetchval(
                "SELECT true FROM outline_connections WHERE connection_id=$1 FOR UPDATE", connection.id
            ):
                raise ValueError("Outline-Verbindung ersetzt.")
            await conn.execute(
                "DELETE FROM outline_chunks WHERE connection_id=$1 AND document_id=$2 AND NOT digest=ANY($3::bytea[])",
                connection.id,
                document,
                keep,
            )
            await conn.execute(
                "UPDATE outline_chunks SET revision=$3 WHERE connection_id=$1 AND document_id=$2",
                connection.id,
                document,
                revision,
            )
            if new:
                await conn.executemany(
                    """INSERT INTO outline_chunks (connection_id, document_id, revision, digest, embedding)
                       VALUES ($1, $2, $3, $4, $5::vector)""",
                    [(connection.id, document, revision, digest, vector) for digest, vector in new.items()],
                )

    async def finish(self, connection: Connection, seen: set[UUID]) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute("UPDATE outline_connections SET indexed_at=now() WHERE connection_id=$1", connection.id)
            await conn.execute(
                "DELETE FROM outline_chunks WHERE connection_id=$1 AND NOT document_id=ANY($2::uuid[])",
                connection.id,
                list(seen),
            )

    async def search(self, uid: int, connection: Connection, vector: str) -> list[Hit]:
        rows = await self.pool.fetch(
            """SELECT document_id, revision, digest, 1 - (embedding <=> $5::vector) AS similarity
               FROM outline_chunks
               JOIN outline_connections USING (connection_id)
               WHERE user_id=$1 AND origin=$2 AND workspace_id=$3 AND connection_id=$4
                 AND indexed_at IS NOT NULL
               ORDER BY embedding <=> $5::vector, document_id, digest LIMIT 3""",
            uid,
            self.origin,
            connection.workspace,
            connection.id,
            vector,
        )
        return [Hit(row["document_id"], row["revision"], row["digest"], row["similarity"]) for row in rows]
