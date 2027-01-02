"""Outline boundary checks: no network or production credentials."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from niles.actions.outline import (
    Answer,
    Document,
    Outline,
    OutlineError,
    Result,
    _fit_readings,
    _reading,
    keywords,
    select_hits,
    wants_outline,
)
from niles.actions.settings import SettingsAction
from niles.crypto import FieldEncryptor
from niles.outline_store import Connection, Hit, OutlineStore
from niles.sync.outline import embed_passages, passages, restore_splits
from niles.tokens import count_tokens
from niles.sources.web._chat import outline_preview
from niles.sources.web._settings import outline_connection, outline_status
from niles.actions.outline_citations import CitationError, parse_citations
from tests.evals.outline_citations import check_citations
from tests.test_web import _auth_cookies, _csrf_headers, _make_request, _make_settings, _send, _stream

KEY = "ol_api_" + "a" * 38
ORIGIN = "https://wiki.example.invalid"


def test_citations_bind_each_claim_to_the_sent_sources():
    evidence = [
        {"source": 1, "title": "Projekt / Betrieb", "text": "Frist 30 Tage"},
        {"source": 2, "title": "Entwurf", "text": "Frist 90 Tage"},
    ]
    text = "- Beschluss: 30 Tage. [1]\n\n2. Entwurf: 90 Tage [2].\nAbweichung [1] [2]"
    claims = [("Beschluss: 30 Tage.", {1}), ("Entwurf: 90 Tage", {2}), ("Abweichung", {1, 2})]
    assert parse_citations(text, evidence, scoped=False) == (claims, [])
    assert check_citations(text, evidence, ["Betrieb", "Entwurf"], {0: "30", 1: "90"}, "Fristen?") == "Wert+Quelle"
    assert parse_citations("NICHT_BELEGT", evidence, scoped=False) == ([], [])


TWO_PAGES = [{"source": 1, "text": "30 Tage"}, {"source": 2, "text": "90 Tage"}]


@pytest.mark.parametrize(
    "bad,reason",
    [
        ("Ohne Quelle", "Fehlende oder ungültige Quelle"),
        ("Die Fristen sind:", "Fehlende oder ungültige Quelle"),
        ("Angabe [1] weiterer Text", "Fehlende oder ungültige Quelle"),
        ("Frist 30 Tage [1]. Frist 90 Tage", "Fehlende oder ungültige Quelle"),
        ("Ohne Quelle. Mit Quelle [1]", "Aussage ohne eindeutigen Beleg"),
        ("Mischung [1] [0]", "Fehlende oder ungültige Quelle"),
        ("Kaputt [1][x]", "Fehlende oder ungültige Quelle"),
        ("Falsch [99]", "Quellennummer"),
        ("Source 1 states Frist [2]", "Quellennummer"),
        ("Standort mit A2B [1]", "Kennung ohne Beleg"),
        ("Starte backup.sh [1]", "Dateiname ohne Beleg"),
        ("Frist 90 Tage [1]", "Zahl ohne Beleg"),
        ("Frist 30 Tage [2]", "Zahl ohne Beleg"),
        ("Frist 30.5 Tage [1]", "Zahl ohne Beleg"),
        ("Frist 30 Tage [1]. Frist 90 Tage [1]", "Zahl ohne Beleg"),
    ],
)
def test_only_the_line_without_valid_evidence_is_removed(bad, reason):
    for text in ("Erste Angabe [1]\n" + bad, bad + "\nErste Angabe [1]"):
        assert parse_citations(text, TWO_PAGES, scoped=True) == ([("Erste Angabe", {1})], [reason])
    with pytest.raises(CitationError, match=reason):
        parse_citations(bad, TWO_PAGES, scoped=True)


@pytest.mark.parametrize("marker", ["", " [1]"])
@pytest.mark.parametrize(
    "bad,reason",
    [
        ("NICHT_BELEGT aber doch", "Antwortformat"),
        ("https://example.invalid", "URL/Werkzeug"),
        ("Siehe example.invalid", "URL/Werkzeug"),
        ("Siehe javascript:alert(1)", "URL/Werkzeug"),
        ('{"name":"search","arguments":{}}', "URL/Werkzeug"),
        ('{\n"name":"search",\n"arguments":{"q":"Frist"}\n}', "URL/Werkzeug"),
        ('Werte {a}: {"name":"search","arguments":{}}', "URL/Werkzeug"),
        ("```tool_code\nsearch()\n```", "URL/Werkzeug"),
    ],
)
def test_links_and_tool_calls_reject_the_entire_answer(bad, reason, marker):
    for text in ("Erste Angabe [1]\n" + bad + marker, bad + marker + "\nErste Angabe [1]"):
        with pytest.raises(CitationError, match=reason):
            parse_citations(text, TWO_PAGES, scoped=True)


def test_citation_marker_alone_cannot_supply_a_value_or_correct_a_wrong_source():
    evidence = [{"source": 1, "title": "A", "text": "Nord 1"}, {"source": 2, "title": "B", "text": "Süd"}]
    for text, value in [("Nord [2]", "Nord"), ("Nord [1]", "1")]:
        assert check_citations(text, evidence, ["A", "B"], {0: value}, "Ort?") == "Sollwert/Quelle offen"


def test_scoped_lab_accepts_only_cited_page_identifiers_and_neutral_headings():
    evidence = [
        {"source": 1, "title": "Projekt 2", "parents": "Standort 3", "text": "Port 8002"},
        {"source": 2, "title": "Projekt 4", "text": "Port 8004"},
    ]
    valid = "## Überblick\nProjekt 2 nutzt Port 8002 [1]."
    claim = ("Projekt 2 nutzt Port 8002", {1})
    assert parse_citations(valid, evidence, scoped=True) == ([claim], [])
    with pytest.raises(ValueError):
        parse_citations(valid, evidence, scoped=False)
    for text in (
        "Projekt 2 nutzt Port 2 [1]",
        "Standort 3 [1]",
        "Projekt 4 [1]",
        "Projekt 2.5 [1]",
        "Antwort:",
        "Projekt 2 [99]",
    ):
        with pytest.raises(ValueError):
            parse_citations(text, evidence, scoped=True)


def test_technical_citations_require_exact_filenames_and_signed_values():
    evidence = [{"source": 1, "title": "Plan", "text": "Skript backup.sh und config.yaml: −5 Grad"}]
    for text in ("backup.sh und config.yaml: -5 Grad [1]", "Temperatur −5 Grad [1]"):
        assert parse_citations(text, evidence, scoped=True) == ([(text[:-4], {1})], [])
    for text in ("5 Grad", "anderes.sh", "example.org", "https://backup.sh", "backup.sh/path", "backup.sh?x"):
        with pytest.raises(ValueError):
            parse_citations(text + " [1]", evidence, scoped=True)
    evidence[0]["text"] = "5 Grad"
    with pytest.raises(ValueError):
        parse_citations("−5 Grad [1]", evidence, scoped=True)
    with pytest.raises(OutlineError):
        Answer(claims=[dict(text="−5 Grad", quote="5 Grad", source=1)]).verified(["5 Grad"])


@pytest.mark.parametrize("count", [8, 9, 10])
def test_json_overview_supports_all_selected_pages(count):
    excerpts = [f"Seite {i}" for i in range(1, count + 1)]
    answer = Answer(claims=[dict(text=t, quote=t, source=i) for i, t in enumerate(excerpts, 1)])
    assert answer.verified(excerpts) == [(t, {i}) for i, t in enumerate(excerpts, 1)]


def test_scoped_citations_normalize_question_echoes_and_matching_source_labels():
    evidence = [{"source": 1, "text": "Nord"}, {"source": 2, "text": "Süd 84"}]
    question = "Wo ist A? Wo ist B?"
    assert parse_citations(
        "Wo ist A?\nSource 2 states Süd 84 [2]\nWo ist B?\nNord [1]", evidence, scoped=True, question=question
    ) == ([("The source states Süd 84", {2}), ("Nord", {1})], [])
    for raw in (question + "\nNICHT_BELEGT", "NICHT_BELEGT [1] [2]", "Nicht belegt."):
        assert parse_citations(raw, evidence, scoped=True, question=question) == ([], [])
    for raw in ("Wo ist C?\nNord [1]", "Wo ist A?\nNord [1]\nWo ist B?", "Source 2 states Süd [1] [2]\nNord [1]"):
        claims, removed = parse_citations(raw, evidence, scoped=True, question=question)
        assert claims == [("Nord", {1})] and len(removed) == 1
    for raw in (
        "Wo ist A?\nNICHT_BELEGT",
        "Source 1 states Süd 84 [2]",
        "Source 2 states Süd 15 [2]",
        "Source 2 states Süd [1] [2]",
        "NICHT_BELEGT [3]",
        "NICHT_BELEGT [1]\nNord [1]",
    ):
        with pytest.raises(ValueError):
            parse_citations(raw, evidence, scoped=True, question=question)


def test_scoped_lab_does_not_infer_a_gateway_from_a_matching_project_number():
    evidence = [
        {"source": 1, "title": "Projekt 4", "text": "LAB4 nutzt Port 8004"},
        {"source": 2, "title": "Standort 4", "text": "Zugang über Gateway4"},
    ]
    claims, removed = parse_citations("Projekt 4 nutzt LAB4 [1]. Standort 4 nutzt Gateway4 [2].", evidence, scoped=True)
    assert len(claims) == 2 and not removed
    with pytest.raises(ValueError, match="Kennung ohne Beleg"):
        parse_citations("Gateway4 nutzt im Projekt 4 Port 8004 [1].", evidence, scoped=True)


async def test_cannot_change_dialog_model():
    store = AsyncMock()
    with pytest.raises(ValueError, match="gemma4:12b-it-qat"):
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
    assert found == docs[:3] and [r.matches for r in excerpts] == [doc.text for doc in found]
    assert all(call.args[:2] == (1, conn) for call in store.search.await_args_list)

    store.search.side_effect = [[a, Hit(b.document, b.revision, b.digest, 0.25)], [a], []]
    docs[0].revision += 1
    with pytest.raises(OutlineError, match="Keine aktuellen"):
        await action._retrieve(1, conn, question)


def test_reading_preserves_split_order_and_merges_neighbor_windows():
    chunks = passages("Test", "# A\nAlpha\n# B\nBravo\n# C\nCharlie\n# D\nDelta\n# E\nEcho\n# F\nFoxtrot")
    _, b, _, d, _, _ = chunks
    reading = _reading(chunks, [d, b + b"1", b + b"0"])
    assert reading and reading.matches == "# B\nBravo\n\n# D\nDelta"
    assert reading.window == "\n\n".join(list(chunks.values())[:5])
    assert _reading(chunks, [d, b + b"2"]) is None


def test_reading_reserves_late_hits_before_expanding_short_pages():
    now = datetime.now(UTC)
    texts = ["# A\nStart\n# B\nEnde", "Vorlauf\n" * 800 + "# C\nNachbar\n# D\nTreffer"]
    docs = [
        Document(
            id=uuid4(),
            title="Test",
            text=text,
            url="/doc/test",
            revision=1,
            publishedAt=now,
            createdAt=now,
            updatedAt=now,
            archivedAt=None,
            deletedAt=None,
        )
        for text in texts
    ]
    readings = []
    for text in texts:
        chunks = passages("Test", text)
        reading = _reading(chunks, [next(reversed(chunks))])
        assert reading
        readings.append(reading)
    assert _fit_readings(docs, readings, 200) == [texts[0], "# C\nNachbar\n\n# D\nTreffer"]
    required = sum(count_tokens(r.matches) for r in readings)
    assert _fit_readings(docs, readings, required) == [r.matches for r in readings]
    with pytest.raises(OutlineError, match="Kontext zu klein"):
        _fit_readings(docs, readings, required - 1)


async def test_late_neighbor_is_citable_in_one_budgeted_request():
    now = datetime.now(UTC)
    text = 'Archiv: "alte Vorgabe" C:\\alt\\.\n' * 1000 + "# Alarm\nRufe die Leitstelle.\n# Kontakt\nDurchwahl 4817"
    doc = Document(
        id=uuid4(),
        title="Alarmplan",
        text=text,
        url="/doc/alarm",
        revision=1,
        publishedAt=now,
        createdAt=now,
        updatedAt=now,
        archivedAt=None,
        deletedAt=None,
    )
    chunks = passages(doc.title, doc.text)
    reading = _reading(chunks, [list(chunks)[-2]])
    assert reading and "4817" not in reading.matches
    model = AsyncMock()
    model.post.return_value = httpx.Response(
        200,
        request=httpx.Request("POST", "http://localhost/api/chat"),
        json={
            "message": {"content": json.dumps({"claims": [{"text": "4817", "source": 1, "quote": "Durchwahl 4817"}]})}
        },
    )
    action = Outline(AsyncMock(), AsyncMock(), model, _make_settings(llm_num_ctx=4096, outline_free_text_answers=False))
    answer, used = await action._answer("Welche Durchwahl hat die Leitstelle?", [doc], [reading])
    assert used == [0] and "4817 [1]" in answer
    model.post.assert_awaited_once()
    messages = model.post.await_args.kwargs["json"]["messages"]
    assert "Leitstelle" in messages[1]["content"] and "Durchwahl 4817" in messages[1]["content"]
    assert sum(count_tokens(m["content"]) for m in messages) + 850 <= 4096


@pytest.mark.parametrize(
    "reply",
    [
        "valid",
        "invalid",
        "empty",
        "length",
        "tool",
        "missing_stop",
        "partial_first",
        "partial_last",
        "partial_invalid",
        "intro",
        "uncited",
        "link",
    ],
)
async def test_free_outline_rechecks_and_links_only_verified_pages(reply, caplog):
    now = datetime.now(UTC)
    store, model = AsyncMock(), AsyncMock()
    store.origin = ORIGIN
    store.get.return_value = Connection(uuid4(), uuid4(), KEY, uuid4(), now)
    docs = [
        Document(
            id=uuid4(),
            title=title,
            text=text,
            url=f"/doc/{i}",
            revision=1,
            publishedAt=now,
            createdAt=now,
            updatedAt=now,
            deletedAt=None,
            archivedAt=None,
        )
        for i, (title, text) in enumerate(
            [("Port West", "Weitere Hinweise"), ("Netz / Ost", "Gateway4 am Netz"), ("Port Ost Details", "Port 8004")]
        )
    ]
    docs[1]._parents = [(uuid4(), "Region")]
    store.search.return_value = [Hit(d.id, 1, next(iter(passages(d.title, d.text))), 0.6) for d in docs]
    message = {"content": "Port 8004 [2]\nGateway4 am Port 8004 [1] [2]"}
    if reply == "invalid":
        message["content"] += "\nFalsche Angabe 9999 [3]"
    if reply == "empty":
        message["content"] = "NICHT_BELEGT"
    if reply.startswith("partial"):
        line = "Port 9999 [2]" if reply == "partial_invalid" else "Port 8004 [2]"
        message["content"] = f"NICHT_BELEGT\n{line}" if reply == "partial_first" else f"{line}\nNICHT_BELEGT"
    if reply == "intro":
        message["content"] = "Das steht fest.\n" + message["content"]
    if reply == "uncited":
        message["content"] = "Geheimwort Bernstein"
    if reply == "link":
        message["content"] += "\nSiehe bernstein.invalid"
    if reply == "tool":
        message["tool_calls"] = [{"function": {"name": "search"}}]
    result = {"message": message, "done_reason": "length" if reply == "length" else "stop"}
    if reply == "missing_stop":
        del result["done_reason"]
    count = 3 if reply.startswith("partial") else 1
    model.post.side_effect = [
        httpx.Response(
            200, request=httpx.Request("POST", "http://localhost/api/embed"), json={"embeddings": [[1] * 768] * count}
        ),
        httpx.Response(200, request=httpx.Request("POST", "http://localhost/api/chat"), json=result),
    ]
    action = Outline(store, AsyncMock(), model, _make_settings())
    by_id = {d.id: d for d in docs}
    action._with_path = AsyncMock(side_effect=lambda key, uid: by_id[uid])
    question = (
        "Welcher Port für Gateway4 in Ost und welche Sicherung?"
        if reply.startswith("partial")
        else "Welcher Port für Gateway4 in Ost?"
    )
    with caplog.at_level("INFO", logger="niles.actions.outline"):
        _, final = [r async for r in action.stream_outline(1, question)]
    text, sources = final.text, final.sources
    assert len(final.hits) == 3
    assert action._with_path.await_count == 6 and store.get.await_count >= 2
    assert model.post.await_count == 2
    request = model.post.await_args.kwargs["json"]
    assert request["model"] == "gemma4:12b-it-qat" and "Mira leads the choir" in request["messages"][0]["content"]
    assert not request["think"] and "format" not in request and request["options"]["temperature"] == 0.7
    evidence = json.loads(request["messages"][1]["content"].splitlines()[-2])
    assert evidence[0]["title"] == "Netz / Ost" and evidence[0]["parents"] == ["Region"]
    assert evidence[0]["text"] == docs[1].text
    assert [item["text"] for item in evidence] == [docs[i].text for i in (1, 2, 0)]
    notice = "Teilantwort: Nicht alle Angaben konnten belegt werden.\n"
    if reply in ("valid", "invalid", "intro"):
        assert text == ("" if reply == "valid" else notice) + "Port 8004 [1]\nGateway4 am Port 8004 [2] [1]"
        assert [s["url"] for s in sources] == [ORIGIN + docs[i].url for i in (2, 1)]
    elif reply in ("partial_first", "partial_last"):
        assert "Teilantwort" in text and "Port 8004 [1]" in text and "NICHT_BELEGT" not in text
        assert [s["url"] for s in sources] == [ORIGIN + docs[2].url]
    else:
        assert "8004" not in text and "9999" not in text and not sources
        assert ("nicht belegt" in text) == (reply == "empty")
    reason = {
        "invalid": "1 Zeilen ohne gültigen Beleg entfernt (Zahl ohne Beleg)",
        "intro": "1 Zeilen ohne gültigen Beleg entfernt (Fehlende oder ungültige Quelle)",
        "partial_invalid": "verworfen: Zahl ohne Beleg",
        "uncited": "verworfen: Fehlende oder ungültige Quelle",
        "link": "verworfen: URL/Werkzeug",
        "tool": "verworfen: Werkzeugaufruf",
        "length": "verworfen: Antwort zu lang",
        "missing_stop": "verworfen: Keine vollständige",
    }.get(reply)
    assert reason in caplog.text if reason else not caplog.text
    assert not any(word in caplog.text for word in ("8004", "9999", "steht fest", "Gateway", "ernstein"))


async def test_overview_fits_seven_long_pages_in_one_model_call():
    now = datetime.now(UTC)
    docs = [
        Document(
            id=uuid4(),
            title=f"Projekt Orion - Planung und technische Dokumentation - Abschnitt {i}",
            text=f"Marker{i} " + 'Ein "Zitat" mit Pfad C:\\Ordner\\Datei.\n' * 90,
            url=f"/doc/test-{i}",
            revision=1,
            publishedAt=now,
            createdAt=now,
            updatedAt=now,
            archivedAt=None,
            deletedAt=None,
        )
        for i in range(7)
    ]
    model = AsyncMock()
    model.post.return_value = httpx.Response(
        200,
        request=httpx.Request("POST", "http://localhost/api/chat"),
        json={"message": {"content": json.dumps({"claims": [{"text": "Marker6", "source": 7, "quote": "Marker6"}]})}},
    )
    action = Outline(AsyncMock(), AsyncMock(), model, _make_settings(llm_num_ctx=4096, outline_free_text_answers=False))
    text, used = await action._answer("Worum geht es in Projekt Orion?", docs, None)
    assert used == [6] and "Marker6 [1]" in text and "Teilüberblick (1 von 7 Seiten) aus gekürzten Auszügen" in text
    model.post.assert_awaited_once()
    payload = model.post.await_args.kwargs["json"]
    assert sum(count_tokens(m["content"]) for m in payload["messages"]) + 850 <= payload["options"]["num_ctx"]
    prompt = payload["messages"][1]["content"]
    assert all(f"Marker{i}" in prompt for i in range(7))


@pytest.mark.parametrize(
    "mode", ["overview", "empty", "revoked", "wrong_parent", "ambiguous", "short", "free", "free_revoked"]
)
async def test_outline_overview_from_nested_hit(mode):
    now = datetime.now(UTC)
    store = AsyncMock()
    store.origin = ORIGIN
    store.get.return_value = Connection(uuid4(), uuid4(), KEY, uuid4(), now)

    def page(title, text, parent=None):
        return Document(
            id=uuid4(),
            title=title,
            text=text,
            url=f"/doc/{uuid4()}",
            revision=1,
            parentDocumentId=parent,
            publishedAt=now,
            createdAt=now,
            updatedAt=now,
            deletedAt=None,
            archivedAt=None,
        )

    root = page("Projekt Orion", "")
    if mode == "short":
        root.title = "Projekt Orion - Planung & Betrieb"
    network = page("Netzwerk", "Ein lokales Funknetz.", root.id)
    energy = page("Energie", "Solarstrom für Sensoren.", root.id)
    if mode == "overview":
        energy.text = " test" * 5000 + " Solarstrom am Ende."
    detail = page("Details", "Einzelmessung", network.id)
    if mode == "short":
        detail.title = root.title + " - Tools"
    other = page(root.title, "Andere Seite")
    pages = {str(p.id): p for p in (root, network, energy, detail, other)}
    found = [detail, other] if mode == "ambiguous" else [detail]
    store.search.return_value = [Hit(d.id, 1, next(iter(passages(d.title, d.text))), 0.7) for d in found]
    generated = False

    def wiki(request):
        data = json.loads(request.content)
        if request.url.path == "/api/documents.list":
            assert data["parentDocumentId"] == str(root.id)
            children = [network, detail if mode == "wrong_parent" else energy]
            return httpx.Response(
                200,
                json={
                    "data": [p.model_dump(mode="json") for p in children],
                    "pagination": {"offset": 0, "total": 2, "nextPath": None},
                },
            )
        if generated and mode in {"revoked", "free_revoked"} and data["id"] == str(root.id):
            return httpx.Response(403)
        return httpx.Response(200, json={"data": {"document": pages[data["id"]].model_dump(mode="json")}})

    def model(request):
        nonlocal generated
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[1.0] * 768]})
        assert not generated
        generated = True
        prompt = json.loads(request.content)["messages"][1]["content"]
        assert network.text in prompt and energy.text in prompt and detail.text not in prompt
        if mode.startswith("free"):
            return httpx.Response(200, json={"done_reason": "stop", "message": {"content": "Solarstrom [2]"}})
        claims = [] if mode == "empty" else [{"text": "Solarstrom", "quote": "Solarstrom", "source": 2}]
        return httpx.Response(200, json={"message": {"content": json.dumps({"claims": claims})}})

    question = "Worum geht es in Projekt Orion?"
    if mode == "overview":
        question = 'Welche Inhalte habe ich über "Projekt Orion"?'
        assert wants_outline(question)
    if mode == "short":
        question = "Worum geht es in Projekt Orion - Planung Kapitel?"
    async with (
        httpx.AsyncClient(base_url=ORIGIN, transport=httpx.MockTransport(wiki)) as client,
        httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(model)) as ollama,
    ):
        action = Outline(
            store, client, ollama, _make_settings(llm_num_ctx=8192, outline_free_text_answers=mode.startswith("free"))
        )
        results = [r async for r in action.stream_outline(1, question)]
    result = results[-1]
    assert generated == (mode in {"overview", "empty", "revoked", "short", "free", "free_revoked"})
    if mode in {"revoked", "free_revoked", "wrong_parent", "ambiguous"}:
        assert not result.hits and not result.sources and "Solarstrom" not in result.text
    elif mode in {"overview", "short", "free"}:
        assert "Solarstrom [1]" in result.text and result.sources[0]["url"] == ORIGIN + energy.url
        assert "gekürzten Auszügen" not in result.text
    else:
        assert "Netzwerk [2]" in result.text and "Energie [3]" in result.text and "Details" not in result.text
        assert [s["url"] for s in result.sources] == [ORIGIN + p.url for p in (root, network, energy)]


class _Wiki:
    """A small page tree behind the real HTTP boundary."""

    def __init__(self, *tree):
        now = datetime.now(UTC)
        self.pages, self.requests, self.on_answer, self.denied_lists = {}, [], None, False
        for title, parent in tree:
            page = Document(
                id=uuid4(),
                title=title,
                text=f"Inhalt von {title}.",
                url=f"/doc/{uuid4()}",
                revision=1,
                parentDocumentId=self.pages[parent].id if parent else None,
                publishedAt=now,
                createdAt=now,
                updatedAt=now,
                deletedAt=None,
                archivedAt=None,
            )
            self.pages[title if title not in self.pages else f"{title}/{parent}"] = page

    def serve(self, request):
        data = json.loads(request.content)
        if request.url.path == "/api/documents.info":
            page = next((p for p in self.pages.values() if str(p.id) == data["id"]), None)
            return httpx.Response(200, json={"data": {"document": page.model_dump(mode="json")}} if page else {})
        assert request.url.path == "/api/documents.list"
        if self.denied_lists:
            return httpx.Response(403)
        rows = [
            p.model_dump(mode="json")
            for p in self.pages.values()
            if str(p.parentDocumentId) == data["parentDocumentId"]
        ]
        start, end = data["offset"], data["offset"] + data["limit"]
        pagination = {"offset": start, "total": len(rows), "nextPath": "next" if end < len(rows) else None}
        return httpx.Response(200, json={"data": rows[start:end], "pagination": pagination})

    async def ask(self, question, *found, reply="NICHT_BELEGT", **settings):
        """Return the final result and the excerpts the model received."""
        store, evidence = AsyncMock(), []
        store.origin = ORIGIN
        store.get.return_value = Connection(uuid4(), uuid4(), KEY, uuid4(), datetime.now(UTC))
        docs = [self.pages[name] for name in found]
        store.search.return_value = [Hit(d.id, 1, next(iter(passages(d.title, d.text))), 0.7) for d in docs]

        def model(request):
            data = json.loads(request.content)
            if request.url.path == "/api/embed":
                return httpx.Response(200, json={"embeddings": [[1.0] * 768] * len(data["input"])})
            evidence.extend(json.loads(data["messages"][1]["content"].splitlines()[-2]))
            if self.on_answer:
                self.on_answer()
            return httpx.Response(200, json={"done_reason": "stop", "message": {"content": reply}})

        async with (
            httpx.AsyncClient(base_url=ORIGIN, transport=httpx.MockTransport(self.serve)) as client,
            httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(model)) as ollama,
        ):
            action = Outline(store, client, ollama, _make_settings(**settings))
            results = [r async for r in action.stream_outline(1, question)]
        return results[-1], evidence


TREE = (("Projekt Orion", None), ("Netzwerk", "Projekt Orion"), ("Energie", "Projekt Orion"), ("Details", "Netzwerk"))


@pytest.mark.parametrize("found", ["Projekt Orion", "Netzwerk", "Details"])
@pytest.mark.parametrize("question", ["Wie viele Kapitel hat Projekt Orion?", "projekt orion: woraus besteht das?"])
async def test_named_page_comes_with_its_direct_children(found, question):
    reply = "Projekt Orion hat 2 Kapitel [1]\nNetzwerk und Energie [1]"
    result, evidence = await _Wiki(*TREE).ask(question, found, reply=reply)
    assert evidence[0]["title"] == "Projekt Orion"
    assert evidence[0]["text"].endswith("Direkte Unterseiten (Kapitel) dieser Seite: 2, nämlich „Netzwerk“, „Energie“.")
    assert result.text == reply and result.sources[0]["title"].endswith("Projekt Orion")


@pytest.mark.parametrize(
    "question", ["Welche Kapitel hat Details?", "Was ist neu?", "Welche Projekte Orionis gibt es?"]
)
async def test_no_list_without_a_named_page_that_has_children(question):
    _, evidence = await _Wiki(*TREE).ask(question, "Details")
    assert [e["text"] for e in evidence] == ["Inhalt von Details."]


async def test_longer_title_wins_over_a_title_it_contains():
    wiki = _Wiki(("Projekt", None), ("Projekt Orion", "Projekt"), ("Netzwerk", "Projekt Orion"), ("Extra", "Projekt"))
    _, evidence = await wiki.ask("Welche Kapitel hat Projekt Orion?", "Projekt Orion")
    assert len(evidence) == 1 and "„Netzwerk“" in evidence[0]["text"] and "„Extra“" not in evidence[0]["text"]


@pytest.mark.parametrize("count", [50, 51])
async def test_shortened_child_list_is_marked(count):
    wiki = _Wiki(("Projekt Orion", None), *((f"Kapitel {i:02}", "Projekt Orion") for i in range(count)))
    _, evidence = await wiki.ask("Welche Kapitel hat Projekt Orion?", "Projekt Orion")
    text = evidence[0]["text"]
    assert text.count("„Kapitel") == 50 and ("mehr als 50, " in text and "(Liste gekürzt)" in text) == (count > 50)
    assert ("dieser Seite: 50, " in text) == (count == 50)


TWINS = (*TREE, ("Projekt Lyra", None), ("Netzwerk", "Projekt Lyra"), ("Antenne", "Netzwerk/Projekt Lyra"))


async def test_same_title_asks_which_page_is_meant():
    result, evidence = await _Wiki(*TWINS).ask("Welche Kapitel hat Netzwerk?", "Netzwerk", "Netzwerk/Projekt Lyra")
    assert "Mehrere Seiten heißen" in result.text and not evidence and not result.sources
    assert ["Projekt Orion / Netzwerk" in h["title"] for h in result.hits] == [True, False]


async def test_parent_title_selects_one_of_several_pages():
    question = "Welche Kapitel hat Netzwerk in Projekt Lyra?"
    _, evidence = await _Wiki(*TWINS).ask(question, "Netzwerk", "Netzwerk/Projekt Lyra")
    texts = "\n".join(e["text"] for e in evidence)
    assert "„Antenne“" in texts and "„Details“" not in texts


async def test_child_removed_during_the_answer_is_not_shown():
    wiki = _Wiki(*TREE)
    wiki.on_answer = lambda: wiki.pages.pop("Energie")
    result, _ = await wiki.ask("Welche Kapitel hat Projekt Orion?", "Projekt Orion", reply="Netzwerk, Energie [1]")
    assert "geändert" in result.text and "Energie" not in str(result)


async def test_uncited_introduction_does_not_discard_the_cited_chapters():
    lines = "Netzwerk [1]\nEnergie [1]"
    reply = "Die direkten Unterseiten (Kapitel) von Projekt Orion sind:\n" + lines
    result, _ = await _Wiki(*TREE).ask("Welche Kapitel hat Projekt Orion?", "Projekt Orion", reply=reply)
    assert result.text == "Teilantwort: Nicht alle Angaben konnten belegt werden.\n" + lines and result.sources


async def test_overview_with_a_removed_line_is_marked_as_partial():
    reply = "Inhalt von Netzwerk [2]\nEnergie kostet 99 Euro [3]"
    result, _ = await _Wiki(*TREE).ask("Worum geht es in Projekt Orion?", "Projekt Orion", reply=reply)
    assert result.text.startswith("Teilantwort: ") and "Inhalt von Netzwerk [1]" in result.text
    assert "99" not in result.text and len(result.sources) == 1


async def test_denied_child_list_still_answers_from_the_page():
    wiki = _Wiki(*TREE)
    wiki.denied_lists = True
    result, evidence = await wiki.ask("Worum handelt Projekt Orion?", "Projekt Orion", reply="Inhalt [1]")
    assert evidence[0]["text"] == "Inhalt von Projekt Orion." and result.text == "Inhalt [1]"


async def test_quoted_answer_can_cite_the_child_list():
    reply = json.dumps({"claims": [{"text": "2 Kapitel", "quote": "dieser Seite: 2", "source": 1}]})
    wiki = _Wiki(*TREE)
    result, _ = await wiki.ask(
        "Wie viele Kapitel hat Projekt Orion?", "Projekt Orion", reply=reply, outline_free_text_answers=False
    )
    assert "2 Kapitel [1]" in result.text


def test_only_personal_overviews_implicitly_select_outline():
    assert wants_outline("What notes do I have on Orion?")
    assert not wants_outline("Welche Notizen habe ich zu Orion in Notion?")
    assert not wants_outline("Worum geht es in Orion?")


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
        if request.url.path == "/api/documents.list":
            return httpx.Response(200, json={"data": [], "pagination": {"offset": 0, "total": 0, "nextPath": None}})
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
        assert not payload.get("tools") and payload["model"] == "gemma4:12b-it-qat"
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
        stream = Outline(store, client, ollama, _make_settings(outline_free_text_answers=False)).stream_outline(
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
            assert result.hits and "gemma4:12b-it-qat" in text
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
