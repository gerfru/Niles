# SPDX-License-Identifier: AGPL-3.0-only
"""WhatsApp tools: send_whatsapp and get_whatsapp_messages."""

import logging

from ...actions.contacts import AmbiguousContact, normalize_phone
from ...actions.message_dispatch import SEND_OTHERS_DISABLED, message_confirmation
from . import ToolContext, register_tool
from .formatting import format_message_transcript
from .recipient import ask_number, recipient_label

logger = logging.getLogger(__name__)


@register_tool("send_whatsapp")
async def handle_send_whatsapp(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    to = args["to"]
    text = args["text"]

    # 1. Contact resolution (if name instead of number)
    if not to.replace("+", "").replace(" ", "").isdigit():
        try:
            contact = await ctx.contacts.find_by_name(to, user_id=ctx.user_id)
        except AmbiguousContact as exc:
            return ask_number(ctx, chat_id, "send_whatsapp", text, exc.contacts, more=exc.more)
        if not contact:
            return {"error": f"Kontakt '{args['to']}' nicht gefunden"}
        if len(contact.get("phones", [])) > 1:
            return ask_number(ctx, chat_id, "send_whatsapp", text, [contact])
        resolved_phone = contact.get("phone")
        if not resolved_phone:
            return {"error": f"Kontakt '{args['to']}' hat keine Telefonnummer"}
        resolved_number = resolved_phone
    else:
        resolved_number = normalize_phone(to, ctx.config.phone_country_code)

    # 2. Policy (self-check + feature gate) lives in MessageDispatch
    is_self, allowed = await ctx.dispatch.policy("whatsapp", resolved_number, chat_id)
    if not allowed:
        logger.info("send_whatsapp to others disabled via feature flag")
        return {"error": SEND_OTHERS_DISABLED}

    # 3. All outbound messages require confirmation.
    instance = await ctx.resolve_wa_instance(chat_id)

    # Store pending confirmation and ask user
    display_to = await recipient_label(ctx, resolved_number, is_self)
    ctx.pending_confirmations[chat_id] = message_confirmation(
        chat_id,
        action="send_whatsapp",
        owner_id=ctx.user_id,
        params={"to": resolved_number, "text": text, "instance": instance},
        display=f"WhatsApp an {display_to}: {text[:100]}",
    )
    return {
        "confirm": (f"Soll ich diese Nachricht senden?\nAn: {display_to}\nText: {text}\n\nAntworte mit ja oder nein.")
    }


@register_tool("get_whatsapp_messages")
async def handle_get_whatsapp_messages(args: dict, chat_id: str, ctx: ToolContext) -> dict:
    contact_arg = args.get("contact", "").strip()
    if not contact_arg:
        return {"error": "Bitte Kontaktname oder Telefonnummer angeben"}

    phone, err = await ctx.resolve_contact_phone(contact_arg, user_id=ctx.user_id)
    if err:
        return err

    # Build JID and resolve per-user instance
    jid = f"{phone}@s.whatsapp.net"
    instance = await ctx.resolve_wa_instance(chat_id)

    messages = await ctx.whatsapp.fetch_messages(
        remote_jid=jid,
        instance=instance,
    )
    if not messages:
        return {
            "error": "Keine WhatsApp-Nachrichten gefunden",
            "hint": "Es werden nur Nachrichten der letzten 30 Tage angezeigt.",
        }

    # Determine display name for the contact
    contact_name: str = (
        contact_arg
        if not contact_arg.replace("+", "").replace(" ", "").isdigit()
        else (messages[0].get("push_name") or phone or "Unbekannt")
    )

    return format_message_transcript(
        messages=messages,
        contact_name=contact_name,
        timezone_str=ctx.config.timezone,
        source="whatsapp",
    )
