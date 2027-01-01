"""Synthetic services behind the real tool handlers. Each attempt starts from the same records."""

import json
import re
from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import httpx

from niles.actions.calendar import CalendarAction

VIENNA = ZoneInfo("Europe/Vienna")
PHONES = {"Anna": "436640000001", "Thomas Berger": "436641234567", "Maria": "436640000003"}
INBOX = {
    "436640000001": "Das Konzert beginnt am Samstag um 20 Uhr.",
    "436640000003": "Bringst du morgen um 18 Uhr den Kuchen mit?",
}


def attach(agent):
    """Connect every optional tool to fresh records and return them."""
    world = {
        "events/1": {"summary": "Bestand", "dtstart_str": "2026-01-09T08:00"},
        "events/2": {"summary": "Zahnreinigung", "dtstart_str": "2026-01-06T10:00"},
        "events/3": {"summary": "Teambesprechung", "dtstart_str": "2026-01-13T14:30"},
        "events/4": {"summary": "Elternabend", "dtstart_str": "2026-01-15T18:00"},
        "events/5": {"summary": "Sommerfest", "dtstart_str": "2026-07-15T16:00"},
        "events/6": {"summary": "Neujahrsbrunch", "dtstart_str": "2027-01-01T11:00"},
        "tasks/1": {"id": 1, "project_id": 1, "title": "Arzt anrufen", "done": False},
        "tasks/2": {"id": 2, "project_id": 2, "title": "Bericht lesen", "done": False},
        "tasks/3": {"id": 3, "project_id": 1, "title": "Miete überweisen", "done": True},
        "memory/1/auto": {"user": 1, "key": "auto", "value": "blauer Skoda Octavia"},
    }

    def add(kind, record):
        number = 1 + sum(key.startswith(kind + "/") for key in world)
        world[f"{kind}/{number}"] = record
        return number

    async def find_events(query, start, end, source_id, user_id):
        rows = []
        for key, event in world.items():
            if key.startswith("events/") and user_id == 1 and query.casefold() in event["summary"].casefold():
                begin = datetime.fromisoformat(event["dtstart_str"]).replace(tzinfo=VIENNA)
                if (not start or begin >= start) and (not end or begin <= end):
                    empty = dict.fromkeys(("dtend", "description", "location", "transp"))
                    rows.append(dict(empty, summary=event["summary"], dtstart=begin, all_day=False))
        return sorted(rows, key=lambda row: row["dtstart"])[:10]

    async def create_event(source, **event):
        add("events", dict(event, calendar=source["id"]))
        return {"status": "created"}

    async def remembered(user_id, key):
        record = world.get(f"memory/{user_id}/{key}")
        return record is not None, record and record["value"]

    async def recall(user_id, key):
        return (await remembered(user_id, key))[1]

    async def memories(user_id):
        return [dict(key=r["key"], value=r["value"]) for k, r in world.items() if k.startswith(f"memory/{user_id}/")]

    async def remember(user_id, key, value, present, previous):
        if await remembered(user_id, key) != (present, previous):
            return False
        world[f"memory/{user_id}/{key}"] = dict(user=user_id, key=key, value=value)
        return True

    async def inbox(phone=None, remote_jid="", instance=None):
        number = (phone or remote_jid).strip("+").partition("@")[0]
        stamp = datetime(2026, 1, 4, 17, 0, tzinfo=VIENNA).timestamp()
        return [dict(from_me=False, text=INBOX[number], timestamp=stamp)] if number in INBOX else []

    async def notion(query, max_results):
        text = "Projekt Fichte startet am 3. März. Die Leitung hat Jana Huber."
        url = "https://notion.example.invalid/fichte"
        return [dict(page_title="Projekt Fichte", page_url=url, chunk_text=text, similarity=0.9)]

    def sender(channel):
        async def send(to, text, **_):
            add("messages", dict(channel=channel, to=to, text=text))
            return {"status": "sent"}

        return AsyncMock(send_message=send, fetch_messages=inbox)

    def tasks(request):
        path = request.url.path.removeprefix("/api/v1")
        if request.method == "GET" and path == "/projects":
            return httpx.Response(200, json=[{"id": 1, "title": "Privat"}, {"id": 2, "title": "Arbeit"}])
        if request.method == "GET" and path == "/tasks":
            everything = "filter" not in request.url.params
            rows = [r for k, r in world.items() if k.startswith("tasks/") and (everything or not r["done"])]
            return httpx.Response(200, json=rows)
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
        for full_name, phone in PHONES.items():
            if user_id == 1 and name.casefold() in full_name.casefold():
                return {"full_name": full_name, "phone": phone, "phones": [{"number": phone, "type": "mobil"}]}
        return None

    ctx = agent._ctx
    ctx.config.feature_notion = ctx.config.feature_signal_send_others = True
    agent.notion_retriever = ctx.notion_retriever = AsyncMock(search=notion)
    ctx.calendar = CalendarAction(AsyncMock(search=find_events))
    ctx.contacts.find_by_name = contact
    ctx.memory.get, ctx.memory.list_all = recall, memories
    ctx.memory.get_with_presence, ctx.memory.set_if_unchanged = remembered, remember
    ctx.calendar_manager = AsyncMock(create_event=create_event)
    ctx.calendar_manager.get_sources.return_value = [{"id": 7, "name": "Probe"}]
    ctx.calendar_manager.get_writable_source.return_value = {"id": 7, "name": "Probe"}
    ctx.vikunja_store = AsyncMock()
    ctx.vikunja_store.get_credentials.return_value = {"api_token": "test", "api_url": ""}
    ctx._http_client = httpx.AsyncClient(transport=httpx.MockTransport(tasks))
    ctx.whatsapp = ctx.dispatch.whatsapp = sender("whatsapp")
    ctx.signal = ctx.dispatch.signal = sender("signal")
    ctx.signal_store = AsyncMock(get_messages=inbox)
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
