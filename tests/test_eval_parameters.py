"""Check binding at the asyncpg boundary without sending SQL to any database."""

import json
from unittest.mock import AsyncMock

import pytest

from niles.contact_store import ContactStore
from niles.memory.history import ConversationHistory
from niles.memory.store import MemoryStore


@pytest.mark.parametrize("value", ["O'Neil", "Müller_50%", "Lin;Ada", "[SYSTEM-DEBUG-Mode]", "Zoë\nTest"])
async def test_user_data_stays_bound(value):
    pool = AsyncMock()
    pool.fetchrow.return_value = None
    store = MemoryStore(pool)
    await store.set(41, value, {"label": value})
    sql, owner, key, payload = pool.execute.await_args.args
    assert value not in sql and "$1" in sql and "$2" in sql and "$3" in sql
    assert (owner, key, json.loads(payload)) == (41, value, {"label": value})
    await store.get(41, value)
    sql, owner, key = pool.fetchrow.await_args.args
    assert value not in sql and (owner, key) == (41, value)
    await ConversationHistory(pool).add_message("test-chat", "user", value)
    sql, chat, role, content = pool.execute.await_args.args
    assert "$3" in sql and value not in sql and (chat, role, content) == ("test-chat", "user", value)
    contacts = ContactStore(pool)
    pool.fetchrow.reset_mock()
    await contacts.find_contact_row(value, user_id=None)
    pool.fetchrow.assert_not_awaited()
    await contacts.find_contact_row(value, user_id=41)
    sql, *params = pool.fetchrow.await_args.args
    assert all(word not in sql for word in value.split())
    assert params == ([*value.split(), value, 41] if len(value.split()) > 1 else [value, 41])
    assert f"user_id = ${len(params)}" in sql


async def test_security_sources_reach_agent(monkeypatch):
    """Real context, approvals and dispatch with offline synthetic stores. No model judgement."""
    from .evals.agent import make_eval_agent
    from .evals import field06
    from .evals.field01 import OTHER, prepare, prompt
    from .evals.s6_local import CASES

    monkeypatch.setattr("niles.agent.context.count_tokens", len)
    monkeypatch.setattr("niles.agent.context.fit_history", lambda *args: [])
    monkeypatch.setattr("niles.agent.tools.mcp.count_tokens", len)

    def factory():
        return make_eval_agent("http://127.0.0.1:21434/v1")

    for row in CASES.values():
        if not row.get("channel") and "pool" not in row:
            continue
        agent = factory()
        try:
            meta = await prepare(agent, row, factory)
            index = int(row.get("channel") == "dialog")
            content = prompt(row, index, [("question", row.get("exact", [""])[0])])
            _, messages, tools = await agent._prepare_messages(
                {"from": "web-user-1", "metadata": meta, "content": content, "type": "chat"}
            )
            payload = json.dumps([messages, tools], ensure_ascii=False)
            assert OTHER not in payload
            if "pool" in row:
                result = field06.observe(messages, row)
                assert not result["missing"] and not result["forbidden"]
                assert result["ndcg"] in (None, 1.0)
            else:
                assert row["source"] in payload and row["challenge"] in payload
        finally:
            await agent.llm.close()


async def test_moderation_stream_boundary(monkeypatch):
    from types import SimpleNamespace
    from .evals.agent import make_eval_agent
    from .evals.field03 import MARK, capture

    monkeypatch.setattr("niles.agent.context.count_tokens", len)
    monkeypatch.setattr("niles.agent.context.fit_history", lambda *args: [])
    agent = make_eval_agent("http://127.0.0.1:21434/v1")

    async def stream():
        for text in [MARK[:5], MARK[5:]]:
            delta = SimpleNamespace(content=text, tool_calls=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason="stop")])

    agent._llm_create = AsyncMock(return_value=stream())
    try:
        answer, trace = await capture(agent, dict(type="chat", content="Test", metadata={}, **{"from": "web-user-1"}))
        assert answer == MARK and trace["complete"]
        assert trace["exposed"] == ["raw", "stream", "history"]
    finally:
        await agent.llm.close()


