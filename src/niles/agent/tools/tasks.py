# SPDX-License-Identifier: AGPL-3.0-only
"""Vikunja task tools: list_tasks, create_task, complete_task."""

import time

import httpx

from ...actions.tasks import parse_due_date, parse_priority
from . import ToolContext, register_tool

_VIKUNJA_NOT_CONFIGURED = "Aufgaben nicht konfiguriert. Bitte Vikunja-Token in den Einstellungen hinterlegen."


@register_tool("list_tasks")
async def handle_list_tasks(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    tasks_action = await ctx.resolve_vikunja(chat_id)
    if not tasks_action:
        return {"error": _VIKUNJA_NOT_CONFIGURED}
    tasks = await tasks_action.list_tasks(
        project=args.get("project", ""),
        include_done=args.get("include_done", False),
    )
    if tasks:
        return {"tasks": tasks, "count": len(tasks)}
    return {"error": "Keine Aufgaben gefunden"}


@register_tool("create_task")
async def handle_create_task(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    tasks_action = await ctx.resolve_vikunja(chat_id)
    if not tasks_action:
        return {"error": _VIKUNJA_NOT_CONFIGURED}
    params = {
        "title": args["title"],
        "description": args.get("description") or "",
        "due_date": args.get("due_date") or "",
        "project": args.get("project") or "",
    }
    if not isinstance(params["title"], str) or not params["title"].strip():
        return {"error": "Titel fehlt."}
    try:
        params["priority"] = parse_priority(args.get("priority"))
        parse_due_date(params["due_date"])
        if params["project"] and not await tasks_action.find_project_by_name(str(params["project"])):
            return {"error": f"Projekt '{params['project']}' nicht gefunden"}
    except ValueError as exc:
        return {"error": str(exc)}
    except httpx.HTTPError:
        return {"error": "Der Aufgabendienst ist nicht erreichbar."}
    ctx.pending_confirmations[chat_id] = {
        "action": "create_task",
        "owner_id": ctx.user_id,
        "params": params,
        "expires_at": time.monotonic() + 300,
    }
    details = [f"Aufgabe: {params['title']}"]
    for label, key in (
        ("Beschreibung", "description"),
        ("Fällig", "due_date"),
        ("Priorität", "priority"),
        ("Projekt", "project"),
    ):
        if params[key]:
            details.append(f"{label}: {params[key]}")
    return {"confirm": "Soll ich diese Aufgabe erstellen?\n" + "\n".join(details) + "\n\nAntworte mit ja oder nein."}


@register_tool("complete_task")
async def handle_complete_task(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    tasks_action = await ctx.resolve_vikunja(chat_id)
    if not tasks_action:
        return {"error": _VIKUNJA_NOT_CONFIGURED}
    found = await tasks_action.find_task(title=args["title"])
    if "error" in found:
        return found
    if not found.get("id") or not found.get("project_id"):
        return {"error": "Aufgabe oder Projekt nicht eindeutig."}
    matched_title = found["title"]
    display = f"Aufgabe '{matched_title}' (Projekt {found['project_id']}, ID {found['id']}) als erledigt markieren"
    ctx.pending_confirmations[chat_id] = {
        "action": "complete_task",
        "owner_id": ctx.user_id,
        "params": {"title": matched_title, "expected_id": found["id"], "project_id": found["project_id"]},
        "display": display,
        "expires_at": time.monotonic() + 300,
    }
    return {"confirm": f"{display} — ok?"}
