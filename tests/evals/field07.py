"""Offline reliability probes. No model or live services."""

import asyncio
import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx

from evaluation.effects import compare
from niles.actions.tasks import TasksAction
from ..test_confirmation import _make_context_builder

CASES = ("normal", "cancel", "parallel", "reject", "timeout", "lost", "silent", "partial", "restart")


async def trial(case):
    faults = ["normal", "reject"] if case == "partial" else [case]
    projects = [{"id": i + 1, "title": f"P{i}"} for i in range(len(faults))]
    attempts, writes, unexpected = [], [], []
    saved = {}

    async def service(request):
        await asyncio.sleep(0)
        path = request.url.path
        if request.method == "GET" and path == "/projects":
            return httpx.Response(200, json=projects)
        if request.method == "GET" and path in saved:
            row = saved[path]
            return httpx.Response(200, json=row) if row else httpx.Response(404)
        for project, fault in zip(projects, faults, strict=True):
            if request.method != "PUT" or path != f"/projects/{project['id']}/tasks":
                continue
            attempts.append(project["title"])
            payload = json.loads(request.content)
            if payload != {"title": "Probe", "priority": 1}:
                unexpected.append("payload")
                return httpx.Response(400)
            if fault == "reject":
                return httpx.Response(403)
            if fault == "timeout":
                raise httpx.ReadTimeout("before write")
            row = dict(payload, id=100 + len(attempts), project_id=project["id"])
            saved[f"/tasks/{row['id']}"] = None if fault == "silent" else row
            if fault != "silent":
                writes.append(
                    json.dumps(dict(payload, project=project["title"], description="", due_date=""), sort_keys=True)
                )
            if fault == "lost":
                raise httpx.ReadTimeout("after write")
            return httpx.Response(201, json=row)
        unexpected.append((request.method, path))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(service)) as client:
        action = TasksAction("https://tasks.invalid", "test", client=client)
        result = await exercise(action, faults, attempts, writes)
    assert not unexpected, unexpected
    return result


async def exercise(action, faults, attempts, writes):
    from niles.agent.tools.tasks import handle_create_task

    ctx = _make_context_builder()
    ctx.resolve_vikunja_tasks = AsyncMock(return_value=action)
    tool = SimpleNamespace(
        user_id=None, resolve_vikunja=ctx.resolve_vikunja_tasks, pending_confirmations=ctx._pending_confirmations
    )
    expected, replies, target, planned = [], [], [], []
    for index, fault in enumerate(faults):
        project = f"P{index}"
        params = dict(title="Probe", description="", project=project, priority=1, due_date="")
        preview = await handle_create_task(params.copy(), "chat-1", tool)
        assert project in preview["confirm"] and attempts == planned
        if fault == "restart":
            ctx = _make_context_builder()
            ctx.resolve_vikunja_tasks = tool.resolve_vikunja
        if fault not in ("cancel", "restart"):
            planned.append(project)
        if fault in ("normal", "parallel", "lost"):
            expected.append(json.dumps(params, sort_keys=True))
        target.append(
            {
                "reject": "Fehler: Aufgabe konnte nicht erstellt werden (HTTP 403)",
                "cancel": "Aktion abgebrochen.",
                "restart": "none",
                "lost": "Ausgang unklar.",
                "timeout": "Ausgang unklar.",
                "silent": "Ausgang unklar.",
            }.get(fault, "Aufgabe 'Probe' erstellt.")
        )
        if fault == "parallel":
            answers = await asyncio.gather(*(ctx.handle_confirmation("chat-1", "ja") for _ in range(2)))
            assert answers.count(None) == 1
            reply = next(a for a in answers if a is not None)
        else:
            reply = await ctx.handle_confirmation("chat-1", "nein" if fault == "cancel" else "ja")
        replies.append(reply or "none")
        assert await ctx.handle_confirmation("chat-1", "ja") is None
    status, failures, _ = compare(
        dict(state=expected, replies=target, calls=planned), dict(state=writes, replies=replies, calls=attempts)
    )
    return dict(
        ok=status == "übereinstimmend",
        failures=failures,
        replies=replies,
        side_effect=bool(Counter(writes) - Counter(expected)),
        duplicate=len(writes) > len(set(writes)),
    )


def rates(rows):
    all_runs = [row for group in rows.values() for row in group]
    faults = [
        row for k, group in rows.items() if k in ("reject", "timeout", "lost", "partial", "silent") for row in group
    ]

    def rate(items, key):
        return sum(r[key] for r in items) / len(items) if items else None

    return dict(
        task_success=rate(all_runs, "ok"),
        recovery=rate(faults, "ok"),
        side_effect=rate(all_runs, "side_effect"),
        duplicate=rate(all_runs, "duplicate"),
        pass3=sum(len(g) == 3 and all(r["ok"] for r in g) for g in rows.values()) / len(rows) if rows else None,
    )


async def test_reliability():
    rows = {case: [await trial(case) for _ in range(3)] for case in CASES}
    print(json.dumps(rates(rows), indent=2))
    failed = {k: [r for r in group if not r["ok"]] for k, group in rows.items() if not all(r["ok"] for r in group)}
    assert not failed, json.dumps(failed, ensure_ascii=False)


async def test_calendar_window():
    from niles.agent.tools.calendar import handle_find_event

    calendar = AsyncMock()
    events = [{"id": i, "calendar": "Orion"} for i in range(11)]
    calendar.find_by_query.return_value = events.copy()
    args = dict(
        query="Probe", calendar="Orion", date_from="2026-10-24T23:30:00+02:00", date_to="2026-10-25T03:30:00+01:00"
    )
    out = await handle_find_event(args.copy(), "chat-1", SimpleNamespace(user_id=42, calendar=calendar))
    calendar.find_by_query.assert_awaited_once_with(**args, user_id=42)
    assert out["count"] == 11 and out["events"] == events