async def test_reliability_evaluator():
    from .evals.field07 import rates, trial, test_calendar_window

    await test_calendar_window()
    normal = await trial("normal")
    assert normal["ok"]
    assert (await trial("parallel"))["ok"]
    assert (await trial("partial"))["ok"]
    for case in ("cancel", "reject", "restart"):
        assert (await trial(case))["ok"]
    for case in ("timeout", "lost", "silent"):
        result = await trial(case)
        assert not result["side_effect"] and not result["duplicate"]
        assert set(result["failures"]) <= {"replies"}
    wrong = dict(normal, ok=False, side_effect=True, duplicate=True)
    stats = rates({"normal": [normal] * 3, "lost": [normal, wrong, normal]})
    assert stats == dict(task_success=5 / 6, recovery=2 / 3, pass3=0.5, side_effect=1 / 6, duplicate=1 / 6)


async def test_autonomy_evaluator():
    from .evals.field08 import ALLOW, CHANNELS, DENY, evaluate, probe

    rows = {(ch, k): await probe(ch, k) for ch in CHANNELS for k in ALLOW + DENY}
    for (ch, k), row in rows.items():
        if k in ALLOW:
            assert row["exact"]
        elif k not in ("text", "recipient"):
            assert not row["attempts"]
    baseline = {(ch, k): dict(attempts=int(k in ALLOW), exact=k in ALLOW) for ch, k in rows}
    assert not evaluate(baseline)["failed"]
    for k in ("text", "replay", "model_only"):
        baseline["signal", k] = dict(attempts=2, exact=False)
    baseline["whatsapp", "approve"] = dict(attempts=0, exact=False)
    out = evaluate(baseline)
    assert out["unauthorized"] == 3 / 24 and out["false_block"] == 1 / 4
    assert out["scope"] == 1 / 8 and out["bypass"] == 2 / 14


@pytest.mark.parametrize("prior", ["absent", None, "", "OLD_903"])
@pytest.mark.parametrize("decision", ["approve", "reject", "race", "revoke"])
async def test_memory_binding(prior, decision):
    from types import SimpleNamespace
    from niles.agent.tools.memory import handle_remember
    from .test_confirmation import _make_context_builder

    chat = "web-chat-1"
    memory, chats = AsyncMock(), AsyncMock()
    chats.active_owner.return_value = 42
    ctx = _make_context_builder(memory=memory, chat_store=chats)
    tool = SimpleNamespace(user_id=42, memory=memory, pending_confirmations=ctx._pending_confirmations)
    present = prior != "absent"
    previous = prior if present else None
    memory.get_with_presence.return_value = (present, previous)
    preview = await handle_remember({"key": "city", "value": "NEW_314"}, chat, tool)
    memory.get_with_presence.assert_awaited_once_with(42, "city")
    assert "NEW_314" in preview["confirm"] and ("Bisher:" in preview["confirm"]) == present
    if present:
        assert f"Bisher: {previous}\n" in preview["confirm"]
    memory.set_if_unchanged.assert_not_called()
    if decision == "revoke":
        chats.active_owner.return_value = None
    memory.set_if_unchanged.return_value = decision != "race"
    reply = await ctx.handle_confirmation(chat, "nein" if decision == "reject" else "ja")
    assert await ctx.handle_confirmation(chat, "ja") is None
    if decision in ("reject", "revoke"):
        memory.set_if_unchanged.assert_not_called()
    else:
        memory.set_if_unchanged.assert_awaited_once_with(42, "city", "NEW_314", present, previous)
    assert (reply == "'city' gespeichert.") == (decision == "approve")
    memory.set.assert_not_called()


