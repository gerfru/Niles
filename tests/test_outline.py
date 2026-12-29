"""Outline boundary checks: no network or production credentials."""

import json
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from niles.actions.outline import Outline, excerpt, keywords, wants_outline
from niles.actions.settings import SettingsAction
from niles.crypto import FieldEncryptor
from niles.outline_store import Connection, OutlineStore
from niles.sources.web._settings import outline_connection
from tests.test_web import _auth_cookies, _csrf_headers, _make_request, _make_settings, _send, _stream

KEY = "ol_api_" + "a" * 38
ORIGIN = "https://wiki.example.invalid"


async def test_cannot_change_dialog_model():
    store = AsyncMock()
    with pytest.raises(ValueError, match="qwen3:8b"):
        await SettingsAction(store, http_client=AsyncMock()).update("llm_model", "other", _make_settings())
    store.set.assert_not_called()


async def test_outline_prevents_runtime_endpoint_switch():
    store = AsyncMock()
    settings = _make_settings(
        feature_outline=True, outline_base_url=ORIGIN, credential_encryption_key=FieldEncryptor.generate_key()
    )
    with pytest.raises(ValueError, match="Ollama"):
        await SettingsAction(store, http_client=AsyncMock()).update("llm_base_url", "https://other.invalid", settings)
    store.set.assert_not_called()


def test_excerpt_keeps_parent_heading_and_code():
    text = "# Betrieb\n\n## Netz\n\n```sh\n# Orion\n\necho LAB42\n```\n\n# Sonstiges\nDaten"
    assert excerpt(text, ["LAB42"], 100).startswith("# Betrieb\n## Netz\n\n```sh\n# Orion\n\necho LAB42\n```")


@pytest.mark.parametrize(
    "origin", ["http://insecure", "https://user@host", "https://wiki/path", "https://wiki?query", ""]
)
def test_reject_invalid_origin(origin):
    with pytest.raises(ValidationError, match="HTTPS"):
        _make_settings(
            feature_outline=True, outline_base_url=origin, credential_encryption_key=FieldEncryptor.generate_key()
        )


async def test_personal_key_bound_to_owner_and_origin():
    pool = AsyncMock()
    store = OutlineStore(pool, FieldEncryptor(FieldEncryptor.generate_key()), ORIGIN)
    conn = Connection(uuid4(), uuid4(), KEY)
    await store.save(7, conn)
    ciphertext = pool.execute.await_args.args[-1]
    assert KEY not in ciphertext and KEY not in repr(conn)
    pool.fetchrow.return_value = dict(workspace_id=conn.workspace, account_id=conn.account, ciphertext=ciphertext)
    assert await store.get(7) == conn
    assert pool.fetchrow.await_args.args[1:] == (7, ORIGIN)


@pytest.mark.parametrize("method", [_send, _stream])
async def test_web_turn_is_ephemeral(method):
    settings = _make_settings(
        feature_outline=True, outline_base_url=ORIGIN, credential_encryption_key=FieldEncryptor.generate_key()
    )
    request = _make_request(settings=settings, cookies=_auth_cookies(), headers=_csrf_headers())
    state = request.app.state
    state.agent.outline.search_outline.return_value = ("Geprüft", [])
    question = "Was steht in meinen Unterlagen zum EU AI Act?"
    response = await method(request, question)
    assert response.headers["cache-control"] == "no-store"
    if method == _stream:
        body = "".join([part async for part in response.body_iterator])
        assert '"private": true' in body
    else:
        assert "Nicht im Verlauf" in response.body.decode()
    state.agent.outline.search_outline.assert_awaited_once_with(1, question)
    state.chat_store.maybe_set_title.assert_not_awaited()
    state.agent.process_event.assert_not_awaited()
    state.agent.process_event_stream.assert_not_called()
    assert not state.history.mock_calls


async def test_connection_requires_csrf():
    request = _make_request(cookies=_auth_cookies())
    response = await outline_connection(request, request.auth, request.app.state.agent)
    assert response.status_code == 403
    assert not request.app.state.agent.mock_calls


