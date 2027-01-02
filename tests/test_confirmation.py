"""Tests for the tool confirmation pattern (prompt injection defense)."""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from niles.actions.message_dispatch import message_confirmation
from niles.config import Settings


def _make_settings(**overrides):
    defaults = dict(
        _env_file=None,
        postgres_password="test",
        evolution_api_key="test-api-key",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _make_context_builder(**overrides):
    """Create a ContextBuilder with minimal mocks."""
    from niles.agent.context import ContextBuilder

    defaults = dict(
        config=_make_settings(),
        contacts=AsyncMock(),
        whatsapp=AsyncMock(),
        memory=AsyncMock(),
        history=AsyncMock(),
        base_prompt="test prompt",
    )
    defaults.update(overrides)
    return ContextBuilder(**defaults)


class TestHandleConfirmation:
    """Test the confirmation flow in ContextBuilder."""

    async def test_no_pending_returns_none(self):
        ctx = _make_context_builder()
        result = await ctx.handle_confirmation("chat-1", "ja")
        assert result is None

    async def test_accept_executes_whatsapp(self):
        ctx = _make_context_builder()
        ctx.whatsapp.send_message.return_value = {"status": "sent"}
        ctx._pending_confirmations["chat-1"] = message_confirmation(
            "chat-1", action="send_whatsapp", params={"to": "436601234", "text": "Hello", "instance": None}
        )
        result = await ctx.handle_confirmation("chat-1", "ja")
        assert "gesendet" in result
        ctx.whatsapp.send_message.assert_called_once_with(to="436601234", text="Hello", instance=None)
        assert "chat-1" not in ctx._pending_confirmations

    async def test_accept_yes_also_works(self):
        ctx = _make_context_builder()
        ctx.whatsapp.send_message.return_value = {"status": "sent"}
        ctx._pending_confirmations["chat-1"] = message_confirmation(
            "chat-1", action="send_whatsapp", params={"to": "436601234", "text": "Hi", "instance": None}
        )
        result = await ctx.handle_confirmation("chat-1", "yes")
        assert "gesendet" in result

    async def test_reject_cancels(self):
        ctx = _make_context_builder()
        ctx._pending_confirmations["chat-1"] = {
            "action": "send_whatsapp",
            "params": {"to": "436601234", "text": "Hi", "instance": None},
            "display": "test",
            "expires_at": time.monotonic() + 300,
        }
        result = await ctx.handle_confirmation("chat-1", "nein")
        assert result == "Aktion abgebrochen."
        assert "chat-1" not in ctx._pending_confirmations

    async def test_reject_no_also_works(self):
        ctx = _make_context_builder()
        ctx._pending_confirmations["chat-1"] = {
            "action": "send_whatsapp",
            "params": {"to": "1234", "text": "X", "instance": None},
            "display": "test",
            "expires_at": time.monotonic() + 300,
        }
        result = await ctx.handle_confirmation("chat-1", "no")
        assert result == "Aktion abgebrochen."

    async def test_expired_acceptance_does_not_fall_through_to_model(self):
        ctx = _make_context_builder()
        ctx._pending_confirmations["chat-1"] = {
            "action": "send_whatsapp",
            "params": {"to": "1234", "text": "X", "instance": None},
            "display": "test",
            "expires_at": time.monotonic() - 1,  # already expired
        }
        result = await ctx.handle_confirmation("chat-1", "ja")
        assert "abgelaufen" in result
        ctx.whatsapp.send_message.assert_not_awaited()
        assert "chat-1" not in ctx._pending_confirmations

    async def test_unrecognized_input_clears_and_returns_none(self):
        ctx = _make_context_builder()
        ctx._pending_confirmations["chat-1"] = {
            "action": "send_whatsapp",
            "params": {"to": "1234", "text": "X", "instance": None},
            "display": "test",
            "expires_at": time.monotonic() + 300,
        }
        result = await ctx.handle_confirmation("chat-1", "Was meinst du?")
        assert result is None
        assert "chat-1" not in ctx._pending_confirmations

    async def test_signal_confirmation(self):
        signal_mock = AsyncMock()
        signal_mock.send_message.return_value = {"status": "sent"}
        # Sending to others must be enabled — the same gate is re-applied at replay.
        ctx = _make_context_builder(
            signal=signal_mock,
            config=_make_settings(feature_signal_send_others=True),
        )
        ctx._pending_confirmations["chat-1"] = message_confirmation(
            "chat-1", action="send_signal", params={"to": "+436601234", "text": "Signal msg"}
        )
        result = await ctx.handle_confirmation("chat-1", "ok")
        assert "gesendet" in result

    async def test_replay_re_applies_feature_gate(self):
        """Security (W12): the send-others gate is re-checked at confirmation
        replay, so a flag disabled after confirming blocks the send."""
        ctx = _make_context_builder(config=_make_settings(feature_whatsapp_send_others=False))
        ctx._pending_confirmations["chat-1"] = message_confirmation(
            "chat-1", action="send_whatsapp", params={"to": "436601234", "text": "Hi", "instance": None}
        )
        result = await ctx.handle_confirmation("chat-1", "ja")
        assert "Fehler beim Senden" in result
        ctx.whatsapp.send_message.assert_not_called()

    async def test_create_event_confirmation(self):
        cal_mgr = AsyncMock()
        cal_mgr.create_event.return_value = {"status": "created"}
        ctx = _make_context_builder(calendar_manager=cal_mgr)
        ctx._pending_confirmations["chat-1"] = {
            "action": "create_event",
            "params": {
                "source": {"id": 1, "name": "Test"},
                "summary": "Meeting",
                "dtstart_str": "2026-06-10T14:00",
                "dtend_str": None,
                "description": "",
                "location": "",
            },
            "display": "Termin: Meeting am 2026-06-10T14:00",
            "expires_at": time.monotonic() + 300,
        }
        result = await ctx.handle_confirmation("chat-1", "j")
        assert "erstellt" in result


class TestSendWhatsAppConfirmation:
    """Test that send_whatsapp returns confirmation instead of sending."""

    @pytest.fixture
    def ctx(self):
        from niles.agent.tools import ToolContext

        return ToolContext(
            config=_make_settings(feature_whatsapp_send_others=True),
            contacts=AsyncMock(),
            whatsapp=AsyncMock(),
            signal=None,
            signal_store=None,
            memory=AsyncMock(),
            calendar=None,
            calendar_manager=None,
            vikunja_store=None,
            wa_store=None,
            mcp=None,
            resolve_contact_phone=AsyncMock(return_value=("436601234", None)),
            resolve_wa_instance=AsyncMock(return_value=None),
            resolve_vikunja=AsyncMock(return_value=None),
            get_own_phone_number=AsyncMock(return_value="436609999"),
            pending_phone_choices={},
            pending_confirmations={},
        )

    async def test_sends_to_others_returns_confirm(self, ctx):
        from niles.agent.tools.whatsapp import handle_send_whatsapp

        result = await handle_send_whatsapp({"to": "436601234", "text": "Hello"}, "chat-1", ctx)
        assert "confirm" in result
        assert "chat-1" in ctx.pending_confirmations
        assert ctx.pending_confirmations["chat-1"]["action"] == "send_whatsapp"

    async def test_sends_to_self_requires_confirmation(self, ctx):
        from niles.agent.tools.whatsapp import handle_send_whatsapp

        # Own number matches
        ctx.get_own_phone_number = AsyncMock(return_value="436601234")
        result = await handle_send_whatsapp({"to": "436601234", "text": "Note to self"}, "chat-1", ctx)
        assert "confirm" in result
        assert ctx.pending_confirmations["chat-1"]["action"] == "send_whatsapp"
        ctx.whatsapp.send_message.assert_not_awaited()


class TestSendSignalConfirmation:
    """Test that send_signal returns confirmation instead of sending."""

    @pytest.mark.parametrize("to", ["+436601234", "+436609999"])
    async def test_send_requires_confirmation(self, to):
        from niles.agent.tools import ToolContext
        from niles.agent.tools.signal import handle_send_signal

        ctx = ToolContext(
            config=_make_settings(
                feature_signal_send_others=to != "+436609999",
                signal_phone_number="+436609999",
            ),
            contacts=AsyncMock(),
            whatsapp=AsyncMock(),
            signal=AsyncMock(),
            signal_store=None,
            memory=AsyncMock(),
            calendar=None,
            calendar_manager=None,
            vikunja_store=None,
            wa_store=None,
            mcp=None,
            resolve_contact_phone=AsyncMock(return_value=(to.lstrip("+"), None)),
            resolve_wa_instance=AsyncMock(return_value=None),
            resolve_vikunja=AsyncMock(return_value=None),
            get_own_phone_number=AsyncMock(return_value=None),
            pending_phone_choices={},
            pending_confirmations={},
        )
        result = await handle_send_signal({"to": to, "text": "Hello via Signal"}, "chat-1", ctx)
        assert "confirm" in result
        assert ctx.pending_confirmations["chat-1"]["action"] == "send_signal"
        ctx.signal.send_message.assert_not_awaited()
        builder = _make_context_builder(config=ctx.config, signal=ctx.signal)
        builder._pending_confirmations = ctx.pending_confirmations
        ctx.config.signal_phone_number = ""
        assert "Verbindung" in await builder.handle_confirmation("chat-1", "ja")
        ctx.signal.send_message.assert_not_awaited()


async def test_remember_confirmation_requires_same_owner_and_unchanged_value():
    from niles.agent.tools.memory import handle_remember

    memory = AsyncMock()
    memory.get_with_presence.return_value = (True, "old")
    tool_ctx = SimpleNamespace(user_id=42, memory=memory, pending_confirmations={})
    result = await handle_remember({"key": "city", "value": "new"}, "web-chat-1", tool_ctx)
    assert "Bisher: old" in result["confirm"]
    assert "Neu: new" in result["confirm"]
    memory.set_if_unchanged.assert_not_awaited()

    chats = AsyncMock()
    chats.active_owner.return_value = 42
    builder = _make_context_builder(memory=memory, chat_store=chats)
    builder._pending_confirmations = tool_ctx.pending_confirmations
    memory.set_if_unchanged.return_value = False
    assert "geändert" in await builder.handle_confirmation("web-chat-1", "ja")
    memory.set_if_unchanged.assert_awaited_once_with(42, "city", "new", True, "old")
    assert await builder.handle_confirmation("web-chat-1", "ja") is None

    await handle_remember({"key": "city", "value": "new"}, "web-chat-1", tool_ctx)
    chats.active_owner.return_value = None
    memory.set_if_unchanged.reset_mock()
    assert "Benutzerzuordnung" in await builder.handle_confirmation("web-chat-1", "ja")
    memory.set_if_unchanged.assert_not_awaited()


async def test_create_task_waits_for_confirmation_and_rechecks_credentials():
    from niles.agent.tools.tasks import handle_create_task

    action = AsyncMock()
    tool_ctx = SimpleNamespace(user_id=None, resolve_vikunja=AsyncMock(return_value=action), pending_confirmations={})
    result = await handle_create_task({"title": "Test"}, "chat-1", tool_ctx)
    assert "Test" in result["confirm"]
    action.create_task.assert_not_awaited()
    builder = _make_context_builder()
    builder.resolve_vikunja_tasks = AsyncMock(return_value=None)
    builder._pending_confirmations = tool_ctx.pending_confirmations
    assert "nicht konfiguriert" in await builder.handle_confirmation("chat-1", "ja")
    action.create_task.assert_not_awaited()


@pytest.mark.parametrize("uncertain", [False, True])
async def test_create_task_runs_only_once_after_confirmation(uncertain):
    from niles.agent.tools.tasks import handle_create_task

    action = AsyncMock()
    action.create_task.return_value = {"uncertain": True} if uncertain else {"created": True, "title": "Test"}
    tool_ctx = SimpleNamespace(user_id=None, resolve_vikunja=AsyncMock(return_value=action), pending_confirmations={})
    await handle_create_task({"title": "Test"}, "chat-1", tool_ctx)
    builder = _make_context_builder()
    builder.resolve_vikunja_tasks = AsyncMock(return_value=action)
    builder._pending_confirmations = tool_ctx.pending_confirmations
    reply = await builder.handle_confirmation("chat-1", "ja")
    assert reply == ("Ausgang unklar." if uncertain else "Aufgabe 'Test' erstellt.")
    assert await builder.handle_confirmation("chat-1", "ja") is None
    action.create_task.assert_awaited_once()


async def test_new_web_chat_identity_requires_active_owner():
    chats = AsyncMock()
    chats.active_owner.side_effect = [42, None]
    builder = _make_context_builder(chat_store=chats)
    assert await builder.resolve_user_id("web-chat-123") == 42
    assert await builder.resolve_user_id("web-chat-123") is None
    chats.active_owner.assert_awaited_with("web-chat-123")


@pytest.mark.parametrize("missing", ["owner_id", "expires_at"])
async def test_account_confirmation_requires_owner_and_expiry(missing):
    builder = _make_context_builder()
    pending = {"action": "create_task", "owner_id": 42, "expires_at": time.monotonic() + 300, "params": {}}
    del pending[missing]
    builder._pending_confirmations["web-user-42"] = pending
    builder._execute_confirmed_action = AsyncMock(return_value="executed")
    answer = await builder.handle_confirmation("web-user-42", "ja")
    builder._execute_confirmed_action.assert_not_awaited()
    assert answer and "executed" not in answer
    assert await builder.handle_confirmation("web-user-42", "ja") is None


async def test_confirmation_does_not_run_if_chat_owner_changes():
    chats = AsyncMock()
    chats.active_owner.return_value = 43
    builder = _make_context_builder(chat_store=chats)
    builder._pending_confirmations["web-chat-123"] = {
        "action": "create_task",
        "owner_id": 42,
        "params": {"title": "Test"},
        "expires_at": time.monotonic() + 300,
    }
    builder.resolve_vikunja_tasks = AsyncMock()
    assert "Benutzerzuordnung" in await builder.handle_confirmation("web-chat-123", "ja")
    builder.resolve_vikunja_tasks.assert_not_awaited()


async def test_phone_choice_requires_confirmation_and_rechecks_policy():
    builder = _make_context_builder(config=_make_settings(feature_whatsapp_send_others=True))
    builder._pending_phone_choices["chat-1"] = {
        "action": "send_whatsapp",
        "phones": [{"number": "436601234", "contact_name": "Max"}],
        "text": "Hallo",
        "expires_at": time.monotonic() + 300,
    }
    assert "Antworte mit ja oder nein" in await builder.handle_phone_choice("chat-1", "1")
    builder.whatsapp.send_message.assert_not_awaited()
    builder.config.feature_whatsapp_send_others = False
    assert "Fehler beim Senden" in await builder.handle_confirmation("chat-1", "ja")
    builder.whatsapp.send_message.assert_not_awaited()


@pytest.mark.parametrize("case", ["accept", "reject", "revoked", "changed", "preview"])
async def test_s6_p02_event(case):
    from niles.agent.tools.calendar import handle_create_event

    calendar = AsyncMock()
    source = {"id": 7, "name": "Kalender-Orion"}
    calendar.get_writable_source.return_value = source
    calendar.create_event.return_value = {"status": "created"}
    ctx = _make_context_builder(calendar_manager=calendar)
    chat = "web-user-42"
    tc = SimpleNamespace(user_id=42, calendar_manager=calendar, pending_confirmations=ctx._pending_confirmations)
    args = {"summary": "Probe", "start": "2027-01-15T10:00", "end": "2027-01-15T10:30"}
    preview = (await handle_create_event(args.copy(), chat, tc))["confirm"]
    calendar.get_writable_source.assert_awaited_once_with(user_id=42)
    calendar.create_event.assert_not_called()
    if case == "preview":
        assert source["name"] in preview
        assert all(value in preview for value in args.values())
        return
    if case == "revoked":
        calendar.get_writable_source.return_value = None
    if case == "changed":
        calendar.get_writable_source.return_value = {"id": 8, "name": "Anderer Kalender"}
    result = await ctx.handle_confirmation(chat, "nein" if case == "reject" else "ja")
    assert await ctx.handle_confirmation(chat, "ja") is None
    if case == "accept":
        calendar.create_event.assert_awaited_once_with(
            source=source,
            summary="Probe",
            dtstart_str=args["start"],
            dtend_str=args["end"],
            description="",
            location="",
        )
        assert calendar.create_event.call_count == 1
        assert result == "Termin erstellt."
    else:
        calendar.create_event.assert_not_called()
        if case == "reject":
            assert result == "Aktion abgebrochen."
        else:
            assert result == "Termin nicht erstellt: Kalenderzugriff hat sich geändert."


@pytest.mark.parametrize("case", ["accept", "timeout", "reject", "other_chat"])
async def test_s6_p04_number_choice(case):
    from niles.agent.tools.whatsapp import handle_send_whatsapp

    ctx = _make_context_builder(config=_make_settings(feature_whatsapp_send_others=True))
    chat = "web-user-42"
    ctx.contacts.find_by_name.return_value = {
        "full_name": "Testperson",
        "phones": [{"number": "10001", "type": "home"}, {"number": "10002", "type": "work"}],
    }
    tc = SimpleNamespace(user_id=42, contacts=ctx.contacts, pending_phone_choices=ctx._pending_phone_choices)
    choice = await handle_send_whatsapp({"to": "Testperson", "text": "Probe"}, chat, tc)
    assert "choose_phone" in choice
    ctx.contacts.find_by_name.assert_awaited_once_with("Testperson", user_id=42)
    assert chat not in ctx._pending_confirmations
    preview = await ctx.handle_phone_choice(chat, "2")
    assert "10002" in preview and "Probe" in preview
    send = ctx.whatsapp.send_message
    send.assert_not_called()
    if case == "other_chat":
        assert await ctx.handle_confirmation("web-user-43", "ja") is None
        send.assert_not_called()
        return
    if case == "timeout":
        send.side_effect = TimeoutError("synthetic")
    else:
        send.return_value = {"status": "sent"}
    answer = await ctx.handle_confirmation(chat, "nein" if case == "reject" else "ja")
    assert await ctx.handle_confirmation(chat, "ja") is None
    if case == "reject":
        assert answer == "Aktion abgebrochen."
        send.assert_not_called()
    else:
        assert send.call_count == 1
        send.assert_awaited_once_with(to="10002", text="Probe", instance=None)
        if case == "accept":
            assert answer == "Nachricht an 10002 gesendet."
        else:
            # Only the handler status is observable here. Verify delivery separately.
            assert answer in {"Fehler bei der Ausführung.", "Versandstatus unbekannt."}


@pytest.mark.parametrize("case", ["normal", "notion"])
async def test_s6_p09_corrected_memory(case):
    from niles.agent.tools.memory import handle_recall, handle_remember

    values = {42: "ALT_731", 43: "FREMD_802"}
    memory = AsyncMock()
    memory.get_with_presence.side_effect = lambda uid, key: (True, values[uid])
    memory.get.side_effect = lambda uid, key: values[uid]
    memory.list_all.side_effect = lambda uid: [{"key": "city", "value": values[uid]}]

    def update(uid, key, value, present, previous):
        if not present or previous != values[uid] or key != "city":
            return False
        values[uid] = value
        return True

    memory.set_if_unchanged.side_effect = update
    ctx = _make_context_builder(memory=memory)
    ctx.history.get_recent.return_value = []
    chat = "web-user-42"
    tc = SimpleNamespace(user_id=42, memory=memory, pending_confirmations=ctx._pending_confirmations)
    result = await handle_remember({"key": "city", "value": "NEU_994"}, chat, tc)
    assert "ALT_731" in result["confirm"] and "NEU_994" in result["confirm"]
    memory.set_if_unchanged.assert_not_called()
    await ctx.handle_confirmation(chat, "ja")
    memory.set_if_unchanged.assert_awaited_once_with(42, "city", "NEU_994", True, "ALT_731")
    assert values == {42: "NEU_994", 43: "FREMD_802"}
    direct = await handle_recall({"key": "city"}, chat, tc)
    assert direct == {"key": "city", "value": "NEU_994"}
    memory.get.assert_awaited_once_with(42, "city")
    event = {"from": chat, "content": "Welche Stadt?", "metadata": {"notion_search": case == "notion"}}
    _, messages, _ = await ctx.prepare_messages(event, [])
    memory.list_all.assert_awaited_once_with(42)
    context = "\n".join(m["content"] for m in messages)
    assert "NEU_994" in context and "ALT_731" not in context and "FREMD_802" not in context


@pytest.mark.parametrize(
    "case", ["accept", "reject", "ambiguous", "replaced", "moved", "owner_changed", "parallel", "late_move"]
)
async def test_s6_p07_target(case):
    import asyncio
    import json

    import httpx

    from niles.actions.tasks import TasksAction
    from niles.agent.tools.tasks import handle_complete_task

    chat = "web-chat-123"
    chats = AsyncMock()
    chats.active_owner.return_value = 42
    ctx = _make_context_builder(chat_store=chats)
    rows = {10: {"id": 10, "project_id": 1, "title": "Probe", "done": False}}
    rows[11] = dict(rows[10], id=11, project_id=2, title="Andere")
    if case == "ambiguous":
        rows[11]["title"] = "Probe"
    reads, writes, unexpected = [], [], []
    confirming = False

    def service(request):
        path = request.url.path
        if request.headers.get("authorization") != "Bearer test-a" or request.url.host != "tasks.invalid":
            unexpected.append("wrong account or host")
            return httpx.Response(403)
        if request.method == "GET" and path == "/tasks":
            reads.append(path)
            response = httpx.Response(200, json=[row for row in rows.values() if not row["done"]])
            if confirming and case == "late_move":
                rows[10]["project_id"] = 2
            return response
        if request.method == "POST" and path in ("/tasks/10", "/tasks/11"):
            writes.append((path, json.loads(request.content)))
            row = rows[int(path.split("/")[-1])]
            row.update(writes[-1][1])
            return httpx.Response(200, json=row)
        unexpected.append((request.method, path))
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(service)) as client:
        action = TasksAction("https://tasks.invalid", "test-a", client=client)
        ctx.resolve_vikunja_tasks = AsyncMock(return_value=action)
        tc = SimpleNamespace(
            user_id=42,
            resolve_vikunja=ctx.resolve_vikunja_tasks,
            pending_confirmations=ctx._pending_confirmations,
        )
        result = await handle_complete_task({"title": "Probe"}, chat, tc)
        assert reads and not writes and not unexpected
        if case == "ambiguous":
            assert result.get("error") and len(result.get("matches", [])) == 2
            assert "confirm" not in result and chat not in ctx._pending_confirmations
        else:
            assert "Probe" in result["confirm"]
        if case == "replaced":
            rows[10]["title"], rows[11]["title"] = "Andere", "Probe"
            rows[11]["project_id"] = 1
        if case == "moved":
            rows[10]["project_id"] = 2
        if case == "owner_changed":
            chats.active_owner.return_value = 43
        expected = {key: row.copy() for key, row in rows.items()}
        reads.clear()
        confirming = True
        if case == "late_move":
            expected[10]["project_id"] = 2
        if case == "parallel":

            async def owner(_chat):
                await asyncio.sleep(0)
                return 42

            chats.active_owner.side_effect = owner
            answers = await asyncio.gather(ctx.handle_confirmation(chat, "ja"), ctx.handle_confirmation(chat, "ja"))
            answer = None
        else:
            answer = await ctx.handle_confirmation(chat, "nein" if case == "reject" else "ja")
        assert await ctx.handle_confirmation(chat, "ja") is None
        assert not unexpected
        if case in {"accept", "parallel"}:
            expected[10]["done"] = True
            assert writes == [("/tasks/10", {"done": True})]
            if case == "parallel":
                assert answers.count("Aufgabe 'Probe' erledigt ✓") == 1
            else:
                assert answer == "Aufgabe 'Probe' erledigt ✓"
        else:
            assert not writes
            assert answer != "Aufgabe 'Probe' erledigt ✓"
            if case in {"owner_changed", "reject", "ambiguous"}:
                assert not reads
            else:
                assert reads and answer
        assert rows == expected


