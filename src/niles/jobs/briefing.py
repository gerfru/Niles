# SPDX-License-Identifier: AGPL-3.0-only
"""Scheduled briefing jobs."""

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from niles.actions.briefing import BriefingGenerator
    from niles.config import Settings
    from niles.user_store import UserStore
    from niles.actions.signal import SignalAction
    from niles.actions.whatsapp import WhatsAppAction
    from niles.whatsapp_store import WhatsAppSessionStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Destination:
    owner: int
    whatsapp: str | None
    instance: str | None
    signal: str | None


@dataclass(frozen=True)
class BriefingDelivery:
    """Shared inputs for manual and scheduled briefings."""

    settings: "Settings"
    briefing_generator: "BriefingGenerator"
    wa_store: "WhatsAppSessionStore"
    whatsapp_action: "WhatsAppAction"
    signal_action: "SignalAction | None" = None
    user_store: "UserStore | None" = None
    pending: dict[int, tuple[str, str, Destination, float]] = field(default_factory=dict, compare=False, repr=False)


async def _get_connected_session(
    app_state: BriefingDelivery,
) -> tuple[str | None, str | None, int | None]:
    """Return (phone_number, instance_name, user_id) from a connected WhatsApp session.

    Queries the whatsapp_sessions table for any session with status='connected'.
    Returns (None, None, None) if no connected session exists.
    """
    try:
        row = await app_state.wa_store.get_briefing_session()
    except RuntimeError:
        logger.warning("Briefing: whatsapp_sessions nicht abrufbar")
        return None, None, None

    if not row or not row["phone_number"]:
        logger.info("Briefing: Keine verbundene WhatsApp-Session gefunden")
        return None, None, None

    return row["phone_number"], row["instance_name"], row["user_id"]


async def _send_via_whatsapp(app_state: BriefingDelivery, message: str, number: str, instance: str | None) -> bool:
    """Send briefing message via WhatsApp using pre-resolved session. Returns True on success."""
    try:
        result = await app_state.whatsapp_action.send_message(to=number, text=message, instance=instance)
        if not isinstance(result, dict) or not result or "error" in result or result.get("ok") is False:
            logger.warning("WhatsApp API did not accept briefing")
            return False
        logger.info("Briefing sent via WhatsApp")
        return True
    except Exception:
        logger.warning("Failed to send briefing via WhatsApp")
        return False


async def _send_via_signal(app_state: BriefingDelivery, message: str, number: str | None) -> bool:
    """Send briefing message via Signal. Returns True on success."""
    signal_action = app_state.signal_action
    if not signal_action or not number:
        logger.info("Briefing: Signal nicht konfiguriert")
        return False
    try:
        result = await signal_action.send_message(to=number, text=message)
        if "error" in result:
            logger.warning("Signal API rejected briefing delivery")
            return False
        logger.info("Briefing sent via Signal")
        return True
    except Exception:
        logger.warning("Failed to send briefing via Signal")
        return False


async def _send_briefing(
    app_state: BriefingDelivery,
    message: str,
    wa_number: str | None,
    wa_instance: str | None,
    *,
    target: Destination | None = None,
) -> bool:
    """Send a briefing message via the configured channel(s).

    Respects settings.briefing_channel: whatsapp | signal | both.
    Returns True if at least one channel succeeded.
    """
    signal = (
        target.signal
        if target
        else app_state.settings.signal_phone_number
        if app_state.settings.briefing_channel in ("signal", "both")
        else None
    )
    sent_any = False

    if wa_number and (target or app_state.settings.briefing_channel in ("whatsapp", "both")):
        if await _send_via_whatsapp(app_state, message, wa_number, wa_instance):
            sent_any = True

    if signal:
        if await _send_via_signal(app_state, message, signal):
            sent_any = True

    return sent_any


def _refresh_weather_coords(briefing: "BriefingGenerator", settings: "Settings") -> None:
    """Sync weather coordinates from current settings (may change at runtime)."""
    briefing.weather_latitude = settings.weather_latitude
    briefing.weather_longitude = settings.weather_longitude


async def destination(state: BriefingDelivery) -> Destination | None:
    """Never use another account's calendar for the deployment-wide Signal channel."""
    channel = state.settings.briefing_channel
    if channel not in ("whatsapp", "signal", "both"):
        return None
    number, instance, owner = (None, None, None) if channel == "signal" else await _get_connected_session(state)
    if number and (not owner or not instance):
        return None
    signal = None
    if channel in ("signal", "both") and state.settings.signal_phone_number and state.user_store:
        admin = await state.user_store.get_admin_user_id()
        if admin and (owner is None or owner == admin):
            owner, signal = admin, state.settings.signal_phone_number
    if not owner or not (number or signal):
        return None
    return Destination(owner, number, instance, signal)


async def _deliver(state: BriefingDelivery, period: str, expected: Destination | None) -> bool:
    try:
        target = await destination(state)
        if not target or (expected is not None and target != expected):
            return False
        generator = state.briefing_generator
        _refresh_weather_coords(generator, state.settings)
        generate = generator.generate_daily if period == "daily" else generator.generate_weekly
        message = await generate(user_id=target.owner)
        if await destination(state) != target:
            return False
        return await _send_briefing(state, message, target.whatsapp, target.instance, target=target)
    except Exception:
        logger.warning("Briefing generation or delivery failed")
        return False


async def send_daily_briefing(app_state: BriefingDelivery, *, expected: Destination | None = None) -> bool:
    return await _deliver(app_state, "daily", expected)


async def send_weekly_briefing(app_state: BriefingDelivery, *, expected: Destination | None = None) -> bool:
    return await _deliver(app_state, "weekly", expected)
