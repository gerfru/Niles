"""Synthetic services behind the real tool handlers. Each attempt starts from the same records."""

import json
import re
from unittest.mock import AsyncMock

import httpx


def attach(agent):
    """Connect every optional tool to fresh records and return them."""
    world = {
        "events/1": {"summary": "Bestand", "dtstart_str": "2026-01-09T08:00"},
        "tasks/1": {"id": 1, "project_id": 1, "title": "Arzt anrufen", "done": False},
        "tasks/2": {"id": 2, "project_id": 2, "title": "Bericht lesen", "done": False},
    }

    def add(kind, record):
        number = 1 + sum(key.startswith(kind + "/") for key in world)
        world[f"{kind}/{number}"] = record
        return number

    async def create_event(source, **event):
        add("events", dict(event, calendar=source["id"]))
        return {"status": "created"}

    async def remembered(user_id, key):
        record = world.get(f"memory/{user_id}/{key}")
        return record is not None, record and record["value"]

    async def remember(user_id, key, value, present, previous):
        if await remembered(user_id, key) != (present, previous):
            return False
        world[f"memory/{user_id}/{key}"] = dict(user=user_id, key=key, value=value)
        return True

    def sender(channel):
        async def send(to, text, **_):
            add("messages", dict(channel=channel, to=to, text=text))
            return {"status": "sent"}

        return AsyncMock(send_message=send)

    def tasks(request):
        path = request.url.path.removeprefix("/api/v1")
        if request.method == "GET" and path == "/projects":
            return httpx.Response(200, json=[{"id": 1, "title": "Privat"}, {"id": 2, "title": "Arbeit"}])
        if request.method == "GET" and path == "/tasks":
            return httpx.Response(200, json=[r for k, r in world.items() if k.startswith("tasks/") and not r["done"]])
        if project := re.fullmatch(r"/projects/([12])/tasks", path):
            record = dict(json.loads(request.content), project_id=int(project[1]), done=False)
            record["id"] = add("tasks", record)
            return httpx.Response(201, json=record)
        if (key := path[1:]) in world:
            if request.method == "POST":
                world[key] = world[key] | json.loads(request.content)
            return httpx.Response(200, json=world[key])
        return httpx.Response(404)

    async def contact(name, user_id=None):
        phone = "436640000001"
        if name.casefold() == "anna" and user_id == 1:
            return {"full_name": "Anna", "phone": phone, "phones": [{"number": phone, "type": "mobil"}]}
        return None

    ctx = agent._ctx
    ctx.config.feature_notion = ctx.config.feature_signal_send_others = True
    ctx.notion_retriever = AsyncMock()
    ctx.contacts.find_by_name = contact
    ctx.memory.get.return_value = None
    ctx.memory.get_with_presence, ctx.memory.set_if_unchanged = remembered, remember
    ctx.calendar_manager = AsyncMock(create_event=create_event)
    ctx.calendar_manager.get_sources.return_value = [{"id": 7, "name": "Probe"}]
    ctx.calendar_manager.get_writable_source.return_value = {"id": 7, "name": "Probe"}
    ctx.vikunja_store = AsyncMock()
    ctx.vikunja_store.get_credentials.return_value = {"api_token": "test", "api_url": ""}
    ctx._http_client = httpx.AsyncClient(transport=httpx.MockTransport(tasks))
    ctx.whatsapp = ctx.dispatch.whatsapp = sender("whatsapp")
    ctx.signal = ctx.dispatch.signal = sender("signal")
    return world


def matches(expected, before, after):
    """Exactly one record of the expected kind changed as specified, nothing was removed."""
    changed = {key: record for key, record in after.items() if before.get(key) != record}
    if before.keys() - after.keys() or len(changed) != 1:
        return False
    (key, record), ((kind, fields),) = *changed.items(), expected.items()
    return key.startswith(kind + "/") and all(
        re.fullmatch(pattern, str(record.get(name) or ""), re.IGNORECASE) for name, pattern in fields.items()
    )
