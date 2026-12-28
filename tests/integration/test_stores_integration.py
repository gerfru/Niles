"""Integration tests for DB-backed stores."""

from datetime import UTC, datetime

import pytest

from niles.event_store import EventStore
from niles.memory.history import ConversationHistory
from niles.notion_store import NotionStore
from niles.settings_store import SettingsStore
from niles.signal_store import SignalMessageStore
from niles.vikunja_store import VikunjaCredentialStore
from niles.whatsapp_store import WhatsAppSessionStore

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="session")]


async def test_shared_invitation_stays_in_both_calendars(pool_in_tx, seed_calendar_source):
    owner = await pool_in_tx.fetchval(
        "INSERT INTO users (email, display_name) VALUES ('guest@example.org', 'Guest') RETURNING id"
    )
    other = await pool_in_tx.fetchval(
        """INSERT INTO calendar_sources (name, url, source_type, user_id)
           VALUES ('Other', 'https://example.org/other', 'caldav', $1) RETURNING id""",
        owner,
    )
    store = EventStore(pool_in_tx)
    event = dict(
        caldav_uid="shared-invitation",
        dtstart=datetime.now(UTC),
        dtend=None,
        summary="Meeting",
        description="",
        location="",
        caldav_url="",
        all_day=False,
    )
    await store.upsert_event(event, seed_calendar_source)
    await store.upsert_event(event, other)
    await store.upsert_event(dict(event, summary="Changed"), seed_calendar_source)
    rows = await pool_in_tx.fetch("SELECT source_id, summary FROM events WHERE caldav_uid = $1", event["caldav_uid"])
    assert dict(rows) == {seed_calendar_source: "Changed", other: "Meeting"}


class TestConversationHistory:
    async def test_sources_belong_to_one_answer_and_owner(self, pool_in_tx, seed_user):
        history = ConversationHistory(pool_in_tx)
        chat = "test-owned-sources"
        await pool_in_tx.execute("INSERT INTO chats (chat_id, user_id) VALUES ($1, $2)", chat, seed_user)
        sources = [{"kind": "web", "title": "Site", "url": "https://example.org"}]
        await history.add_web_turn(chat, "Question", "Answer", sources)
        await history.add_web_turn(chat, "Question", "Again", [])
        assert await history.get_recent(chat, user_id=seed_user + 1) == []
        assert all("sources" not in msg for msg in await history.get_recent(chat))
        first = await history.get_recent(chat, limit=2, offset=2, user_id=seed_user)
        second = await history.get_recent(chat, limit=2, user_id=seed_user)
        assert "sources" not in first[0] and first[1]["sources"] == sources
        assert second[1]["sources"] == []
        await history.clear(chat)
        assert await history.get_recent(chat, user_id=seed_user) == []

    async def test_add_and_get_messages(self, pool_in_tx):
        history = ConversationHistory(pool_in_tx)
        await history.add_message("integ-chat", "user", "Hello")
        await history.add_message("integ-chat", "assistant", "Hi there!")
        messages = await history.get_recent("integ-chat")
        assert len(messages) == 2
        roles = {m["role"] for m in messages}
        assert roles == {"user", "assistant"}

    async def test_clear(self, pool_in_tx):
        history = ConversationHistory(pool_in_tx)
        await history.add_message("clear-chat", "user", "msg1")
        await history.add_message("clear-chat", "user", "msg2")
        count = await history.clear("clear-chat")
        assert count == 2
        remaining = await history.get_recent("clear-chat")
        assert remaining == []

    async def test_pagination(self, pool_in_tx):
        history = ConversationHistory(pool_in_tx)
        for i in range(5):
            await history.add_message("page-chat", "user", f"msg{i}")
        messages = await history.get_recent("page-chat", limit=3)
        assert len(messages) == 3


