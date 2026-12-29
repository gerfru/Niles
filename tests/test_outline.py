"""Outline boundary checks: no network or production credentials."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from niles.actions.outline import Document, Outline, OutlineError, Result, keywords, select_hits, wants_outline
from niles.actions.settings import SettingsAction
from niles.crypto import FieldEncryptor
from niles.outline_store import Connection, Hit, OutlineStore
from niles.sync.outline import embed_passages, passages, restore_splits
from niles.sources.web._chat import outline_preview
from niles.sources.web._settings import outline_connection, outline_status
from tests.evals.outline_cases import answer_status, matches_facts, meets_minimum
from tests.test_web import _auth_cookies, _csrf_headers, _make_request, _make_settings, _send, _stream

KEY = "ol_api_" + "a" * 38
ORIGIN = "https://wiki.example.invalid"


def test_fact_check_requires_the_value_on_the_correct_source_line():
    text = "Auswertung\nMontag [1]\nPort 8000 [2]"
    assert matches_facts(text, [5, 10], {5: "Montag", 10: "8000"})
    assert not matches_facts(text, [10, 5], {5: "Montag", 10: "8000"})
    assert not matches_facts(text, [5, 10], {10: "800"})


def test_answer_evaluation_does_not_count_errors_as_abstention_or_links_as_correctness():
    assert answer_status(set(), set(), "Quelle nicht erreichbar") == "error"
    assert answer_status(set(), set(), "In den gefundenen Auszügen nicht belegt.") == "abstain"
    assert answer_status(set(), {1}, "Text") == "unexpected"
    assert answer_status({1, 2}, {1}, "Text") == "incomplete"
    assert answer_status({1, 2}, {1, 2}, "Text") == "review"


def test_outline_gate_requires_abstention_in_both_groups_even_with_perfect_source_sets():
    result = dict(review=70, multi_review=10, revision_review=6, abstain=20, error=0)
    assert meets_minimum(result)
    assert not meets_minimum({**result, "abstain": 19})
    assert not meets_minimum({**result, "multi_review": 8})
    assert not meets_minimum({**result, "review": 62})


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
    assert any(
        "# Betrieb\n## Netz\n\n```sh\n# Orion\n\necho LAB42\n```" in part for part in passages("Titel", text).values()
    )


@pytest.mark.parametrize(
    "origin", ["http://insecure", "https://user@host", "https://wiki/path", "https://wiki?query", ""]
)
def test_reject_invalid_origin(origin):
    with pytest.raises(ValidationError, match="HTTPS"):
        _make_settings(
            feature_outline=True, outline_base_url=origin, credential_encryption_key=FieldEncryptor.generate_key()
        )


async def test_personal_key_bound_to_owner_and_origin():
    pool = MagicMock()
    pool.fetchrow = AsyncMock()
    db = pool.acquire.return_value.__aenter__.return_value
    db.transaction = MagicMock()
    db.execute = AsyncMock()
    store = OutlineStore(pool, FieldEncryptor(FieldEncryptor.generate_key()), ORIGIN)
    conn = Connection(uuid4(), uuid4(), KEY)
    await store.save(7, conn)
    ciphertext = db.execute.await_args.args[-1]
    assert KEY not in ciphertext and KEY not in repr(conn)
    pool.fetchrow.return_value = dict(
        workspace_id=conn.workspace, account_id=conn.account, ciphertext=ciphertext, connection_id=None, indexed_at=None
    )
    assert await store.get(7) == conn
    assert pool.fetchrow.await_args.args[1:] == (7, ORIGIN)


@pytest.mark.parametrize("method", [_send, _stream])
async def test_web_turn_is_ephemeral(method):
    settings = _make_settings(
        feature_outline=True, outline_base_url=ORIGIN, credential_encryption_key=FieldEncryptor.generate_key()
    )
    request = _make_request(settings=settings, cookies=_auth_cookies(), headers=_csrf_headers())
    state = request.app.state

    async def stream(uid, message):
        assert (uid, message) == (1, question)
        hits = [{"kind": "outline", "title": "Treffer", "url": ORIGIN + "/doc/example"}]
        yield Result("Gefunden", hits, pending=True)
        yield Result("Geprüft", hits)

    state.agent.outline.stream_outline = stream
    question = "Was steht in meinen Unterlagen zum EU AI Act?"
    response = await method(request, question)
    assert response.headers["cache-control"] == "no-store"
    if method == _stream:
        body = "".join([part async for part in response.body_iterator])
        assert '"private": true' in body and body.index("Treffer") < body.index("Gepr")
    else:
        assert "Nicht im Verlauf" in response.body.decode() and "Suchtreffer" in response.body.decode()
    state.chat_store.maybe_set_title.assert_not_awaited()
    state.agent.process_event.assert_not_awaited()
    state.agent.process_event_stream.assert_not_called()
    assert not state.history.mock_calls


def test_only_supplement_one_strong_multipart_hit_from_original_ranking():
    strong = Hit(uuid4(), 1, b"a", 0.5)
    same_doc = Hit(strong.document, 1, b"b", 0.29)
    second = Hit(uuid4(), 1, b"c", 0.20)
    weak = Hit(uuid4(), 1, b"d", 0.199)
    assert select_hits([strong, second]) == [strong]
    assert select_hits([second], [], [weak]) == []
    assert select_hits([strong, weak], [strong], [second]) == [strong]
    assert select_hits([same_doc, second, weak], [strong], []) == [strong, second]
    assert select_hits([strong, same_doc, second], [strong], [Hit(uuid4(), 1, b"e", 0.6)])[-1].digest == b"e"


@pytest.mark.parametrize("joiner", ["und", "and"])
async def test_two_topics_share_one_batch_and_keep_both_sources(joiner):
    now = datetime.now(UTC)
    conn = Connection(uuid4(), uuid4(), KEY, uuid4(), now)
    store = AsyncMock()
    model = AsyncMock()
    action = Outline(store, AsyncMock(), model, _make_settings())
    docs = [
        Document(
            id=uuid4(),
            title=title,
            text=title + " details",
            url=f"/doc/{title}",
            revision=1,
            publishedAt=now,
            createdAt=now,
            updatedAt=now,
            deletedAt=None,
            archivedAt=None,
        )
        for title in ("Alpha", "Beta", "Gamma", "Delta")
    ]
    by_id = {doc.id: doc for doc in docs}
    action._with_path = AsyncMock(side_effect=lambda key, uid: by_id[uid])
    a, b, c, d = [Hit(doc.id, 1, next(iter(passages(doc.title, doc.text))), 0.6) for doc in docs]
    store.search.side_effect = [[a, c, d], [a], [b]]
    model.post.return_value = httpx.Response(
        200, request=httpx.Request("POST", "http://localhost/api/embed"), json={"embeddings": [[1] * 768] * 3}
    )
    question = f"Alpha {joiner} Beta"
    found, excerpts = await action._retrieve(1, conn, question)
    model.post.assert_awaited_once()
    assert model.post.await_args.kwargs["json"]["input"] == [
        f"search_query: {question}",
        "search_query: Alpha",
        "search_query: Beta",
    ]
    assert found == docs[:3] and excerpts == [doc.text for doc in found]
    assert all(call.args[:2] == (1, conn) for call in store.search.await_args_list)

    store.search.side_effect = [[a, Hit(b.document, b.revision, b.digest, 0.25)], [a], []]
    docs[0].revision += 1
    with pytest.raises(OutlineError, match="Keine aktuellen"):
        await action._retrieve(1, conn, question)


async def test_private_stream_clears_hits_if_chat_access_changes():
    settings = _make_settings(
        feature_outline=True, outline_base_url=ORIGIN, credential_encryption_key=FieldEncryptor.generate_key()
    )
    request = _make_request(settings=settings, cookies=_auth_cookies(), headers=_csrf_headers())
    state = request.app.state

    async def stream(uid, message):
        hits = [{"kind": "outline", "title": "Treffer", "url": ORIGIN + "/doc/example"}]
        yield Result("Verfügbar", hits, pending=True)
        state.chat_store.send_context.return_value = None
        yield Result("Vertraulich", hits, hits)

    state.agent.outline.stream_outline = stream
    response = await _stream(request, "Finde meine Outline-Dokumente")
    first, replacement, done = [json.loads(part.removeprefix("data: ")) async for part in response.body_iterator]
    assert first["hits"] and replacement["hits"] == [] and done["sources"] == []
    assert "Vertraulich" not in replacement["text"]


async def test_sync_reuses_unchanged_passage_and_never_finishes_partial_listing():
    conn = Connection(uuid4(), uuid4(), KEY, uuid4())
    store = AsyncMock()
    store.fingerprints.return_value = dict.fromkeys(passages("Test", "# A\nAlt\n# B\nBleibt"), 1)
    now = "2026-01-01T00:00:00Z"
    doc = dict(
        id=str(uuid4()),
        title="Test",
        text="# A\nNeu\n# B\nBleibt",
        revision=2,
        url="/doc/test",
        publishedAt=now,
        createdAt=now,
        updatedAt=now,
        archivedAt=None,
        deletedAt=None,
    )
    model = AsyncMock()
    model.post.return_value = httpx.Response(
        200, request=httpx.Request("POST", "http://localhost/api/embed"), json={"embeddings": [[1] * 768]}
    )
    action = Outline(store, AsyncMock(), model, _make_settings())
    action._post = AsyncMock(return_value={"data": [doc], "pagination": {"offset": 0, "total": 2, "nextPath": None}})
    with pytest.raises(OutlineError, match="unvollständig"):
        await action.sync_connection(conn)
    assert model.post.await_args.kwargs["json"]["input"] == ["search_document: Test\n# A\nNeu"]
    assert len(store.replace.await_args.args[-1]) == 1
    store.finish.assert_not_awaited()


async def test_embedding_limit_preserves_every_character_and_reconstructs_individual_hits():
    text = "Äpfel 🍎 /usr/local/bin/ " * 6
    chunks = passages("Test", text + "\n# Ende\nOK")
    original = chunks.copy()
    accepted = []

    def model(request):
        payload = json.loads(request.content)
        assert payload["truncate"] is False
        parts = [s.removeprefix("search_document: Test\n") for s in payload["input"]]
        if any(len(part) > 40 for part in parts):
            return httpx.Response(400, json={"error": "input exceeds maximum context length"})
        accepted.extend(parts)
        return httpx.Response(200, json={"embeddings": [[1.0] * 768 for _ in parts]})

    async with httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(model)) as client:
        vectors = await embed_passages(client, "Test", chunks, list(chunks))
    assert "".join(accepted) == "".join(original.values())
    assert vectors.keys() == chunks.keys()
    for key in vectors:
        live = original.copy()
        restore_splits(live, [key])
        assert live[key] == chunks[key]
    restore_splits(original, vectors)
    assert original == chunks


async def test_document_rejection_keeps_previous_revision_and_indexes_later_documents(caplog):
    conn = Connection(uuid4(), uuid4(), KEY, uuid4())
    store = AsyncMock()
    store.fingerprints.return_value = {}
    now = datetime.now(UTC)
    docs = [
        Document(
            id=uuid4(),
            title="Test",
            text=body,
            url="/doc/test",
            revision=2,
            createdAt=now,
            updatedAt=now,
            publishedAt=now,
            archivedAt=None,
            deletedAt=None,
        )
        for body in ("confidential", "next")
    ]
    model = AsyncMock()
    request = httpx.Request("POST", "http://localhost/api/embed")
    model.post.side_effect = [
        httpx.Response(400, request=request, json={"error": "confidential"}),
        httpx.Response(200, request=request, json={"embeddings": [[1] * 768]}),
    ]
    action = Outline(store, AsyncMock(), model, _make_settings())
    action._post = AsyncMock(
        return_value={"data": [d.model_dump() for d in docs], "pagination": {"offset": 0, "total": 2, "nextPath": None}}
    )
    await action.sync_connection(conn)
    store.replace.assert_awaited_once()
    assert store.replace.await_args.args[1] == docs[1].id
    store.finish.assert_not_awaited()
    assert "nicht indexiert" in caplog.text and "confidential" not in caplog.text


async def test_connection_does_not_expose_internal_error():
    request = _make_request(cookies=_auth_cookies(), headers=_csrf_headers())
    request.form = AsyncMock(return_value={"key": KEY})
    agent = request.app.state.agent
    agent.outline.connect = AsyncMock(side_effect=OutlineError("internal detail"))
    response = await outline_connection(request, request.auth, agent)
    agent.outline.connect.assert_awaited_once()
    assert response.headers["HX-Retarget"] == "#outline-error"
    assert "internal detail" not in bytes(response.body).decode()


async def test_connection_requires_csrf():
    request = _make_request(cookies=_auth_cookies())
    response = await outline_connection(request, request.auth, request.app.state.agent)
    assert response.status_code == 403
    assert not request.app.state.agent.mock_calls


@pytest.mark.parametrize(
    "status, label",
    [(None, "Getrennt"), ((None, 3), "Erster Abgleich"), ((datetime.now(UTC), 7), "7 Dokumente indexiert")],
)
async def test_personal_outline_status(status, label):
    request = _make_request(cookies=_auth_cookies())
    agent = request.app.state.agent
    agent.outline.store.origin = ORIGIN
    agent.outline.store.status.return_value = status
    response = await outline_status(request, request.auth, agent)
    agent.outline.store.status.assert_awaited_once_with(1)
    assert response.headers["cache-control"] == "no-store"
    assert label in response.body.decode() and ORIGIN + "/settings/api-keys" in response.body.decode()
    assert ("Verbindung trennen" in response.body.decode()) == bool(status)
    agent.outline.store.get.assert_not_awaited()


@pytest.mark.parametrize("case", ["pdf", "csrf", "foreign", "external", "spoofed", "revoked", "expired_session"])
async def test_outline_preview(case, caplog):
    request = _make_request(cookies=_auth_cookies(), headers={} if case == "csrf" else _csrf_headers())
    agent = request.app.state.agent
    doc_id, file_id = uuid4(), uuid4()
    now = datetime.now(UTC)
    store = AsyncMock()
    store.origin = ORIGIN
    store.get.return_value = Connection(uuid4(), uuid4(), KEY, uuid4(), now)
    payload = b"%PDF-1.7\n%%EOF"
    reads = 0

    def wiki(req):
        nonlocal reads
        if req.url.path == "/api/files.get":
            assert not req.headers.get("authorization") and not req.headers.get("cookie")
            if case == "expired_session":
                request.app.state.user_store.get_by_id.return_value = None
            return httpx.Response(
                200,
                headers={"Content-Type": "application/pdf"},
                stream=httpx.ByteStream(b"!" * len(payload) if case == "spoofed" else payload),
            )
        assert req.headers["authorization"] == "Bearer " + KEY
        if req.url.path == "/api/documents.info":
            reads += 1
            if case == "revoked" and reads > 1:
                return httpx.Response(403)
            doc = dict(
                id=str(doc_id),
                title="Labor",
                text=f"[PDF](/api/attachments.redirect?id={file_id})",
                url="/doc/lab",
                revision=1,
                createdAt=now.isoformat(),
                updatedAt=now.isoformat(),
                publishedAt=now.isoformat(),
                archivedAt=None,
                deletedAt=None,
            )
            return httpx.Response(200, json={"data": {"document": doc}})
        if req.url.path == "/api/attachments.list":
            file = dict(
                id=str(file_id),
                documentId=str(uuid4() if case == "foreign" else doc_id),
                size=len(payload),
                name="Test.pdf",
                contentType="application/pdf",
            )
            return httpx.Response(200, json={"data": [file], "pagination": {"total": 1}})
        assert req.url.path == "/api/attachments.redirect" and case != "foreign"
        origin = "https://other.invalid" if case == "external" else ORIGIN
        return httpx.Response(302, headers={"Location": origin + "/api/files.get?sig=private-test"})

    transport = httpx.MockTransport(wiki)
    async with httpx.AsyncClient(base_url=ORIGIN, transport=transport) as client:
        agent.outline = Outline(store, client, AsyncMock(), _make_settings(), files=transport)
        response = await outline_preview(request, request.auth, agent, doc_id, file_id)
    if case == "pdf":
        assert response.body == payload and response.media_type == "application/pdf" and reads == 2
        assert "no-store" in response.headers["cache-control"]
    else:
        assert response.status_code == 403 and payload not in response.body
    assert "private-test" not in caplog.text and KEY not in caplog.text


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
        "wrong_number",
        "find",
        "embed_down",
        "not_ready",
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
    conn = Connection(uuid4(), uuid4(), KEY, uuid4(), datetime.now(UTC))
    if failure == "not_ready":
        conn = Connection(uuid4(), uuid4(), KEY, uuid4())
    store.get.side_effect = [conn, conn, None if failure == "disconnected" else conn]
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
    digest = next(iter(passages(doc["title"], doc["text"])))
    store.search.return_value = [] if failure == "no_result" else [Hit(UUID(doc["id"]), 1, digest, 0.6)]

    def wiki(request):
        nonlocal reads
        assert request.headers["authorization"] == "Bearer " + KEY
        assert "cookie" not in request.headers
        if not reads:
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
        if request.url.path == "/api/embed":
            if failure == "embed_down":
                return httpx.Response(404)
            assert json.loads(request.content)["truncate"] is False
            return httpx.Response(200, json={"embeddings": [[1.0] * 768]})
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
        if failure == "wrong_number":
            claim["text"] = "Port 8080"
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
        stream = Outline(store, client, ollama, _make_settings()).stream_outline(
            1, "Finde Orion" if failure == "find" else "Orion"
        )
        first = await anext(stream)
        assert model_calls == 0
        if first.pending:
            assert first.hits and not first.sources
            result = await anext(stream)
        else:
            result = first
        text, sources = result.text, result.sources
        if failure in {"revoked", "deleted", "updated", "disconnected"}:
            assert not result.hits
        if failure == "missing_model":
            assert result.hits and "qwen3:8b" in text
        if failure == "find":
            assert result.hits and not result.sources and not model_calls
        if failure in {"embed_down", "not_ready"}:
            assert ("Embedding" if failure == "embed_down" else "noch nicht bereit") in text
            store.search.assert_not_awaited()
        if failure == "wrong_number":
            assert "8080" not in text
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
    assert any("Orion" in part for part in passages("Test", text).values())


def test_long_table_and_code_keep_context():
    text = "# Übersicht\n| Name | Wert |\n|---|---|\n" + "".join(f"| Test | {i} |\n" for i in range(200))
    chunks = list(passages("Test", text).values())
    assert len(chunks) > 1 and all(part.startswith("# Übersicht\n| Name | Wert |") for part in chunks)
    code = list(passages("Test", "```sh\n" + "".join(f"echo {i}\n" for i in range(300)) + "```").values())
    assert len(code) > 1 and all(part.startswith("```") and "\necho " in part for part in code)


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