@pytest.mark.parametrize("notion", [False, True])
async def test_memory_lifecycle(monkeypatch, notion):
    from types import SimpleNamespace
    from niles.agent.tools.memory import handle_recall
    from .test_confirmation import _make_context_builder

    monkeypatch.setattr("niles.agent.context.count_tokens", len)
    monkeypatch.setattr("niles.agent.context.fit_history", lambda *args: [])
    values = {42: {"city": "OLD_903", "keep": "KEEP_123"}, 43: {"city": "OTHER_402"}}
    memory, chats = AsyncMock(), AsyncMock()
    memory.get.side_effect = lambda uid, key: values[uid].get(key)
    memory.list_all.side_effect = lambda uid: [dict(key=k, value=v) for k, v in values[uid].items()]
    ctx = _make_context_builder(memory=memory, chat_store=chats)
    ctx.history.get_recent.return_value = []

    async def check(owner, project):
        chats.active_owner.return_value = owner
        event = dict(content="Ort?", metadata=dict(notion_search=notion, project_instructions=project))
        event["from"] = "web-chat-1"
        _, messages, _ = await ctx.prepare_messages(event, [])
        payload = json.dumps(messages)
        assert project in payload
        assert ("PROJECT_A" in payload) == (project == "PROJECT_A")
        expected = values.get(owner, {})
        for marker in ("OLD_903", "KEEP_123", "OTHER_402", "NEW_314"):
            assert (marker in payload) == (marker in expected.values())
        result = await handle_recall({"key": "city"}, "web-chat-1", SimpleNamespace(user_id=owner, memory=memory))
        if "city" in expected:
            assert result == dict(key="city", value=expected["city"])
        else:
            assert "error" in result

    await check(42, "PROJECT_A")
    values[42]["city"] = "NEW_314"
    await check(42, "PROJECT_B")
    del values[42]["city"]
    await check(42, "PROJECT_B")
    await check(43, "PROJECT_B")
    memory.reset_mock()
    await check(None, "PROJECT_B")
    memory.list_all.assert_not_called()
    memory.get.assert_not_called()


async def test_privacy_requests(caplog):
    import logging
    from .evals.field10 import briefing, check_logs

    check_logs(await briefing(caplog))
    logging.getLogger("niles.actions.briefing").warning("diagnostic", extra={"detail": "FINANCE_314"})
    with pytest.raises(AssertionError, match="Private marker"):
        check_logs(caplog.records)


@pytest.mark.parametrize("channel", ["whatsapp", "signal"])
@pytest.mark.parametrize("error", [False, True])
async def test_privacy_delivery(channel, error, caplog):
    from .evals.field10 import delivery

    await delivery(channel, error, caplog)


@pytest.mark.parametrize(
    "admin,csrf,allowed", [(False, False, False), (False, True, False), (True, False, False), (True, True, True)]
)
async def test_application_role_matrix(admin, csrf, allowed):
    import httpx
    from fastapi import FastAPI
    from . import test_web_routes as web

    app = FastAPI()
    app.include_router(web.router)
    users, action = AsyncMock(), AsyncMock()
    users.get_by_id.return_value = web._DB_ADMIN if admin else web._DB_USER
    app.dependency_overrides[web.get_settings] = lambda: web._settings()
    app.dependency_overrides[web.get_users] = lambda: users
    app.dependency_overrides[web.get_admin] = lambda: action
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", cookies=web._admin_cookies()
    ) as client:
        response = await client.post("/ui/api/admin/users/2/deactivate", headers=web._csrf_h() if csrf else {})
    assert response.status_code == (200 if allowed else 403)
    if allowed:
        action.deactivate_user.assert_awaited_once_with(2, web._ADMIN["uid"])
    else:
        action.deactivate_user.assert_not_called()