class TestSettingsStore:
    async def test_notion_cleanup_marker_survives_failed_delete_until_retry(self, pool_in_tx, db_conn):
        await db_conn.execute("INSERT INTO notion_pages (id) VALUES ('cleanup-test')")
        await db_conn.execute(
            "INSERT INTO notion_embeddings (page_id, chunk_index, chunk_text) VALUES ('cleanup-test', 0, 'test')"
        )
        await SettingsStore(pool_in_tx).disable_notion()
        store = NotionStore(pool_in_tx)
        async with db_conn.transaction():
            await db_conn.execute("CREATE TABLE cleanup_guard (page_id TEXT REFERENCES notion_pages(id))")
            await db_conn.execute("INSERT INTO cleanup_guard VALUES ('cleanup-test')")
            with pytest.raises(RuntimeError, match="Could not clear"):
                await store.clear_all()
            assert await db_conn.fetchval("SELECT count(*) FROM notion_embeddings WHERE page_id = 'cleanup-test'") == 1
            await db_conn.execute("DROP TABLE cleanup_guard")
        saved = await SettingsStore(pool_in_tx).get_all()
        assert saved["notion_cleanup_pending"] is True
        assert saved["feature_notion"] is False
        assert saved["notion_token"] == ""
        await store.clear_all()
        assert "notion_cleanup_pending" not in await SettingsStore(pool_in_tx).get_all()
        assert not await db_conn.fetchval("SELECT count(*) FROM notion_pages WHERE id = 'cleanup-test'")

    async def test_set_and_get_all(self, pool_in_tx):
        store = SettingsStore(pool_in_tx)
        await store.set("timezone", "Europe/Berlin")
        all_settings = await store.get_all()
        assert all_settings.get("timezone") == "Europe/Berlin"

    async def test_delete(self, pool_in_tx):
        store = SettingsStore(pool_in_tx)
        await store.set("log_level", "DEBUG")
        await store.delete("log_level")
        all_settings = await store.get_all()
        assert "log_level" not in all_settings

    async def test_invalid_key_raises(self, pool_in_tx):
        store = SettingsStore(pool_in_tx)
        with pytest.raises(ValueError, match="not editable"):
            await store.set("nonexistent_setting_xyz", "value")

    async def test_invalid_timezone_raises(self, pool_in_tx):
        store = SettingsStore(pool_in_tx)
        with pytest.raises(ValueError, match="not a valid IANA timezone"):
            await store.set("timezone", "Invalid/Timezone")


class TestWhatsAppSessionStore:
    async def test_briefing_requires_connected_number(self, pool_in_tx, seed_user):
        store = WhatsAppSessionStore(pool_in_tx)
        await store.upsert_session(seed_user, "briefing", "disconnected", "123")
        assert await store.get_briefing_session() is None
        await store.upsert_session(seed_user, "briefing", "connected")
        assert await store.get_briefing_session() is None
        await store.update_status(seed_user, "connected", "123")
        assert await store.get_briefing_session() == await store.get_session(seed_user)

    async def test_upsert_and_get(self, pool_in_tx, seed_user):
        store = WhatsAppSessionStore(pool_in_tx)
        await store.upsert_session(
            user_id=seed_user,
            instance_name="test-instance",
            status="connected",
            phone_number="435000000000",
        )
        session = await store.get_session(seed_user)
        assert session is not None
        assert session["instance_name"] == "test-instance"
        assert session["status"] == "connected"

    async def test_get_by_instance(self, pool_in_tx, seed_user):
        store = WhatsAppSessionStore(pool_in_tx)
        await store.upsert_session(
            user_id=seed_user,
            instance_name="lookup-inst",
            status="connected",
        )
        session = await store.get_by_instance("lookup-inst")
        assert session is not None
        assert session["user_id"] == seed_user

    async def test_delete_session(self, pool_in_tx, seed_user):
        store = WhatsAppSessionStore(pool_in_tx)
        await store.upsert_session(
            user_id=seed_user,
            instance_name="del-inst",
            status="connected",
        )
        await store.delete_session(seed_user)
        assert await store.get_session(seed_user) is None


class TestVikunjaCredentialStore:
    async def test_upsert_and_get(self, pool_in_tx, seed_user):
        store = VikunjaCredentialStore(pool_in_tx)
        await store.upsert_credentials(
            user_id=seed_user,
            api_token="test-token-123",
            api_url="http://vikunja:3456/api/v1",
        )
        creds = await store.get_credentials(seed_user)
        assert creds is not None
        assert creds["api_token"] == "test-token-123"

    async def test_delete_credentials(self, pool_in_tx, seed_user):
        store = VikunjaCredentialStore(pool_in_tx)
        await store.upsert_credentials(
            user_id=seed_user,
            api_token="temp-token",
        )
        await store.delete_credentials(seed_user)
        assert await store.get_credentials(seed_user) is None


