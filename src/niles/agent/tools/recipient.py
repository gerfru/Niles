# SPDX-License-Identifier: AGPL-3.0-only
"""Recipient display and choice shared by the WhatsApp and Signal tools."""

import time
from collections.abc import Sequence

from ...types import ContactInfo
from . import ToolContext


async def recipient_label(ctx: ToolContext, number: str, is_self: bool) -> str:
    """Name the owner of the number that will be used, not what the model called them."""
    names = await ctx.contacts.names_for_phone(number, user_id=ctx.user_id)
    return f"{names or ('du selbst' if is_self else 'unbekannter Kontakt')} (+{number.lstrip('+')})"


def ask_number(
    ctx: ToolContext, chat_id: str, action: str, text: str, contacts: Sequence[ContactInfo], *, more: bool = False
) -> dict:
    """Let the user pick one number of one or several contacts."""
    phones = [
        {**phone, "contact_name": contact["full_name"]}
        for contact in contacts
        for phone in contact["phones"] or ([{"type": "", "number": contact["phone"]}] if contact["phone"] else [])
    ]
    if not phones:
        return {"error": "Die passenden Kontakte haben keine Telefonnummer"}
    ctx.pending_phone_choices[chat_id] = {
        "action": action,
        "phones": phones,
        "text": text,
        "owner_id": ctx.user_id,
        "expires_at": time.monotonic() + 300,
    }
    lines = ["An welche Nummer soll ich senden? Antworte mit der Zahl."]
    for i, phone in enumerate(phones, 1):
        kind = f" ({phone['type']})" if phone["type"] else ""
        lines.append(f"{i}. {phone['contact_name']}: +{phone['number']}{kind}")
    if more:
        lines.append("Es gibt weitere Treffer. Nenne dafür den vollständigen Namen.")
    return {"choose_phone": "\n".join(lines)}
