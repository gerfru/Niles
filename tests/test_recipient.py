"""The user sees who receives a message and chooses when several contacts match."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from niles.actions.contacts import ContactsAction
from niles.contact_store import ContactStore

from .test_core import _make_agent

CHAT = "web-user-42"
ANNA_B = {"id": 1, "full_name": "Anna Berger", "email": None}
ANNA_H = {"id": 2, "full_name": "Anna Huber", "email": None}
PHONES = {1: "+43 664 0000001", 2: "0664 0000002"}


def _agent(*contacts, phones=PHONES):
    async def fetch(sql, *args):
        if "SELECT type, number" in sql:
            return [{"type": "mobile", "number": phones[args[0]]}] if args[0] in phones else []
        if "contact_phones" in sql:
            return [{"full_name": c["full_name"], "number": phones[c["id"]]} for c in contacts if c["id"] in phones]
        empty = dict.fromkeys(("phone_mobile", "phone_primary", "phone_work"))
        return [empty | c for c in contacts]

    agent = _make_agent()
    ctx = agent._ctx
    ctx.contacts = ContactsAction(ContactStore(AsyncMock(fetch=fetch)))
    ctx.config.feature_whatsapp_send_others = ctx.config.feature_signal_send_others = True
    ctx.config.signal_phone_number = "+436649999999"
    ctx.signal = ctx.dispatch.signal = AsyncMock()
    ctx.signal.send_message.return_value = ctx.whatsapp.send_message.return_value = {"status": "sent"}
    return agent


async def _call(agent, tool, /, **args):
    function = SimpleNamespace(name=tool, arguments=json.dumps(args))
    return await agent._execute_tool_call(SimpleNamespace(id="c", function=function), CHAT)


@pytest.mark.parametrize("tool", ["send_whatsapp", "send_signal"])
@pytest.mark.parametrize("to", ["Anna", "0664 0000001", "+436640000001"])
async def test_preview_shows_full_name_and_number(tool, to):
    agent = _agent(ANNA_B)
    preview = (await _call(agent, tool, to=to, text="Hallo"))["confirm"]
    assert "An: Anna Berger (+436640000001)\n" in preview


@pytest.mark.parametrize("tool", ["send_whatsapp", "send_signal"])
async def test_preview_marks_unknown_number(tool):
    preview = (await _call(_agent(ANNA_B), tool, to="+436640000009", text="Hallo"))["confirm"]
    assert "An: unbekannter Kontakt (+436640000009)\n" in preview


@pytest.mark.parametrize("tool", ["send_whatsapp", "send_signal"])
async def test_several_matches_ask_before_sending(tool):
    agent = _agent(ANNA_B, ANNA_H)
    question = (await _call(agent, tool, to="Anna", text="Hallo"))["choose_phone"]
    assert "1. Anna Berger: +436640000001" in question and "2. Anna Huber: +436640000002" in question
    assert not agent._ctx._pending_confirmations
    preview = await agent._ctx.handle_phone_choice(CHAT, "2")
    assert "An: Anna Huber (+436640000002)\nText: Hallo\n" in preview
    used, unused = agent._ctx.whatsapp, agent._ctx.signal
    if tool == "send_signal":
        used, unused = unused, used
    used.send_message.assert_not_called()
    assert "gesendet" in await agent._ctx.handle_confirmation(CHAT, "ja")
    assert used.send_message.await_args.kwargs["to"].lstrip("+") == "436640000002"
    unused.send_message.assert_not_called()


@pytest.mark.parametrize(
    ("tool", "arg"),
    [("find_contact", "name"), ("get_whatsapp_messages", "contact"), ("get_signal_messages", "contact")],
)
async def test_several_matches_ask_before_reading(tool, arg):
    agent = _agent(ANNA_B, ANNA_H)
    question = (await _call(agent, tool, **{arg: "Anna"}))["choose_phone"]
    assert "Anna Berger" in question and "Anna Huber" in question
    agent._ctx.whatsapp.fetch_messages.assert_not_called()


@pytest.mark.parametrize("name", ["Anna Berger", "berger anna"])
async def test_exact_name_needs_no_question(name):
    other = {**ANNA_H, "full_name": "Anna Bergermann"}
    preview = (await _call(_agent(ANNA_B, other), "send_whatsapp", to=name, text="Hallo"))["confirm"]
    assert "An: Anna Berger (+436640000001)" in preview


async def test_same_contact_from_two_address_books_needs_no_question():
    agent = _agent(ANNA_B, {**ANNA_B, "id": 2}, phones={1: "+43 664 0000001", 2: "0664 0000001"})
    assert "confirm" in await _call(agent, "send_whatsapp", to="Anna", text="Hallo")


async def test_same_name_with_different_numbers_asks():
    agent = _agent(ANNA_B, {**ANNA_B, "id": 2})
    assert "choose_phone" in await _call(agent, "send_whatsapp", to="Anna Berger", text="Hallo")


async def test_long_list_says_that_matches_are_missing():
    contacts = [{"id": i, "full_name": f"Anna {i:02}", "email": None} for i in range(11)]
    agent = _agent(*contacts, phones={i: f"+4366400000{i:02}" for i in range(11)})
    question = (await _call(agent, "send_whatsapp", to="Anna", text="Hallo"))["choose_phone"]
    assert "10. Anna 09" in question and "Anna 10" not in question and "weitere" in question


async def test_matches_without_a_number_are_an_error():
    result = await _call(_agent(ANNA_B, ANNA_H, phones={}), "send_whatsapp", to="Anna", text="Hallo")
    assert "keine Telefonnummer" in result["error"]
