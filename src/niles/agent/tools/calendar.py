# SPDX-License-Identifier: AGPL-3.0-only
"""Calendar tools: find_event and create_event."""

import logging
import time
from datetime import datetime

import httpx

from . import ToolContext, register_tool

logger = logging.getLogger(__name__)


@register_tool("find_event")
async def handle_find_event(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    if not ctx.calendar:
        return {"error": "Kalender ist nicht konfiguriert"}

    # Guard 1: small LLMs sometimes put a contact name into date_from
    # (e.g. find_event(date_from="mama") when they should use
    # find_contact).  Detect and redirect.
    date_from = args.get("date_from", "")
    date_to = args.get("date_to", "")
    _date_chars = set("0123456789-/.T:+Z ")
    for df in (date_from, date_to):
        if df and not set(df).issubset(_date_chars):
            # Looks like a name, not a date — treat as query instead
            logger.info("find_event: moving non-date value '%s' to query", df)
            if not args.get("query"):
                args["query"] = df
            if df == date_from:
                date_from = ""
            else:
                date_to = ""

    # Guard 2: small LLMs often confuse the user's name with a
    # calendar source name and pass it as filter on general date
    # queries.  Only honour the calendar filter when a search term
    # is present (e.g. birthday lookups).
    cal_filter = args.get("calendar", "")
    if cal_filter and not args.get("query"):
        logger.debug(
            "Dropping calendar filter '%s' on general date query",
            cal_filter,
        )
        cal_filter = ""

    events = await ctx.calendar.find_by_query(
        query=args.get("query", ""),
        date_from=date_from,
        date_to=date_to,
        calendar=cal_filter,
        user_id=ctx.user_id,
    )
    if events:
        result: dict = {"events": events, "count": len(events)}
        result["hinweis"] = "Nenne NUR diese Termine. Erfinde keine zusätzlichen Termine."
        return result
    return {"error": "Keine Termine gefunden"}


def _event_error(summary: object, start: object, end: object) -> str | None:
    """Explain the first invalid value, before the user is asked to confirm."""
    if not isinstance(summary, str) or not summary.strip():
        return "Titel fehlt."
    times = []
    for label, value in (("Start", start), ("Ende", end)):
        if label == "Ende" and not value:
            continue
        try:
            times.append(datetime.fromisoformat(value))  # type: ignore[arg-type]  # other types raise TypeError
        except TypeError, ValueError:
            return f"{label} ungültig. Erwartet: ISO-Zeit, z. B. 2026-02-24T14:00."
    # Times with and without an offset cannot be compared here.
    if len(times) == 2 and (times[0].tzinfo is None) == (times[1].tzinfo is None) and times[1] <= times[0]:
        return "Ende liegt nicht nach dem Start."
    return None


@register_tool("create_event")
async def handle_create_event(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    if not ctx.calendar_manager:
        return {"error": "Kalender ist nicht konfiguriert"}
    try:
        writable = await ctx.calendar_manager.get_writable_source(user_id=ctx.user_id)
        if not writable:
            return {"error": "Kein beschreibbarer Kalender konfiguriert"}

        # Store pending confirmation and ask user
        summary = args["summary"]
        start = args["start"]
        end = args.get("end", "")
        location = args.get("location", "")
        if error := _event_error(summary, start, end):
            return {"error": error}

        details = [
            f"Konto: {ctx.user_id}",
            f"Kalender: {writable.get('name') or writable['id']}",
            f"Titel: {summary}",
            f"Start: {start}",
        ]
        if end:
            details.append(f"Ende: {end}")
        if args.get("description"):
            details.append(f"Beschreibung: {args['description']}")
        if location:
            details.append(f"Ort: {location}")

        ctx.pending_confirmations[chat_id] = {
            "action": "create_event",
            "owner_id": ctx.user_id,
            "params": {
                "source": writable,
                "summary": summary,
                "dtstart_str": start,
                "dtend_str": end or None,
                "description": args.get("description", ""),
                "location": location,
            },
            "display": f"Termin: {summary} am {start}",
            "expires_at": time.monotonic() + 300,
        }
        return {
            "confirm": ("Soll ich diesen Termin erstellen?\n" + "\n".join(details) + "\n\nAntworte mit ja oder nein.")
        }
    except httpx.HTTPError as e:
        logger.error("HTTP error creating event: %s", e)
        return {"error": "Termin konnte nicht erstellt werden (Netzwerkfehler)"}
    except Exception as e:
        logger.error("Failed to create event: %s", e)
        return {"error": "Termin konnte nicht erstellt werden"}
