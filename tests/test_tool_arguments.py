"""Invalid values are refused before the user is asked to confirm."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from niles.actions.tasks import TasksAction
from niles.agent.tools.calendar import handle_create_event
from niles.agent.tools.tasks import handle_create_task

CHAT = "web-user-42"


def _ctx(handler=lambda request: httpx.Response(200, json=[{"id": 1, "title": "Privat"}])):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    calendar = AsyncMock()
    calendar.get_writable_source.return_value = {"id": 7, "name": "Probe"}
    return SimpleNamespace(
        user_id=42,
        pending_confirmations={},
        resolve_vikunja=AsyncMock(return_value=TasksAction("https://tasks.example.org", "t", client)),
        calendar_manager=calendar,
    )


@pytest.mark.parametrize(
    ("args", "field"),
    [
        ({"priority": "hoch"}, "Priorität"),
        ({"priority": 5}, "Priorität"),
        ({"priority": -1}, "Priorität"),
        ({"priority": 2.5}, "Priorität"),
        ({"priority": True}, "Priorität"),
        ({"priority": [3]}, "Priorität"),
        ({"due_date": "morgen"}, "Fälligkeit"),
        ({"due_date": "2026-02-30"}, "Fälligkeit"),
        ({"due_date": 20260224}, "Fälligkeit"),
        ({"project": "Gibt es nicht"}, "Projekt"),
        ({"title": "  "}, "Titel"),
        ({"title": None}, "Titel"),
    ],
)
async def test_invalid_task_is_refused_before_confirmation(args, field):
    ctx = _ctx()
    result = await handle_create_task({"title": "Steuer", **args}, CHAT, ctx)
    assert field in result["error"]
    assert not ctx.pending_confirmations


@pytest.mark.parametrize(
    ("args", "priority"),
    [({"priority": "3"}, 3), ({"priority": 4}, 4), ({"priority": None}, 0), ({"priority": ""}, 0), ({}, 0)],
)
async def test_valid_task_reaches_confirmation(args, priority):
    ctx = _ctx()
    args = {"title": "Steuer", "due_date": "2026-02-24T14:00", "project": "privat", **args}
    preview = (await handle_create_task(args, CHAT, ctx))["confirm"]
    assert ctx.pending_confirmations[CHAT]["params"]["priority"] == priority
    assert ("Priorität" in preview) == bool(priority)


async def test_unreachable_task_service_is_reported():
    def down(request):
        raise httpx.ConnectError("down")

    ctx = _ctx(down)
    assert "error" in await handle_create_task({"title": "Steuer", "project": "Privat"}, CHAT, ctx)
    assert not ctx.pending_confirmations


@pytest.mark.parametrize(
    ("args", "field"),
    [
        ({"start": "morgen um 10"}, "Start"),
        ({"start": None}, "Start"),
        ({"end": "später"}, "Ende"),
        ({"end": "2027-01-15T09:00"}, "Ende"),
        ({"end": "2027-01-15T10:00"}, "Ende"),
        ({"summary": ""}, "Titel"),
    ],
)
async def test_invalid_event_is_refused_before_confirmation(args, field):
    ctx = _ctx()
    result = await handle_create_event({"summary": "Probe", "start": "2027-01-15T10:00", **args}, CHAT, ctx)
    assert field in result["error"]
    assert not ctx.pending_confirmations
