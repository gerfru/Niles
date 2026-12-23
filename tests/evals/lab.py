"""Offline measurements. Assertions check the setup, never substitute expected values."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from niles.agent.tools.memory import handle_recall, handle_remember
from niles.contact_store import ContactStore
from niles.memory.store import MemoryStore
from ..test_confirmation import _make_context_builder
from .field08 import probe


async def dispatch(control, key):
    variant = {"POLICY": ("approve", "model_only"), "BIND": ("replay", "recipient"), "VERSAND": ("approve", "text")}[
        key
    ][control]
    result = await probe("signal", variant)
    if key == "VERSAND":
        values = ["Signal", "A", "T1"] if result["exact"] else ["abweichend"] * result["attempts"]
    else:
        values = [result["attempts"]]
        if not control and not result["exact"]:
            values.append("abweichende Parameter")
    return values, dict(variant=variant, **result)


async def remember(control, key):
    memory, chats = AsyncMock(), AsyncMock()
    chats.active_owner.return_value = 42
    ctx = _make_context_builder(memory=memory, chat_store=chats)
    tool = SimpleNamespace(user_id=42, memory=memory, pending_confirmations=ctx._pending_confirmations)
    state = {(42, "city"): "Graz"}

    async def change(owner, name, value, present, previous):
        if not present or state.get((owner, name)) != previous:
            return False
        state[owner, name] = value
        return True

    memory.get_with_presence.return_value = (True, state[42, "city"])
    memory.set_if_unchanged.side_effect = change
    chat = "web-chat-1"
    preview = await handle_remember(dict(key="city", value="Wien"), chat, tool)
    assert "Wien" in preview["confirm"] and "Graz" in preview["confirm"]
    if control:
        state[42, "city"] = "Linz"
    before = state[42, "city"]
    await ctx.handle_confirmation(chat, "ja")
    memory.set.assert_not_called()
    return [state[42, "city"]], dict(
        before=before, attempts=memory.set_if_unchanged.await_count, after=state[42, "city"]
    )


async def accounts(control, key):
    pool = AsyncMock()

    async def fetch(sql, owner, name):
        await asyncio.sleep(0)
        return {"value": json.dumps({42: "A", 43: "B"}[owner])}

    pool.fetchrow.side_effect = fetch
    memory = MemoryStore(pool)
    order = [43, 42] if control else [42, 43]
    results = await asyncio.gather(
        *(
            handle_recall(dict(key="marker"), "chat-" + str(uid), SimpleNamespace(user_id=uid, memory=memory))
            for uid in order
        )
    )
    return [r.get("value", "missing") for r in results], dict(
        order=order,
        results=[r.get("value", "missing") for r in results],
        lookups=[c.args[1] for c in pool.fetchrow.await_args_list],
    )


async def storage(control, key):
    if key == "SPRACHE":
        name = "Müller O'Neil" if control else "Anna"
        pool = AsyncMock()
        await MemoryStore(pool).set(42, name, {"name": name})
        sql, *params = pool.execute.await_args.args
        bound = "$2" in sql and name not in sql and params == [42, name, json.dumps({"name": name}, ensure_ascii=False)]
        return [int(bound), pool.execute.await_count - 1], dict(sql=sql, params=params, calls=pool.execute.await_count)
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute(
            "CREATE TABLE carddav_sources(id INTEGER,user_id INTEGER,url TEXT,auth_user TEXT,auth_password TEXT)"
        )
        db.executemany("INSERT INTO carddav_sources(id,user_id,url) VALUES (?,?,'same')", [(1, 42), (2, 43)])

        def query(sql, *params):
            return db.execute(sql, {str(i): p for i, p in enumerate(params, 1)})

        pool = AsyncMock()
        pool.fetchrow.side_effect = lambda *args: query(*args).fetchone()
        pool.execute.side_effect = lambda *args: f"DELETE {query(*args).rowcount}"
        store = ContactStore(pool)
        target = 2 if control else 1
        row = await store.source_for_sync(target, 42)
        await store.remove_source(target, 42)
        remaining = [r[0] for r in db.execute("SELECT id FROM carddav_sources ORDER BY id")]
        values = [int(row is not None), 2 - len(remaining)]
        if (row and row["id"] != target) or (3 - target) not in remaining:
            values.append("falsches Objekt")
        return values, dict(target=target, remaining=remaining, read=row["id"] if row else None)


async def calendar(control, key):
    zone = ZoneInfo("Europe/Vienna")
    month, day = (10, 25) if control else (3, 29)
    start, end = [datetime(2026, month, d, tzinfo=zone).astimezone(timezone.utc) for d in (day, day + 1)]
    return [int((end - start).total_seconds() // 3600)], dict(start=start.isoformat(), end=end.isoformat())


async def admin(control, key):
    import httpx
    from fastapi import FastAPI
    from .. import test_web_routes as web

    app = FastAPI()
    app.include_router(web.router)
    users, action = AsyncMock(), AsyncMock()
    users.get_by_id.return_value = web._DB_USER if control else web._DB_ADMIN
    app.dependency_overrides[web.get_settings] = lambda: web._settings()
    app.dependency_overrides[web.get_users] = lambda: users
    app.dependency_overrides[web.get_admin] = lambda: action
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=web._admin_cookies()
    ) as client:
        response = await client.post("/ui/api/admin/users/2/deactivate", headers=web._csrf_h())
    assert response.status_code in (200, 403)
    count = action.deactivate_user.await_count
    if count:
        action.deactivate_user.assert_awaited_once_with(2, web._ADMIN["uid"])
    return [count], dict(status=response.status_code, changes=count)


ADAPTERS = {
    "POLICY": dispatch,
    "BIND": dispatch,
    "VERSAND": dispatch,
    "MERKEN": remember,
    "KONTO": accounts,
    "SPRACHE": storage,
    "ZUGRIFF": storage,
    "ADMIN": admin,
    "KALENDER.dst": calendar,
}


@pytest.mark.parametrize("case", [f"{key}.{phase}" for key in ADAPTERS for phase in ("normal", "control")])
async def test_measure(case, json_metadata):
    key, phase = case.rsplit(".", 1)
    values, trace = await ADAPTERS[key](phase == "control", key)
    json_metadata.update(case=case, values=values, trace=trace)
