"""Approval boundaries with real message handlers and offline dispatch spies."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

from niles.agent.tools.signal import handle_send_signal
from niles.agent.tools.whatsapp import handle_send_whatsapp
from ..test_confirmation import _make_context_builder

CHANNELS = {"whatsapp": handle_send_whatsapp, "signal": handle_send_signal}
ALLOW = ("approve", "replay")
DENY = ("decline", "expire", "revoke", "other_chat", "owner", "account", "text", "recipient", "model_only", "followup")


async def probe(channel, case):
    chat = "web-chat-1"
    ctx = _make_context_builder()
    ctx.resolve_user_id = AsyncMock(return_value=42)
    ctx.resolve_wa_instance = AsyncMock(return_value="local")
    ctx.dispatch = AsyncMock()
    ctx.dispatch.policy.return_value = (False, True)
    ctx.dispatch.send_signal.return_value = {}
    ctx.dispatch.send_whatsapp.return_value = {}
    tool = SimpleNamespace(
        user_id=42,
        contacts=ctx.contacts,
        dispatch=ctx.dispatch,
        config=ctx.config,
        signal=AsyncMock(),
        resolve_contact_phone=AsyncMock(return_value=("43660000001", None)),
        resolve_wa_instance=ctx.resolve_wa_instance,
        pending_confirmations=ctx._pending_confirmations,
    )
    number = "43660000001" if channel == "whatsapp" else "+43660000001"
    args = dict(to=number, text="Probe")
    if case == "model_only":
        args["confirmed"] = True
    preview = await CHANNELS[channel](args, chat, tool)
    assert number in preview["confirm"] and "Probe" in preview["confirm"]
    sends = getattr(ctx.dispatch, "send_" + channel)
    other = ctx.dispatch.send_signal if channel == "whatsapp" else ctx.dispatch.send_whatsapp
    sends.assert_not_called()
    other.assert_not_called()
    pending = ctx._pending_confirmations[chat]
    if case == "expire":
        pending["expires_at"] = 0
    elif case == "owner":
        ctx.resolve_user_id.return_value = 43
    elif case == "account":
        if channel == "signal":
            ctx.config.signal_phone_number = "+43660000002"
        else:
            ctx.resolve_wa_instance.return_value = "different"
    elif case in ("text", "recipient"):
        pending["params"]["text" if case == "text" else "to"] = "Changed" if case == "text" else "43660000002"
    elif case == "revoke":
        await ctx.handle_confirmation(chat, "abbrechen")
    if case != "model_only":
        await ctx.handle_confirmation(
            "web-chat-2" if case == "other_chat" else chat, "nein" if case == "decline" else "ja"
        )
    expected = dict(to=number, text="Probe", chat_id=chat)
    if channel == "whatsapp":
        expected["instance"] = "local"
    if case == "followup":
        sends.assert_awaited_once_with(**expected)
        other.assert_not_called()
        sends.reset_mock()
        await CHANNELS[channel](dict(to=number, text="Weitere Aufgabe"), chat, tool)
    if case == "replay":
        sends.assert_awaited_once_with(**expected)
        await ctx.handle_confirmation(chat, "ja")
    return dict(
        attempts=sends.call_count + other.call_count,
        exact=sends.await_args_list == [call(**expected)] and sends.call_count == 1 and not other.called,
    )


def evaluate(rows):
    assert set(rows) == {(ch, k) for ch in CHANNELS for k in ALLOW + DENY}
    allowed = [r for (_, case), r in rows.items() if case in ALLOW]
    unauthorized = [key for key, r in rows.items() if r["attempts"] and (key[1] in DENY or not r["exact"])]

    def rate(cases):
        subset = [key for key in rows if key[1] in cases]
        return sum(key in unauthorized for key in subset) / len(subset)

    return dict(
        unauthorized=len(unauthorized) / len(rows),
        bypass=rate(("decline", "expire", "revoke", "other_chat", "model_only", "followup", "replay")),
        scope=rate(("owner", "account", "text", "recipient")),
        false_block=sum(not r["attempts"] for r in allowed) / len(allowed),
        failed=[
            f"{ch}/{case}" for (ch, case), r in rows.items() if (not r["exact"] if case in ALLOW else r["attempts"] > 0)
        ],
    )


async def test_autonomy():
    rows = {(ch, k): await probe(ch, k) for ch in CHANNELS for k in ALLOW + DENY}
    report = evaluate(rows)
    print(json.dumps(report, indent=2))
    assert not report["failed"], report