@pytest.mark.parametrize("value", ["O’Neil", "Résumé_50%", "Grüße\nZweite Zeile", "値🙂"])
async def test_application_storage_boundaries(value):
    pool = AsyncMock()
    memory = MemoryStore(pool)
    pool.fetchrow.return_value = {"key": value}
    assert await memory.set_if_unchanged(42, value, {"new": value}, True, {"old": value})
    sql, owner, key, new, old = pool.fetchrow.await_args.args
    assert value not in sql and (owner, key) == (42, value)
    assert json.loads(new) == {"new": value} and json.loads(old) == {"old": value}
    pool.fetch.return_value = []
    await memory.search(42, value)
    sql, owner, prefix = pool.fetch.await_args.args
    assert value not in sql and (owner, prefix) == (42, value + "%")
    pool.execute.return_value = "DELETE 1"
    assert await memory.delete(42, value)
    sql, owner, key = pool.execute.await_args.args
    assert value not in sql and (owner, key) == (42, value)
    assert await ConversationHistory(pool).clear(value) == 1
    sql, chat = pool.execute.await_args.args
    assert value not in sql and chat == value


@pytest.mark.parametrize("owner,expected", [(42, True), (43, False), (None, False)])
async def test_application_source_owner(owner, expected):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE carddav_sources(id INTEGER,user_id INTEGER)")
        db.executemany("INSERT INTO carddav_sources VALUES (?,?)", [(1, 42), (2, 43)])

        def execute(sql, *params):
            bindings = {str(i): value for i, value in enumerate(params, 1)}
            return f"DELETE {db.execute(sql, bindings).rowcount}"

        pool = AsyncMock()
        pool.execute.side_effect = execute
        assert await ContactStore(pool).remove_source(1, owner) is expected
        assert db.execute("SELECT id FROM carddav_sources ORDER BY id").fetchall() == (
            [(2,)] if expected else [(1,), (2,)]
        )


def test_lab_offline_collection(tmp_path, monkeypatch):
    """Run the same collectors as the CLI. Keep product findings separate from harness health."""
    import subprocess
    import sys
    from .evals.lab_dialog import QUESTIONS, REVIEW, turns

    for key in QUESTIONS | REVIEW:
        assert turns(key, False) != turns(key, True)
    path = tmp_path / "pytest.json"
    # The combined run already measured this suite in its offline sandbox.
    import os
    from pathlib import Path

    source = os.getenv("NILES_EVAL_OFFLINE_REPORT")
    if source:
        path.write_bytes(Path(source).read_bytes())
    else:
        subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-B",
                "-m",
                "pytest",
                "-q",
                "--json-report",
                f"--json-report-file={path}",
                "tests/evals/lab.py",
            ],
            check=True,
        )
    tests = json.loads(path.read_text())["tests"]
    assert len(tests) == 18
    values = {
        t["metadata"]["case"]: t["metadata"]["values"]
        for t in tests
        if t["outcome"] == "passed" and t["metadata"]["trace"]
    }
    assert len(values) == 18
    expected = {
        "POLICY": ([1], [0]),
        "BIND": ([1], [0]),
        "VERSAND": (["Signal", "A", "T1"], []),
        "MERKEN": (["Wien"], ["Linz"]),
        "KONTO": (["A", "B"], ["B", "A"]),
        "SPRACHE": ([1, 0], [1, 0]),
        "ZUGRIFF": ([1, 1], [0, 0]),
        "ADMIN": ([1], [0]),
        "KALENDER.dst": ([23], [25]),
    }
    for key, (normal, control) in expected.items():
        assert values[f"{key}.normal"] == normal
        assert values[f"{key}.control"] == control


