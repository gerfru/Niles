# SPDX-License-Identifier: AGPL-3.0-only
from dataclasses import dataclass, field
from uuid import UUID

import asyncpg
from cryptography.fernet import InvalidToken

from .crypto import FieldEncryptor


@dataclass(frozen=True)
class Connection:
    workspace: UUID
    account: UUID
    key: str = field(repr=False)
    ciphertext: str = field(default="", repr=False, compare=False)


class OutlineStore:
    def __init__(self, pool: asyncpg.Pool, encryptor: FieldEncryptor, origin: str):
        self.pool = pool
        self.encryptor = encryptor
        self.origin = origin

    async def save(self, uid: int, connection: Connection) -> None:
        await self.pool.execute(
            """INSERT INTO outline_connections (user_id, origin, workspace_id, account_id, ciphertext)
               VALUES ($1, $2, $3, $4, $5)
               ON CONFLICT (user_id) DO UPDATE SET origin=EXCLUDED.origin,
                 workspace_id=EXCLUDED.workspace_id, account_id=EXCLUDED.account_id,
                 ciphertext=EXCLUDED.ciphertext""",
            uid,
            self.origin,
            connection.workspace,
            connection.account,
            self.encryptor.encrypt(connection.key),
        )

    async def get(self, uid: int) -> Connection | None:
        row = await self.pool.fetchrow(
            "SELECT workspace_id, account_id, ciphertext FROM outline_connections WHERE user_id=$1 AND origin=$2",
            uid,
            self.origin,
        )
        if not row:
            return None
        if not row["ciphertext"].startswith("v1:"):
            raise InvalidToken
        return Connection(
            row["workspace_id"], row["account_id"], self.encryptor.decrypt(row["ciphertext"]), row["ciphertext"]
        )

    async def invalidate(self, uid: int, connection: Connection) -> None:
        # A late 401 must not disconnect a replacement key.
        await self.pool.execute(
            "DELETE FROM outline_connections WHERE user_id=$1 AND origin=$2 AND ciphertext=$3",
            uid,
            self.origin,
            connection.ciphertext,
        )

    async def remove(self, uid: int) -> None:
        await self.pool.execute("DELETE FROM outline_connections WHERE user_id=$1", uid)
