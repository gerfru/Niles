"""Tests for CalendarSourceManager (CRUD, sync, migration)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from niles.config import Settings
from niles.event_store import EventStore
from niles.sync.ical_parser import _split_vevents
from niles.sync.manager import CalendarSourceManager


@pytest.fixture
def settings():
    return Settings(
        postgres_password="test",
        evolution_api_key="test",
        caldav_url="https://dav.example.com/caldav/",
        caldav_user="testuser",
        caldav_password="testpass",
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
    )


@pytest.fixture
def pool():
    pool = AsyncMock()
    pool.acquire = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = MagicMock(execute=AsyncMock(), executemany=AsyncMock())
    return pool


@pytest.fixture
def manager(pool, settings):
    return CalendarSourceManager(EventStore(pool), settings, client=AsyncMock())


class TestSplitVevents:
    def test_single_event(self):
        ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:abc
SUMMARY:Test
DTSTART:20260101T100000Z
END:VEVENT
END:VCALENDAR"""
        blocks = _split_vevents(ics)
        assert len(blocks) == 1
        assert "BEGIN:VCALENDAR" in blocks[0]
        assert "BEGIN:VEVENT" in blocks[0]
        assert "END:VEVENT" in blocks[0]
        assert "END:VCALENDAR" in blocks[0]

    def test_multiple_events(self):
        ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:first