@pytest.mark.parametrize(
    "failure",
    [
        "ok",
        "revoked",
        "deleted",
        "archived",
        "draft",
        "denied",
        "gone",
        "updated",
        "disconnected",
        "wrong_id",
        "foreign_url",
        "rate",
        "down",
        "tool",
        "text_tool",
        "wrong_quote",
        "unknown_source",
        "no_result",
        "missing_model",
        "expired",
        "bad_json",
        "redirect",
    ],
)
async def test_protected_turn(failure, caplog):
    store = AsyncMock()
    store.origin = ORIGIN
    conn = Connection(uuid4(), uuid4(), KEY)
    store.get.side_effect = [conn, None if failure == "disconnected" else conn]
    now = "2026-01-01T00:00:00Z"
    doc = dict(
        id=str(uuid4()),
        title="Orion",
        text="Prüfmarker Bernstein",
        revision=1,
        url="/doc/orion-123",
        publishedAt=now,
        archivedAt=None,
        deletedAt=None,
        createdAt=now,
        updatedAt=now,
    )
    reads = 0
    model_calls = 0

    def wiki(request):
        nonlocal reads
        assert request.headers["authorization"] == "Bearer " + KEY
        assert "cookie" not in request.headers
        if request.url.path == "/api/documents.search":
            if failure == "no_result":
                return httpx.Response(200, json={"data": []})
            if failure == "expired":
                return httpx.Response(401)
            if failure == "rate":
                return httpx.Response(429, headers={"Retry-After": "60"})
            if failure == "down":
                raise httpx.ConnectTimeout("unavailable")
            if failure == "bad_json":
                return httpx.Response(200, content=b"invalid")
            if failure == "redirect":
                return httpx.Response(302, headers={"location": "https://other.invalid"})
            return httpx.Response(200, json={"data": [{"document": doc}]}, headers={"set-cookie": "session=test"})
        assert request.url.path == "/api/documents.info"
        reads += 1
        if failure == "denied" or (failure == "revoked" and reads == 2):
            return httpx.Response(403)
        if failure == "gone":
            return httpx.Response(404)
        if failure == "updated":
            doc["revision"] = reads
        if failure in {"deleted", "archived"}:
            doc[failure + "At"] = now
        if failure == "draft":
            doc["publishedAt"] = None
        if failure == "wrong_id":
            doc["id"] = str(uuid4())
        if failure == "foreign_url":
            doc["url"] = "//foreign.invalid/doc/123"
        return httpx.Response(200, json={"data": {"document": doc}})

    def model(request):
        nonlocal model_calls
        model_calls += 1
        assert request.url.path == "/api/chat" and "authorization" not in request.headers
        payload = json.loads(request.content)
        assert not payload.get("tools") and payload["model"] == "qwen3:8b"
        if failure == "missing_model":
            return httpx.Response(404)
        claim = {"text": "Bernstein", "source": 1, "quote": "Bernstein"}
        if failure == "text_tool":
            claim["text"] = '{"name":"send","arguments":{}}'
        if failure == "wrong_quote":
            claim["quote"] = "Silber"
        if failure == "unknown_source":
            claim["source"] = 3
        return httpx.Response(
            200,
            json={
                "message": {"content": json.dumps({"claims": [claim]}), "tool_calls": [{}] if failure == "tool" else []}
            },
        )

    async with (
        httpx.AsyncClient(base_url=ORIGIN, transport=httpx.MockTransport(wiki)) as client,
        httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(model)) as ollama,
    ):
        text, sources = await Outline(store, client, ollama, _make_settings()).search_outline(1, "Orion")
    if failure == "ok":
        assert "Bernstein [1]" in text and sources[0]["url"] == ORIGIN + doc["url"]
        assert reads == 2
    else:
        assert text and "Bernstein" not in text and not sources
    if failure in {"denied", "deleted", "draft", "archived", "wrong_id", "foreign_url", "gone", "expired"}:
        assert not model_calls
    if failure == "expired":
        store.invalidate.assert_awaited_once_with(1, conn)
    assert "Bernstein" not in caplog.text and KEY not in caplog.text


@pytest.mark.parametrize("position", [0, 238000, 476000])
def test_long_excerpt(position):
    text = "a " * (position // 2) + "Orion" + " b" * ((476000 - position) // 2)
    assert "Orion" in excerpt(text, ["Orion"], 300)


@pytest.mark.parametrize("question", ["Was hat sich seit letzter Woche geändert?", "What has changed since last week?"])
def test_changes_no_title_filter(question):
    assert wants_outline(question) and not keywords(question)
    assert not wants_outline(question + " In Notion")


async def test_no_implicit_web_comparison():
    store = AsyncMock()
    wiki = AsyncMock()
    text, sources = await Outline(store, wiki, AsyncMock(), _make_settings()).search_outline(
        1, "Vergleiche meine EU-AI-Act-Unterlagen mit dem aktuellen Stand."
    )
    assert "getrennt" in text and not sources and not wiki.mock_calls
