# SPDX-License-Identifier: AGPL-3.0-only
"""Briefing test route."""

import logging
import secrets
import time
from html import escape

from fastapi import Request, Response
from fastapi.responses import HTMLResponse

from ._core import _require_admin, router, templates
from ._deps import SessionDep, Briefing

logger = logging.getLogger(__name__)


@router.post("/api/briefing/test/{briefing_type}", response_class=HTMLResponse)
async def briefing_test(request: Request, auth: SessionDep, briefing_type: str, briefing: Briefing) -> Response:
    """Manually trigger a briefing (preview and confirm delivery)."""
    user, error = await _require_admin(request, auth)
    if error:
        return error

    if briefing_type not in ("daily", "weekly"):
        return templates.TemplateResponse(
            request,
            "fragments/toast.html",
            {
                "message": "Unbekannter Briefing-Typ",
                "toast_type": "error",
            },
        )

    from ...jobs.briefing import destination, send_daily_briefing, send_weekly_briefing

    if user is None:
        return Response(status_code=403)
    uid = user["uid"]
    token = (await request.form()).get("approval")
    if token is None:
        target = await destination(briefing)
        if not target or target.owner != uid:
            return HTMLResponse("Kein eigenes Versandziel verfügbar", status_code=403)
        nonce = secrets.token_urlsafe(32)
        briefing.pending[uid] = (nonce, briefing_type, target, time.monotonic() + 120)
        channels = []
        if target.whatsapp:
            channels.append(f"WhatsApp {target.whatsapp}")
        if target.signal:
            channels.append(f"Signal {target.signal}")
        label = "Tagesbriefing" if briefing_type == "daily" else "Wochenbriefing"
        return HTMLResponse(
            f'<form hx-post="/ui/api/briefing/test/{briefing_type}" hx-target="#toast-container" hx-swap="innerHTML">'
            f"<p>{label} für Konto {int(uid)} an {escape(', '.join(channels))} senden?</p>"
            f'<input type="hidden" name="approval" value="{nonce}">'
            '<button type="submit">Jetzt senden</button></form>',
            headers={"Cache-Control": "no-store"},
        )
    pending = briefing.pending.pop(uid, None)
    if not pending or pending[:2] != (token, briefing_type) or time.monotonic() >= pending[3]:
        return HTMLResponse("Freigabe ungültig oder abgelaufen", status_code=403)
    target = pending[2]

    try:
        if briefing_type == "daily":
            sent = await send_daily_briefing(briefing, expected=target)
        else:
            sent = await send_weekly_briefing(briefing, expected=target)
    except Exception:
        logger.warning("Manual briefing test failed")
        return templates.TemplateResponse(
            request,
            "fragments/toast.html",
            {
                "message": "Briefing fehlgeschlagen (siehe Logs)",
                "toast_type": "error",
            },
        )

    if not sent:
        return templates.TemplateResponse(
            request,
            "fragments/toast.html",
            {
                "message": "Briefing nicht gesendet",
                "toast_type": "error",
            },
        )

    return templates.TemplateResponse(
        request,
        "fragments/toast.html",
        {
            "message": f"{'Tages' if briefing_type == 'daily' else 'Wochen'}briefing gesendet",
            "toast_type": "success",
        },
    )