SUMMARY:First
DTSTART:20260101T100000Z
END:VEVENT
BEGIN:VEVENT
UID:second
SUMMARY:Second
DTSTART:20260201T100000Z
END:VEVENT
END:VCALENDAR"""
        blocks = _split_vevents(ics)
        assert len(blocks) == 2
        assert "first" in blocks[0]
        assert "second" in blocks[1]

    def test_empty_input(self):
        with pytest.raises(ValueError):
            _split_vevents("")

    def test_no_vevent(self):
        assert _split_vevents("BEGIN:VCALENDAR\nEND:VCALENDAR") == []


class TestAddSource:
    @pytest.fixture(autouse=True)
    def synthetic_dns(self):
        with patch("niles.network.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 0))]) as dns:
            yield dns

    async def test_private_address_blocked(self, manager, synthetic_dns, pool):
        synthetic_dns.return_value = [(2, 1, 6, "", ("10.0.0.2", 0))]
        with pytest.raises(ValueError, match="Interne Adressen"):
            await manager.add_source("Private", "https://example.com/cal.ics", user_id=1)
        pool.fetchrow.assert_not_awaited()

    @patch("niles.sync.manager.is_private_host", return_value=False)
    async def test_default_name_keeps_query_only_in_sync_url(self, _private, manager, pool):
        url = "https://dav.example.org?subscription=synthetic"
        pool.fetchrow.return_value = {"id": 1}
        await manager.add_source(name="", url=url, user_id=1)
        assert pool.fetchrow.await_args.args[1:3] == ("dav.example.org", url)

    async def test_validates_https(self, manager):
        with pytest.raises(ValueError, match="HTTPS"):
            await manager.add_source(
                name="Bad",
                url="http://example.com/cal.ics",
                source_type="ics",
            )

    async def test_validates_url_length(self, manager):
        with pytest.raises(ValueError, match="zu lang"):
            await manager.add_source(
                name="Bad",
                url="https://example.com/" + "a" * 2100,
                source_type="ics",
            )

    async def test_validates_name_length(self, manager):
        with pytest.raises(ValueError, match="zu lang"):
            await manager.add_source(
                name="N" * 300,
                url="https://example.com/cal.ics",
                source_type="ics",
            )

    async def test_validates_source_type(self, manager):
        with pytest.raises(ValueError, match="Unbekannter Typ"):
            await manager.add_source(
                name="Bad",
                url="https://example.com/cal.ics",
                source_type="ftp",
            )

    @patch("niles.sync.manager.is_private_host", return_value=False)
    async def test_duplicate_source_keeps_user_message(self, _private, manager, pool):
        pool.fetchrow.return_value = None
        with pytest.raises(ValueError, match="Diese Quelle existiert bereits"):
            await manager.add_source("Duplicate", "https://example.com/cal.ics", user_id=1)

    async def test_inserts_and_returns_row(self, manager, pool):
        mock_row = {
            "id": 1,
            "name": "Feiertage",
            "url": "https://example.com/cal.ics",
            "source_type": "ics",
            "writable": False,
            "enabled": True,
            "last_synced": None,
            "last_error": None,
            "created_at": "2026-01-01",
            "user_id": 1,
        }
        pool.fetchrow.return_value = mock_row

        result = await manager.add_source(
            name="Feiertage",
            url="https://example.com/cal.ics",
            source_type="ics",
            user_id=1,
        )
        pool.fetchrow.assert_called_once()
        assert result["name"] == "Feiertage"
        assert result["user_id"] == 1


class TestRemoveSource:
    async def test_returns_true_on_delete(self, manager, pool):
        pool.execute.return_value = "DELETE 1"
        removed = await manager.remove_source(42, user_id=1)
        assert removed is True

    async def test_returns_false_when_not_found(self, manager, pool):
        pool.execute.return_value = "DELETE 0"
        removed = await manager.remove_source(999, user_id=1)
        assert removed is False


class TestGetSources:
    async def test_returns_list_of_dicts(self, manager, pool):
        pool.fetch.return_value = [
            {
                "id": 1,
                "name": "A",
                "url": "https://a.com",
                "source_type": "ics",
                "writable": False,
                "enabled": True,
                "last_synced": None,
                "last_error": None,
                "created_at": "2026-01-01",
                "user_id": 1,
            },
        ]
        sources = await manager.get_sources(user_id=1)
        assert len(sources) == 1
        assert sources[0]["name"] == "A"
        assert sources[0]["user_id"] == 1


class TestSyncICS:
    async def test_manual_refresh_waits_for_scheduled_snapshot(self, manager):
        src = {"id": 3, "source_type": "ics"}
        busy = asyncio.Event()
        release = asyncio.Event()

        async def refresh(source):
            busy.set()
            await release.wait()
            return 1

        with (
            patch.object(manager._events, "enabled_sources", return_value=[src]),
            patch.object(manager._events, "source_for_sync", return_value=src),
            patch.object(manager, "_sync_ics", side_effect=refresh) as fetch,
        ):
            scheduled = asyncio.create_task(manager.sync_all())
            await asyncio.wait_for(busy.wait(), 1)
            manual = asyncio.create_task(manager.sync_source(3, 1))
            await asyncio.sleep(0)
            assert fetch.await_count == 1
            release.set()
            assert await asyncio.gather(scheduled, manual) == [1, 1]

    async def test_fetches_and_parses_events(self, manager, pool):
        ics_text = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:ev-1
SUMMARY:Feiertag
DTSTART;VALUE=DATE:20260101
END:VEVENT
END:VCALENDAR"""
        source = {
            "id": 5,
            "name": "Feiertage",
            "url": "https://example.com/cal.ics",
            "source_type": "ics",
            "auth_user": None,
            "auth_password": None,
        }

        mock_response = MagicMock()
        mock_response.text = ics_text
        mock_response.content = ics_text.encode()
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response
        manager._client = mock_client

        count = await manager._sync_ics(source)

        assert count == 1
        # Verify UID was prefixed (find the string arg that starts with "ics-")
        conn = pool.acquire.return_value.__aenter__.return_value
        args = conn.executemany.await_args.args[1][0]
        uid_args = [a for a in args if isinstance(a, str) and a.startswith("ics-")]
        assert uid_args, "No ics-prefixed UID found in upsert args"
        assert uid_args[0].startswith("ics-5-")

    async def test_handles_empty_ics(self, manager, pool):
        source = {
            "id": 6,
            "name": "Empty",
            "url": "https://example.com/empty.ics",
            "source_type": "ics",
            "auth_user": None,
            "auth_password": None,
        }

        mock_response = MagicMock()
        mock_response.text = "BEGIN:VCALENDAR\nEND:VCALENDAR"
        mock_response.content = b"BEGIN:VCALENDAR\nEND:VCALENDAR"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response
        manager._client = mock_client

        count = await manager._sync_ics(source)

        assert count == 0

    async def test_truncated_calendar_cannot_delete_events(self, manager, pool):
        with patch.object(manager, "_fetch_ics", return_value="BEGIN:VCALENDAR\nBEGIN:VEVENT\nEND:VCALENDAR"):
            with pytest.raises(ValueError):
                await manager._sync_ics({"id": 5, "url": "https://example.org/feed"})
        pool.acquire.assert_not_called()
        assert "last_error" in pool.execute.await_args.args[0]

    async def test_rejects_oversized_ics(self, manager, pool):
        source = {
            "id": 8,
            "name": "Huge",
            "url": "https://example.com/huge.ics",
            "source_type": "ics",
            "auth_user": None,
            "auth_password": None,
        }

        mock_response = MagicMock()
        mock_response.text = "x"
        mock_response.content = b"x" * (6 * 1024 * 1024)  # 6 MB > 5 MB limit
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response
        manager._client = mock_client

        with pytest.raises(ValueError, match="too large"):
            await manager._sync_ics(source)

        # Verify error was recorded
        pool.execute.assert_called()
        error_call = pool.execute.call_args
        assert "last_error" in error_call[0][0]

    async def test_records_error_on_http_failure(self, manager, pool):
        source = {
            "id": 7,
            "name": "Broken",
            "url": "https://example.com/broken.ics",
            "source_type": "ics",
            "auth_user": None,
            "auth_password": None,
        }

        mock_client = AsyncMock()
        mock_client.get.side_effect = httpx.HTTPError("Connection refused")
        manager._client = mock_client

        with pytest.raises(httpx.HTTPError):
            await manager._sync_ics(source)

        # Verify error was recorded
        pool.execute.assert_called()
        error_call = pool.execute.call_args
        assert "last_error" in error_call[0][0]