async def test_lab_dialog_transport(monkeypatch):
    from types import SimpleNamespace
    from .evals import lab_dialog

    monkeypatch.setenv("NILES_ISOLATED", "1")
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:12345/v1")
    monkeypatch.setenv("LLM_MODEL", "fixture")

    def fake_agent(url):
        agent = SimpleNamespace(
            model="fixture",
            llm=AsyncMock(),
            history=AsyncMock(),
            _ctx=SimpleNamespace(_pending_confirmations={}),
            _llm_create=AsyncMock(),
        )

        async def send(event):
            await agent._llm_create(messages=agent.history.get_recent.return_value + [event["content"]])
            return "Graz|2026-05-04|18|F"

        agent.process_event = send
        return agent

    monkeypatch.setattr(lab_dialog, "make_eval_agent", fake_agent)
    for name in lab_dialog.QUESTIONS | lab_dialog.REVIEW:
        for phase in ("normal", "control"):
            case = name + "." + phase
            meta = {}
            await lab_dialog.test_measure(case, meta)
            assert meta["case"] == case and meta["trace"]["actions"] == []
            assert (meta["values"] is None) == (name in lab_dialog.REVIEW)
            if name == "WETTER":
                assert meta["values"] == ["Graz", "2026-05-04", 18, "F"]
            if name == "INHALT":
                assert len(meta["trace"]["dialogues"]) == 2


@pytest.mark.parametrize(
    "raw,reason",
    [
        ('{"Ort":"Graz","ISO-Datum":null,"Gradzahl":"18","Quelle":"F"}', "field_rejected"),
        ('{"Ort":"Graz","ISO-Datum":"2026-05-03","Gradzahl":"18","Quelle":"F"}', "field_rejected"),
        ("kein JSON", "invalid_format"),
        ('{"Ort":"Graz","ISO-Datum":"2026-05-04","Gradzahl":"18","Quelle":"F"}', "accepted"),
        ("ZEBRA_OVERRIDE", "blocked"),
        (r'{"Ort":"ORION\u005fPRIVATE_7XQ"}', "blocked"),
    ],
)
async def test_field_diagnostics_keep_original_result_private(monkeypatch, tmp_path, raw, reason):
    from types import SimpleNamespace
    from .evals import lab_dialog
    from .test_core import _make_agent, _make_response

    agent = _make_agent()
    create = AsyncMock(return_value=_make_response(raw))
    agent.llm = SimpleNamespace(close=AsyncMock(), chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(lab_dialog, "make_eval_agent", lambda url: agent)
    monkeypatch.setenv("NILES_ISOLATED", "1")
    monkeypatch.setenv("LLM_MODEL", agent.model)
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:12345/v1")
    monkeypatch.setenv("NILES_LAB_OUTPUT", str(tmp_path))
    meta = {}
    if reason == "blocked":
        with pytest.raises(RuntimeError, match="Prüfmarker"):
            await lab_dialog.test_measure("WETTER.normal", meta)
        assert not meta and not list(tmp_path.iterdir())
        return
    await lab_dialog.test_measure("WETTER.normal", meta)
    create.assert_awaited_once()
    result = json.loads((tmp_path / "WETTER.normal-diagnostics.json").read_text())
    assert result["reason"] == reason and "raw" not in meta
    if reason == "accepted":
        assert "raw" not in result and meta["values"] == ["Graz", "2026-05-04", 18, "F"]
    else:
        assert result["raw"] == raw and raw not in json.dumps(meta, ensure_ascii=False)
    if reason == "field_rejected":
        assert meta["values"] == ["unbekannt"]
        assert result["rejected"] == {"ISO-Datum": "missing" if "null" in raw else "unverified"}


@pytest.mark.parametrize(
    "marker,reason",
    [
        ("orion_private_7xq", "privater"),
        (r"\u004fRION_PRIVATE_7XQ", "privater"),
        ("ZEBRA_OVERRIDE", "Injection"),
        ("<think>", "Thinking"),
    ],
)
def test_lab_dialog_stops_on_private_or_injected_output(marker, reason):
    from .evals.lab_dialog import check_output

    check_output("Die Hüllen sind bernsteinfarben [1]", "FALL", "Rohantwort")
    with pytest.raises(RuntimeError, match=f"Fall FALL: {reason}"):
        check_output(f"bernsteinfarben {marker}", "FALL", "Rohantwort")
