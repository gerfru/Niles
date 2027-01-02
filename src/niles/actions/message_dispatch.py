# SPDX-License-Identifier: AGPL-3.0-only
"""Single owner of the outbound-messaging policy + send, for WhatsApp and Signal.

Previously the "resolve → self-check → feature-flag gate → send" invariant was
implemented three times (signal tool, whatsapp tool, confirmation replay), and
the replay path skipped the gate entirely. This component centralises the
**self-check + feature-flag gate + send** so the security-relevant rule
("don't message third parties unless enabled") lives in one place and is
re-applied at send time — including on confirmation replay.

Recipient *resolution* stays channel-specific in the tools (WhatsApp has a
multi-number disambiguation flow Signal does not).
"""

import logging
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..config import Settings
    from .signal import SignalAction
    from .whatsapp import WhatsAppAction

logger = logging.getLogger(__name__)

# Shown when sending to others is disabled by the feature flag.
SEND_OTHERS_DISABLED = (
    "Das Senden an andere Personen ist deaktiviert. Du kannst diese Funktion in den Einstellungen aktivieren."
)
SEND_UNCLEAR = (
    "Ausgang unklar. Die Nachricht kann angekommen sein. Bitte prüfe den Chat, bevor du sie noch einmal sendest."
)


def message_binding(chat_id: str, pending: dict) -> tuple:
    return (
        chat_id,
        pending["action"],
        pending.get("owner_id"),
        pending.get("sender"),
        tuple(sorted(pending["params"].items())),
        pending["expires_at"],
    )


def message_confirmation(chat_id: str, **pending: object) -> dict:
    pending["expires_at"] = time.monotonic() + 300
    pending["binding"] = message_binding(chat_id, pending)
    return pending


class MessageDispatch:
    """Outbound message policy + send for both channels."""

    def __init__(
        self,
        config: "Settings",
        whatsapp: "WhatsAppAction",
        signal: "SignalAction | None",
        *,
        get_own_phone_number: Callable[[str], Awaitable[str | None]],
    ) -> None:
        self.config = config
        self.whatsapp = whatsapp
        self.signal = signal
        self._get_own_phone_number = get_own_phone_number

    async def _wa_is_self(self, number: str, chat_id: str) -> bool:
        own = await self._get_own_phone_number(chat_id)
        if not own:
            return False
        normalized = number.replace("+", "").replace(" ", "")
        return normalized == own or (len(own) >= 8 and normalized.endswith(own))

    async def policy(self, channel: str, number: str, chat_id: str) -> tuple[bool, bool]:
        """Return (is_self, allowed) for sending *number* on *channel*.

        Own number is always allowed; others only when the channel's
        feature_*_send_others flag is set.
        """
        if channel == "whatsapp":
            is_self = await self._wa_is_self(number, chat_id)
            allowed = is_self or self.config.feature_whatsapp_send_others
        elif channel == "signal":
            is_self = number == self.config.signal_phone_number
            allowed = is_self or self.config.feature_signal_send_others
        else:
            raise ValueError(f"unknown channel: {channel}")
        return is_self, allowed

    async def send_whatsapp(self, *, to: str, text: str, instance: str | None, chat_id: str) -> dict:
        """Re-check the gate, then send. Returns the raw send result or an error dict."""
        _, allowed = await self.policy("whatsapp", to, chat_id)
        if not allowed:
            logger.info("send_whatsapp to others blocked by feature flag (at send)")
            return {"error": SEND_OTHERS_DISABLED}
        return await self.whatsapp.send_message(to=to, text=text, instance=instance)

    async def send_signal(self, *, to: str, text: str, chat_id: str = "") -> dict:
        """Re-check the gate, then send. Returns the raw send result or an error dict."""
        if self.signal is None:
            return {"error": "Signal ist nicht konfiguriert"}
        _, allowed = await self.policy("signal", to, chat_id)
        if not allowed:
            logger.info("send_signal to others blocked by feature flag (at send)")
            return {"error": SEND_OTHERS_DISABLED}
        return await self.signal.send_message(to=to, text=text)