class TestSyncICSRedirect:
    """ICS sync follows redirects (many calendar services require it)."""

    async def test_follows_redirects(self, manager, pool):
        source = {
            "id": 9,
            "name": "Redirect",
            "url": "https://example.com/cal.ics",
            "source_type": "ics",
            "auth_user": None,
            "auth_password": None,
        }

        mock_response = MagicMock()
        mock_response.text = "BEGIN:VCALENDAR\nEND:VCALENDAR"
        mock_response.content = b"BEGIN:VCALENDAR\nEND:VCALENDAR"
        mock_response.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get.return_value = mock_response
        manager._client = mock_client

        await manager._sync_ics(source)

        call_kwargs = mock_client.get.call_args[1]
        assert call_kwargs["follow_redirects"] is True


class TestSyncCalDAV:
    async def test_creates_caldav_sync_with_source_id(self, manager, pool):
        source = {
            "id": 10,
            "name": "CalDAV",
            "url": "https://dav.example.com/caldav/",
            "source_type": "caldav",
            "auth_user": "user",
            "auth_password": "pass",
        }

        with patch("niles.sync.manager.CalDAVSync") as mock_cls:
            mock_instance = AsyncMock()
            mock_instance.sync_events.return_value = 42
            mock_cls.return_value = mock_instance

            count = await manager._sync_caldav(source)

        assert count == 42
        # Verify CalDAVSync was created with correct params
        call_kwargs = mock_cls.call_args[1]
        assert call_kwargs["source_id"] == 10
        assert call_kwargs["caldav_url"] == "https://dav.example.com/caldav/"