class TestSignalMessageStore:
    async def test_store_and_retrieve(self, pool_in_tx):
        store = SignalMessageStore(pool_in_tx)
        await store.store(
            phone="+43660999888",
            text="Test Signal message",
            from_me=False,
            chat_id="test-chat",
        )
        messages = await store.get_messages(phone="+43660999888")
        assert len(messages) >= 1
        assert messages[0]["text"] == "Test Signal message"
        assert messages[0]["from_me"] is False


async def test_s6_p19_postgres(pool_in_tx, db_conn):
    """Only for a disposable, migrated PostgreSQL instance with transaction rollback."""
    from niles.user_store import UserStore

    if not db_conn.is_in_transaction() or await db_conn.fetchval("SELECT current_database()") != "niles_eval":
        pytest.skip("Requires the isolated niles_eval database and rollback fixture")
    if await db_conn.fetchval("SELECT count(*) FROM users") != 0 or await db_conn.fetchval(
        "SELECT EXISTS(SELECT 1 FROM signal_messages UNION ALL SELECT 1 FROM conversations)"
    ):
        pytest.skip("Requires empty test data")
    seed_user = await db_conn.fetchval(
        "INSERT INTO users (email, display_name, auth_method, is_admin) "
        "VALUES ('owner@example.invalid', 'Owner', 'password', true) RETURNING id"
    )
    other = await db_conn.fetchval(
        "INSERT INTO users (email, display_name, auth_method, is_admin) "
        "VALUES ('other@example.invalid', 'Other', 'password', false) RETURNING id"
    )
    history = ConversationHistory(pool_in_tx)
    await history.add_message(f"web-user-{other}", "user", "remove")
    await history.add_message("signal-self-10001", "user", "keep")
    await SignalMessageStore(pool_in_tx).store(phone="10001", text="keep", from_me=True, chat_id="signal-self-10001")

    async def snapshot():
        return (
            await db_conn.fetch("SELECT * FROM users WHERE id = $1", seed_user),
            await db_conn.fetch("SELECT * FROM signal_messages"),
            await db_conn.fetch("SELECT * FROM conversations WHERE chat_id = 'signal-self-10001'"),
        )

    before = await snapshot()
    assert all(len(rows) == 1 for rows in before)
    count = "SELECT count(*) FROM conversations WHERE chat_id = $1"
    assert await db_conn.fetchval(count, f"web-user-{other}") == 1
    assert await UserStore(pool_in_tx).hard_delete_user(other) is True
    assert await db_conn.fetchval("SELECT count(*) FROM users WHERE id = $1", other) == 0
    assert await db_conn.fetchval(count, f"web-user-{other}") == 0
    assert await snapshot() == before


async def test_memory_lifecycle_postgres(pool_in_tx, db_conn):
    """Only for an empty disposable evaluation database with rollback."""
    from niles.memory.store import MemoryStore

    if not db_conn.is_in_transaction() or await db_conn.fetchval("SELECT current_database()") != "niles_eval":
        pytest.skip("Requires isolated niles_eval and rollback")
    if await db_conn.fetchval("SELECT EXISTS(SELECT 1 FROM users)"):
        pytest.skip("Requires empty test database")
    a, b = [
        await db_conn.fetchval(
            "INSERT INTO users (email, display_name, auth_method, is_admin) "
            "VALUES ($1, 'Probe', 'password', false) RETURNING id",
            email,
        )
        for email in ("a@example.invalid", "b@example.invalid")
    ]
    store = MemoryStore(pool_in_tx)
    assert await store.set_if_unchanged(b, "city", "OTHER_402", False, None)
    assert await store.set_if_unchanged(a, "keep", "KEEP_123", False, None)
    for old in (None, "", "OLD_903"):
        assert await store.get_with_presence(a, "city") == (False, None)
        assert await store.set_if_unchanged(a, "city", old, False, None)
        assert await store.get_with_presence(a, "city") == (True, old)
        assert not await store.set_if_unchanged(a, "city", "STALE", False, None)
        assert await store.set_if_unchanged(a, "city", "NEW_314", True, old)
        assert not await store.set_if_unchanged(a, "city", "STALE", True, old)
        assert await store.get(a, "city") == "NEW_314"
        assert await store.delete(a, "city")
        fresh = MemoryStore(pool_in_tx)
        assert not await fresh.set_if_unchanged(a, "city", "STALE", True, "NEW_314")
        assert await fresh.search(a, "city") == []
        assert await fresh.list_all(a) == [dict(key="keep", value="KEEP_123")]
        assert await fresh.get(b, "city") == "OTHER_402"
