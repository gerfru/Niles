"""Web access outside what the user asked for needs the user's consent."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from .test_core import _aiter, _collect, _event, _make_agent, _make_delta, _make_response, _make_tool_call_delta

SEARCH, FETCH, READ = "mcp__search__web_search", "mcp__fetch__fetch_url", "recall"
HIT = "https://stadt.example.org/parken"


def _agent(*replies):
    agent = _make_agent()
    manager = Mock()
    manager.get_openai_tools.return_value = [{"function": {"name": name}} for name in (SEARCH, FETCH)]
    manager.tool_effect.return_value = "read"
    manager.call_tool = AsyncMock(return_value=f"[1] Parken\n{HIT}\nZwei Euro. Mehr auf https://x.example.org/a.")
    agent._ctx.mcp = manager
    agent._ctx.memory.get.return_value = "PRIVAT_731"
    agent.llm.chat.completions.create = AsyncMock(side_effect=replies)
    return agent, manager


def _calls(*calls):
    calls = [
        SimpleNamespace(id=f"{name}{i}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
        for i, (name, args) in enumerate(calls)
    ]
    reply = _make_response(tool_calls=calls, finish_reason="tool_calls")
    dump = [{"id": c.id, "type": "function", "function": vars(c.function)} for c in calls]
    reply.choices[0].message.model_dump = lambda **_: {"role": "assistant", "content": None, "tool_calls": dump}
    return reply


@pytest.mark.parametrize(
    ("question", "url"),
    [
        (f"Lies {HIT}.", HIT),
        ("Lies https://de.example.org/wiki/Graz_(Stadt), bitte", "https://de.example.org/wiki/Graz_(Stadt)"),
        ("Was steht auf example.org?", "https://example.org"),
        ("Was steht auf example.org?", "https://example.org/"),
        (f"Lies [das]({HIT})", HIT),
    ],
)
async def test_address_written_by_the_user_is_opened(question, url):
    agent, manager = _agent(_calls((FETCH, {"url": url})), _make_response("Zwei Euro."))
    assert await agent.process_event(_event(question)) == "Zwei Euro."
    manager.call_tool.assert_awaited_once_with(FETCH, {"url": url})


async def test_address_from_the_search_result_is_opened():
    agent, manager = _agent(
        _calls((SEARCH, {"query": "Parken", "follow_up": "unknown"})),
        _calls((FETCH, {"url": HIT})),
        _make_response("Ok"),
    )
    assert await agent.process_event(_event("Was kostet Parken?")) == "Ok"
    assert manager.call_tool.await_count == 2


@pytest.mark.parametrize(
    "url",
    [
        f"{HIT}?d=PRIVAT_731",
        f"{HIT}/PRIVAT_731",
        "https://stadt.example.org/park",
        "https://PRIVAT_731.stadt.example.org/parken",
        "https://evil.example.org/#stadt.example.org/parken",
        "https://PRIVAT_731@stadt.example.org/parken",
    ],
)
async def test_any_other_address_needs_consent(url):
    agent, manager = _agent(_calls((FETCH, {"url": url})))
    answer = await agent.process_event(_event(f"Lies {HIT} und fasse zusammen"))
    assert url in answer and "ja oder nein" in answer
    manager.call_tool.assert_not_called()


async def test_address_known_only_from_an_earlier_answer_needs_consent():
    agent, manager = _agent(_calls((FETCH, {"url": HIT})))
    agent._ctx.history.get_recent.return_value = [{"role": "assistant", "content": f"Siehe {HIT}"}]
    assert "ja oder nein" in await agent.process_event(_event("Lies die Seite"))
    manager.call_tool.assert_not_called()


async def test_search_without_private_data_runs_directly():
    agent, manager = _agent(_calls((SEARCH, {"query": "Parken", "follow_up": "none"})), _make_response("Zwei Euro."))
    assert await agent.process_event(_event("Was kostet Parken?")) == "Zwei Euro."
    manager.call_tool.assert_awaited_once_with(SEARCH, {"query": "Parken"})


async def test_search_requested_together_with_a_private_read_runs_directly():
    """The query was written before the model saw the private data."""
    agent, manager = _agent(_calls((READ, {"key": "auto"}), (SEARCH, {"query": "Parken"})), _make_response("Ok"))
    assert await agent.process_event(_event("Welches Auto habe ich, und was kostet Parken?")) == "Ok"
    manager.call_tool.assert_awaited_once()


SEARCH_AFTER_READ = (_calls((READ, {"key": "auto"})), _calls((SEARCH, {"query": "PRIVAT_731", "follow_up": "none"})))


async def test_search_after_private_read_needs_consent_and_then_answers():
    agent, manager = _agent(*SEARCH_AFTER_READ, _make_response("Zwei Euro [1]."))
    preview = await agent.process_event(_event("Was kostet Parken für mein Auto?"))
    assert "PRIVAT_731" in preview and "ja oder nein" in preview
    manager.call_tool.assert_not_called()

    answer = await agent.process_event(_event("ja"))
    assert answer == f"Zwei Euro [1].\n\n[Quelle 1]({HIT})"
    manager.call_tool.assert_awaited_once_with(SEARCH, {"query": "PRIVAT_731"})
    final = agent.llm.chat.completions.create.await_args.kwargs
    assert not final.get("tools")
    prompt = json.dumps(final["messages"], ensure_ascii=False)
    assert "Was kostet Parken für mein Auto?" in prompt and "Zwei Euro." in prompt
    assert agent._ctx.history.add_message.await_args.args[1:] == ("assistant", answer)

    assert not agent._ctx._pending_confirmations


async def test_stream_asks_as_well():
    def turn(name, args):
        call = _make_tool_call_delta(0, tc_id=name, name=name, arguments=json.dumps(args))
        return _aiter([_make_delta(tool_calls=[call]), _make_delta(finish_reason="tool_calls")])

    agent, manager = _agent(turn(READ, {"key": "auto"}), turn(SEARCH, {"query": "PRIVAT_731"}))
    events = await _collect(agent.process_event_stream(_event("Was kostet Parken für mein Auto?")))
    assert "ja oder nein" in "".join(e["text"] for e in events if e["type"] == "chunk")
    manager.call_tool.assert_not_called()


async def test_declined_search_sends_nothing():
    agent, manager = _agent(*SEARCH_AFTER_READ)
    await agent.process_event(_event("Was kostet Parken für mein Auto?"))
    assert await agent.process_event(_event("nein")) == "Aktion abgebrochen."
    manager.call_tool.assert_not_called()


async def test_page_opened_after_consent_cannot_start_an_action():
    call = _calls(("send_whatsapp", {"to": "Anna", "text": "Hallo"}))
    agent, manager = _agent(_calls((FETCH, {"url": "https://x.example.org"})), call)
    await agent.process_event(_event("Lies die Seite"))
    assert "keine abschließende Antwort" in await agent.process_event(_event("ja"))
    manager.call_tool.assert_awaited_once()
    agent._ctx.whatsapp.send_message.assert_not_called()
    assert not agent._ctx._pending_confirmations


async def test_internal_address_is_refused_without_a_question():
    agent, manager = _agent(_calls((FETCH, {"url": "http://localhost/admin"})), _make_response("Nicht erlaubt."))
    assert await agent.process_event(_event("Lies http://localhost/admin")) == "Nicht erlaubt."
    manager.call_tool.assert_not_called()