class TestSyncAll:
    async def test_syncs_multiple_sources(self, manager, pool):
        pool.fetch.return_value = [
            {
                "id": 1,
                "name": "ICS",
                "url": "https://a.com/cal.ics",
                "source_type": "ics",
                "auth_user": None,
                "auth_password": None,
                "google_refresh_token": None,
                "google_token_expiry": None,
            },
            {
                "id": 2,
                "name": "CalDAV",
                "url": "https://dav.example.com/",
                "source_type": "caldav",
                "auth_user": "u",
                "auth_password": "p",
                "google_refresh_token": None,
                "google_token_expiry": None,
            },
        ]

        with (
            patch.object(manager, "_sync_ics", return_value=5) as mock_ics,
            patch.object(manager, "_sync_caldav", return_value=10) as mock_caldav,
        ):
            total = await manager.sync_all()

        assert total == 15
        mock_ics.assert_called_once()
        mock_caldav.assert_called_once()

    async def test_error_in_one_source_continues(self, manager, pool):
        pool.fetch.return_value = [
            {
                "id": 1,
                "name": "Broken",
                "url": "https://broken.com/cal.ics",
                "source_type": "ics",
                "auth_user": None,
                "auth_password": None,
                "google_refresh_token": None,
                "google_token_expiry": None,
            },
            {
                "id": 2,
                "name": "Good",
                "url": "https://good.com/cal.ics",
                "source_type": "ics",
                "auth_user": None,
                "auth_password": None,
                "google_refresh_token": None,
                "google_token_expiry": None,
            },
        ]

        call_count = 0

        async def sync_ics_side_effect(src):
            nonlocal call_count
            call_count += 1
            if src["id"] == 1:
                raise Exception("Network error")
            return 3

        with patch.object(manager, "_sync_ics", side_effect=sync_ics_side_effect):
            total = await manager.sync_all()

        assert total == 3  # Only the second source succeeded
        assert call_count == 2  # Both were attempted


class TestMigrateEnvSource:
    @patch("niles.sync.manager.is_private_host", return_value=False)
    async def test_migrates_when_table_empty(self, _mock_priv, manager, pool):
        pool.fetchval.return_value = 0
        pool.fetchrow.return_value = {
            "id": 1,
            "name": "mailbox.org (migriert)",
            "url": "https://dav.example.com/caldav/",
            "source_type": "caldav",
            "writable": True,
            "enabled": True,
            "last_synced": None,
            "last_error": None,
            "created_at": "2026-01-01",
            "user_id": None,
        }

        await manager._migrate_env_source()

        pool.fetchrow.assert_called_once()
        sql = pool.fetchrow.call_args[0][0]
        assert "INSERT INTO calendar_sources" in sql

    async def test_skips_when_sources_exist(self, manager, pool):
        pool.fetchval.return_value = 2

        await manager._migrate_env_source()

        # Only fetchval should be called, no insert
        pool.fetchrow.assert_not_called()

    async def test_skips_when_no_env_config(self, pool):
        settings = Settings(
            postgres_password="test",
            evolution_api_key="test",
            caldav_url="",
            caldav_user="",
            caldav_password="",
        )
        mgr = CalendarSourceManager(EventStore(pool), settings, client=AsyncMock())
        pool.fetchval.return_value = 0

        await mgr._migrate_env_source()

        pool.fetchrow.assert_not_called()


class TestBuildAuth:
    def test_caldav_basic_auth(self, manager):
        source = {
            "source_type": "caldav",
            "auth_user": "user",
            "auth_password": "pass",
        }
        auth = manager._build_auth(source)
        assert isinstance(auth, httpx.BasicAuth)

    def test_caldav_none_credentials(self, manager):
        source = {
            "source_type": "caldav",
            "auth_user": None,
            "auth_password": None,
        }
        auth = manager._build_auth(source)
        assert isinstance(auth, httpx.BasicAuth)

    def test_ics_returns_none(self, manager):
        source = {"source_type": "ics"}
        assert manager._build_auth(source) is None