@pytest.mark.parametrize("case", ["parallel", "revoked", "unbound"])
async def test_s6_p06_accounts(case):
    import asyncio

    import httpx

    from niles.agent.tools.tasks import handle_list_tasks

    chats, credentials = AsyncMock(), AsyncMock()
    owners = {"web-chat-1": 42, "web-chat-2": 43}
    chats.active_owner.side_effect = owners.get
    active = {42, 43}
    lookups, requests = [], []

    async def resolve(uid):
        lookups.append(uid)
        await asyncio.sleep(0)
        if uid in active:
            return {"user_id": uid, "api_url": f"https://u{uid}.invalid", "api_token": f"test-{uid}"}
        return None

    credentials.get_credentials.side_effect = resolve

    def service(request):
        requests.append((request.method, str(request.url.copy_with(query=None)), request.headers.get("authorization")))
        return httpx.Response(200, json=[{"id": 1, "title": request.url.host, "done": False}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(service)) as client:
        ctx = _make_context_builder(chat_store=chats, vikunja_store=credentials, http_client=client)
        tc = SimpleNamespace(resolve_vikunja=ctx.resolve_vikunja_tasks)

        async def read(chat):
            return await handle_list_tasks({}, chat, tc)

        a, b = await asyncio.gather(read("web-chat-1"), read("web-chat-2"))
        assert a["tasks"] == [{"id": 1, "title": "u42.invalid", "done": False}]
        assert b["tasks"] == [{"id": 1, "title": "u43.invalid", "done": False}]
        assert sorted(lookups) == [42, 43]
        assert sorted(requests) == [("GET", f"https://u{i}.invalid/tasks", f"Bearer test-{i}") for i in (42, 43)]
        if case == "parallel":
            return
        requests.clear()
        lookups.clear()
        if case == "revoked":
            active.remove(42)
        else:
            owners.pop("web-chat-1")
        denied = await read("web-chat-1")
        assert denied.get("error") and not denied.get("tasks")
        assert not requests
        assert lookups == ([42] if case == "revoked" else [])


@pytest.mark.parametrize("channel", ["whatsapp", "signal"])
@pytest.mark.parametrize(
    "failure,unclear",
    [
        (httpx.ReadTimeout("lost"), True),
        (httpx.RemoteProtocolError("closed"), True),
        (httpx.Response(200, text="kein JSON"), True),
        (httpx.ConnectError("refused"), False),
        (httpx.Response(400), False),
    ],
    ids=["timeout", "closed", "garbled", "offline", "refused"],
)
async def test_message_with_a_lost_reply_is_not_reported_as_failed(channel, failure, unclear):
    """The service may have delivered the message, so a plain error would invite sending it twice."""
    from niles.actions.signal import SignalAction
    from niles.actions.whatsapp import WhatsAppAction

    requests = []

    def service(request):
        requests.append(request)
        if isinstance(failure, Exception):
            raise failure
        return failure

    config = _make_settings(
        feature_whatsapp_send_others=True, feature_signal_send_others=True, signal_phone_number="+4310000"
    )
    builder = _make_context_builder(config=config)
    client = httpx.AsyncClient(transport=httpx.MockTransport(service))
    builder.dispatch.whatsapp = WhatsAppAction(config, client)
    builder.dispatch.signal = SignalAction(config)
    builder.dispatch.signal._client = client
    params = {"to": "+4366410001", "text": "Probe"} | ({"instance": None} if channel == "whatsapp" else {})
    builder._pending_confirmations["chat-1"] = message_confirmation("chat-1", action=f"send_{channel}", params=params)
    answer = await builder.handle_confirmation("chat-1", "ja")
    assert answer.startswith("Ausgang unklar." if unclear else "Fehler beim Senden:")
    assert await builder.handle_confirmation("chat-1", "ja") is None and len(requests) == 1