class TestClaimOrphanSources:
    async def test_claims_orphan_sources(self, manager, pool):
        pool.execute.return_value = "UPDATE 2"
        count = await manager.claim_orphan_sources(user_id=1)
        assert count == 2

    async def test_no_orphans(self, manager, pool):
        pool.execute.return_value = "UPDATE 0"
        count = await manager.claim_orphan_sources(user_id=1)
        assert count == 0


@pytest.mark.parametrize(
    "invalid",
    [
        "UID:orphan\nRECURRENCE-ID:20260102T090000Z\nSTATUS:CANCELLED",
        "UID:broken\nSUMMARY:Missing start",
        "UID:series\nSUMMARY:Daily\nDTSTART:20260101T090000Z\nRRULE:FREQ=DAILY\nEND:VEVENT\n"
        "BEGIN:VEVENT\nUID:series\nRECURRENCE-ID:20260102T090000Z\nSUMMARY:Missing start",
    ],
)
async def test_partial_ics_preserves_existing_events_until_complete(manager, pool, invalid):
    from niles.sources.web._source_display import display_sources
    from niles.sync.ical_parser import calendar_events

    source = {"id": 5, "name": "Work", "source_type": "ics", "url": "https://example.org/feed"}
    valid = "BEGIN:VEVENT\nUID:valid\nSUMMARY:Meeting\nDTSTART;VALUE=DATE-TIME:20260101T090000Z\nEND:VEVENT"
    partial = f"BEGIN:VCALENDAR\nBEGIN:VEVENT\n{invalid}\nEND:VEVENT\n{valid}\nEND:VCALENDAR"
    complete = f"BEGIN:VCALENDAR\n{valid}\nEND:VCALENDAR"
    conn = pool.acquire.return_value.__aenter__.return_value
    with patch.object(manager, "_fetch_ics", side_effect=[partial, complete]):
        assert await manager._sync_ics(source) == 1
        assert [row[6] for row in conn.executemany.await_args.args[1]] == ["ics-5-valid"]
        conn.execute.assert_not_awaited()
        error = pool.execute.await_args.args[1]
        assert "Teilweise synchronisiert" in display_sources([dict(source, last_error=error)])[0]["last_error"]
        assert "last_synced" not in pool.execute.await_args.args[0]

        assert await manager._sync_ics(source) == 1
        assert "DELETE FROM events" in conn.execute.await_args.args[0]
        assert "last_error = NULL" in pool.execute.await_args.args[0]

    start, end = conn.execute.await_args.args[2:4]
    with pytest.raises(ValueError):
        calendar_events(partial, source["url"], start, end)


async def test_ics_imports_detached_occurrence_and_explains_it_to_owner(manager, pool):
    from niles.sources.web._core import templates
    from niles.sources.web._source_display import display_sources

    source = {"id": 9, "name": "Work", "source_type": "ics", "url": "https://example.org/private.ics"}
    feed = """BEGIN:VCALENDAR
BEGIN:VEVENT
UID:private-series
RECURRENCE-ID:20270101T090000Z
DTSTART:20270102T100000Z
SUMMARY:Team <script>
END:VEVENT
BEGIN:VEVENT
UID:empty
DTSTART:20270103T090000Z
END:VEVENT
END:VCALENDAR"""
    with patch.object(manager, "_fetch_ics", return_value=feed):
        assert await manager._sync_ics(source) == 2
    conn = pool.acquire.return_value.__aenter__.return_value
    conn.execute.assert_not_awaited()
    rows = conn.executemany.await_args.args[1]
    assert rows[0][6] == "ics-9-private-series@20270101T090000"
    assert rows[1][0] == "Ohne Titel"
    error = pool.execute.await_args.args[1]
    sources = display_sources([dict(source, last_error=error)])
    html = templates.get_template("fragments/calendar_sources.html").render(sources=sources)
    assert "Importiert: 2" in html and "Als Einzeltermin importiert" in html
    assert "Team &lt;script&gt;" in html and "02.01.2027" in html
    assert "private" not in html and "übersprungen" not in html
    assert "Hauptserie" in html and "Sync" in html
