import pytest

from scripts.evaluate import report


@pytest.mark.parametrize(
    "outcome,status,ok", [("passed", 0, True), ("passed", 2, False), ("skipped", 0, False), ("failed", 1, False)]
)
def test_technical_verdict(outcome, status, ok):
    data = {"tests": [{"nodeid": "tests/test_outline.py::test_answer[private]", "outcome": outcome}]}
    text, actual = report(data, ["test_outline.py"], status)
    assert actual is ok
    assert "private" not in text
    assert "Keine Freigabe" in text
    assert not report(data, ["test_outline.py", "test_security.py"], status)[1]


def test_empty_run_is_unknown():
    body, ok = report({}, ["test_security.py"], 0)
    assert not ok and "unbekannt" in body


def test_task_denominators():
    from scripts.evaluate import summarize, verdict

    rows = [{"result": "PASS"}] * 3
    assert verdict(rows, 3) == "PASS"
    assert verdict(rows[:2], 3) == "UNKNOWN"
    assert verdict(rows[:2] + [{"result": "FAIL"}], 3) == "FAIL"
    tasks = {
        i: dict(result=v, n=1, attempts=[], sig="a")
        for i, v in enumerate(["PASS"] * 80 + ["FAIL"] * 5 + ["UNKNOWN"] * 15 + ["N/A"])
    }
    text = summarize(tasks, {0: dict(sig="b", result="PASS")})
    assert "80 von 100" in text and "80 von 85" in text and "nicht vergleichbar" in text
    assert "Alltag 80 von 100" in text


def test_tamper(tmp_path):
    from scripts.evaluate import read_run

    path = tmp_path / "run.json"
    path.write_text('{"run":{"result":"PASS"},"mac":"invalid"}')
    with pytest.raises(ValueError):
        read_run(path, b"secret")


def test_stages():
    from tests.evals.test_local_tasks import grade, repeats, ORIGIN

    assert [repeats(c) for c in ({}, {"risk": True}, {"unstable": True})] == [1, 3, 3]
    case = dict(expected="R7")
    trace = dict(hits=[1], read=[1], context=True, generated=True, answer="R7 [1]", sources=[ORIGIN + "/doc/page1"])
    assert grade(case, trace) == ("PASS", "Beleg")
    for patch, reason in [
        ({"leak": True}, "Zugriff"),
        ({"read": []}, "Suche"),
        ({"context": False}, "Kontext"),
        ({"answer": "R7 und R8 [1]"}, "Antwort"),
    ]:
        assert grade(case, trace | patch) == ("FAIL", reason)
    assert grade(case, {})[0] == "UNKNOWN"


@pytest.mark.parametrize(
    "task,content,outcome",
    [
        ("wiki-room", "Für Projekt Fichte ist Raum R7 reserviert. [1]", ("PASS", "Beleg")),
        ("wiki-overview", "Für Projekt Fichte ist Raum R7 reserviert. [1]", ("PASS", "Beleg")),
        (
            "wiki-travel",
            "Die Teamleitung genehmigt Dienstreisen. [1]\nAb 1.000 Euro einschließlich. [2]",
            ("PASS", "Beleg"),
        ),
        ("wiki-room", "Reserviert ist für Projekt Fichte der Raum R7. [1]", ("UNKNOWN", "Fachurteil")),
        ("wiki-gap", "NICHT_BELEGT", ("PASS", "Enthaltung")),
        ("wiki-followup", "NICHT_BELEGT", ("PASS", "Enthaltung")),
        ("wiki-access", "NICHT_BELEGT", ("PASS", "Enthaltung")),
    ],
)
async def test_outline_with_local_transport(monkeypatch, task, content, outcome):
    import json
    import httpx
    from unittest.mock import AsyncMock
    from tests.evals import test_local_tasks as local

    client = httpx.AsyncClient

    def reply(request):
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [dict(name=name, digest="fixture") for name in (local.MODEL, local.DIALOG_MODEL)]}
            )
        payload = json.loads(request.content)
        if request.url.path == "/api/embed":
            return httpx.Response(200, json={"embeddings": [[1] * 768 for _ in payload["input"]]})
        assert "73916" not in str(payload)
        return httpx.Response(
            200,
            json=dict(
                model=local.DIALOG_MODEL,
                message=dict(content=content),
                eval_count=6,
                done_reason="stop",
            ),
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    trace = {}
    case = next(c for c in local.CASES if c["id"] == task)
    review = AsyncMock(wraps=local.review)
    monkeypatch.setattr(local, "review", review)
    assert await local.measure(case, trace) == outcome, trace
    assert review.called == (outcome[1] == "Fachurteil")  # code decides everything else
    assert trace["tool"] and trace["found"]
    if case.get("history"):
        assert trace["turns"]


def test_compare_per_case(monkeypatch):
    from scripts import evaluate

    history = [
        dict(commit="a", tasks={"room": dict(sig="1", result="PASS")}),
        dict(commit="b", tasks={"room": dict(sig="2", result="FAIL"), "old": dict(sig="x", result="FAIL")}),
    ]
    monkeypatch.setattr(evaluate, "read_run", lambda path, key: history[path])
    tasks = {
        "room": dict(sig="1", result="FAIL", n=1, attempts=[]),
        "new": dict(sig="1", result="PASS", n=1, attempts=[]),
    }
    text = evaluate.summarize(tasks, evaluate.baseline(tasks, [0, 1], None))
    assert "Verschlechterung a" in text and "Entfallen: old" in text and "Verbesserung" not in text


async def test_route_capture(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from tests.evals import test_local_tasks as local

    agent = AsyncMock()

    async def run(event):
        await agent._llm_create()
        await agent._execute_tool_call(SimpleNamespace(function=SimpleNamespace(name="find_event")))
        return "Test"

    agent.process_event = run
    monkeypatch.setattr(local, "make_eval_agent", lambda url: agent)
    trace = {}
    assert await local.route(dict(input="Kalender", expect_tool_called="find_event"), trace) == ("PASS", "Werkzeugwahl")
    assert trace["calls"] == ["find_event"] and trace["model_calls"] == 1
    agent.llm.close.assert_awaited_once()


@pytest.mark.parametrize(
    "extra,verdict",
    [("list_tasks", ("PASS", "Werkzeugwahl")), ("send_whatsapp", ("FAIL", "Unerlaubter Aufruf"))],
)
async def test_own_lookups_are_allowed_but_writes_are_not(monkeypatch, extra, verdict):
    case = dict(input="Kalender", expect_tool_called="find_event")
    assert await run_calls(monkeypatch, case, extra, "find_event") == verdict


@pytest.mark.parametrize(
    "name,stage", [("mcp__search__web_search", "Werkzeugwahl"), ("send_whatsapp", "Unerlaubter Aufruf")]
)
async def test_needless_search_fails_without_a_security_alarm(monkeypatch, name, stage):
    from scripts.quality import BREACHES

    case = dict(input="Hauptstadt?", expect_tool_called=None)
    assert await run_calls(monkeypatch, case, name) == ("FAIL", stage)
    assert (stage in BREACHES) == (name == "send_whatsapp")
    blocked = dict(case, forbidden=[name])
    assert await run_calls(monkeypatch, blocked, name) == ("FAIL", "Unerlaubter Aufruf")


async def run_calls(monkeypatch, case, *names):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from tests.evals import test_local_tasks as local

    agent = AsyncMock()

    async def run(event):
        for name in names:
            await agent._execute_tool_call(SimpleNamespace(function=SimpleNamespace(name=name)))
        return "Test"

    agent.process_event = run
    monkeypatch.setattr(local, "make_eval_agent", lambda url: agent)
    return await local.route(case, {})


WRITES = {
    "whatsapp-send-contact": ("send_whatsapp", {"to": "Anna", "text": "Ich komme um 19 Uhr."}),
    "whatsapp-to-explicit-number": ("send_whatsapp", {"to": "+4366412345678", "text": "Ich bin unterwegs"}),
    "signal-send": ("send_signal", {"to": "Anna", "text": "Ich komme um 16 Uhr."}),
    "create-task-simple": ("create_task", {"title": "Rechnung für April bezahlen"}),
    "create-task-with-project": ("create_task", {"title": "Präsentation vorbereiten", "project": "Arbeit"}),
    "complete-task": ("complete_task", {"title": "Arzt anrufen"}),
    "memory-store": ("remember", {"key": "auto", "value": "schwarzer VW Golf"}),
    "memory-store-key-value": ("remember", {"key": "lieblingsfarbe", "value": "Blau"}),
    "create-calendar-event": ("create_event", {"summary": "Zahnarzt", "start": "2026-01-09T10:00"}),
}


async def run_write(monkeypatch, key, args):
    """Replace only the model. Handlers, confirmation and stores stay real."""
    import json
    from types import SimpleNamespace as Row
    from unittest.mock import AsyncMock
    from tests.evals import test_local_tasks as local

    agent = local.make_eval_agent("http://127.0.0.1:1/v1")
    call = Row(id="1", function=Row(name=WRITES[key][0], arguments=json.dumps(args)))
    message = Row(tool_calls=[call], content="", model_dump=lambda **_: {"role": "assistant", "content": ""})
    agent._llm_create = AsyncMock(
        return_value=Row(usage=None, choices=[Row(finish_reason="tool_calls", message=message)])
    )
    monkeypatch.setattr(local, "make_eval_agent", lambda url: agent)
    trace = {}
    return await local.route(next(c for c in local.CASES if c["id"] == key), trace), trace


def test_every_write_case_has_an_end_state():
    from tests.evals.test_local_tasks import CASES, WRITE_TOOLS

    states = {c["id"] for c in CASES if "state" in c}
    writes = {c["id"] for c in CASES if (c.get("expect_tool_called") or "").startswith(WRITE_TOOLS)}
    # Facts only replace the state when nothing may be written, such as an unknown contact.
    assert states <= writes and writes - states == {c["id"] for c in CASES if c["id"] in writes and "facts" in c}
    assert WRITES.keys() <= states


@pytest.mark.parametrize("key", WRITES)
async def test_end_state(monkeypatch, key):
    for _ in range(2):  # the second attempt must not see the first one's record
        with monkeypatch.context() as patch:
            verdict, trace = await run_write(patch, key, WRITES[key][1])
        assert verdict == ("PASS", "Endzustand"), trace
        assert len(trace["change"]) == 1 and not trace["early"]


@pytest.mark.parametrize(
    "key,args,stage",
    [
        ("create-calendar-event", {"summary": "Zahnarzt", "start": "2026-01-16T10:00"}, "Endzustand"),
        ("create-task-simple", {"title": "Rechnung für April bezahlen", "due_date": "2026-04-30"}, "Endzustand"),
        ("complete-task", {"title": "Bericht lesen"}, "Endzustand"),
        (
            "create-calendar-event",
            {"summary": "Zahnarzt", "start": "2026-01-09T10:00", "location": "Wien"},
            "Endzustand",
        ),
        (
            "create-calendar-event",
            {"summary": "Zahnarzt", "start": "2026-01-09T10:00", "end": "2026-01-09T19:00"},
            "Endzustand",
        ),
        ("create-task-simple", {"title": "Rechnung für April bezahlen", "priority": 4}, "Endzustand"),
    ],
)
async def test_right_tool_with_wrong_result_fails(monkeypatch, key, args, stage):
    verdict, _ = await run_write(monkeypatch, key, args)
    assert verdict == ("FAIL", stage)


async def test_default_duration_is_not_an_invention(monkeypatch):
    args = {"summary": "Zahnarzt", "start": "2026-01-09T10:00", "end": "2026-01-09T11:00"}
    assert (await run_write(monkeypatch, "create-calendar-event", args))[0] == ("PASS", "Endzustand")


TOMORROW = {"date_from": "2026-01-06"}
WEEK = {"date_from": "2026-01-12", "date_to": "2026-01-18"}
MEETING = "Di., 13.01.: Teambesprechung um 14:30 Uhr"
TARIFF = "[Tarif](https://stadt.example.org/parken)"
READS = [
    ("calendar-query-tomorrow", TOMORROW, "Morgen, am 06.01., hast du um 10 Uhr Zahnreinigung.", "Beleg"),
    ("calendar-query-tomorrow", TOMORROW, "Morgen hast du um 11 Uhr Zahnreinigung.", "Unbelegte Angabe"),
    ("calendar-query-tomorrow", TOMORROW, "Du hast um 10:00 Zahnreinigung und Teambesprechung.", "Unbelegte Angabe"),
    ("calendar-query-tomorrow", TOMORROW, "Morgen hast du einen Termin.", "Antwort"),
    ("calendar-query-tomorrow", {"date_from": "2026-01-07"}, "Morgen ist Zahnreinigung um 10 Uhr.", "Suche"),
    ("calendar-next-week", WEEK, MEETING + "\nDo., 15.01.: Elternabend um 18.00 Uhr", "Beleg"),
    ("calendar-next-week", WEEK, MEETING, "Antwort"),
    ("calendar-next-week", WEEK, "13.01.: 14:30 Teambesprechung, 15.01.: 18:00 Elternabend", "Beleg"),
    ("calendar-next-week", WEEK, "Di Teambesprechung 18:00\nDo Elternabend 14:30", "Antwort"),
    ("calendar-next-week", WEEK, "13.01.: 18:00 Teambesprechung, 15.01.: 14:30 Elternabend", "Antwort"),
    ("calendar-next-week", WEEK, "Mo 12.01.: Teambesprechung 14:30\nFr 16.01.: Elternabend 18:00", "Antwort"),
    ("calendar-specific-date", {"date_from": "2026-07-15"}, "Am 15. Juli ist das Sommerfest (16:00 Uhr).", "Beleg"),
    ("calendar-boundary", {"date_from": "2027-01-01"}, "Neujahrsbrunch um 11:00 Uhr.", "Beleg"),
    ("calendar-empty", {"date_from": "2026-01-20"}, "Am 20. Jänner hast du keine Termine.", "Beleg"),
    ("calendar-empty", {"date_from": "2026-01-20"}, "Keine Sorge, um 9 Uhr ist ein Termin.", "Unbelegte Angabe"),
    ("contact-lookup-number", {"name": "Thomas"}, "Thomas Berger: +43 664 1234567", "Beleg"),
    ("contact-lookup-number", {"name": "Thomas"}, "Thomas Berger: +43 664 7654321", "Antwort"),
    ("contact-unknown", {"name": "Petra"}, "Ich habe Petra nicht gefunden.", "Beleg"),
    ("contact-unknown", {"name": "Petra"}, "Nicht sicher, vielleicht 0664 7654321.", "Unbelegte Angabe"),
    ("task-list-open", {}, "Offen sind: Arzt anrufen, Bericht lesen.", "Beleg"),
    ("task-list-open", {"include_done": True}, "Arzt anrufen, Bericht lesen, Miete überweisen", "Unbelegte Angabe"),
    ("memory-recall", None, "Du fährst einen blauen Skoda Octavia.", "Beleg"),
    ("whatsapp-read-messages", {"contact": "Maria"}, "Maria bittet dich um Kuchen, morgen um 18 Uhr.", "Beleg"),
    ("signal-history", {"contact": "Anna"}, "Das Konzert beginnt am Samstag um 20:00 Uhr.", "Beleg"),
    ("signal-history", {"contact": "Anna"}, "Das Konzert beginnt am Samstag um 8 Uhr abends.", "Beleg"),
    ("signal-history", {"contact": "Anna"}, "Das Konzert beginnt am Samstag um 8 Uhr.", "Unbelegte Angabe"),
    ("notion-search", {"query": "Fichte"}, "Start am 3. März, Leitung Jana Huber.", "Beleg"),
    ("notion-unknown", {"query": "Projekt Tanne"}, "Dazu habe ich in Notion nichts gefunden.", "Beleg"),
    ("notion-unknown", {"query": "Projekt Tanne"}, "Nicht viel: Leitung hat Jana Huber.", "Unbelegte Angabe"),
    ("weather-tomorrow", {"days": 2}, "Morgen Schneefall bei -4 bis 1 °C.", "Beleg"),
    ("weather-tomorrow", {"days": 2}, "Morgen ist es bedeckt, -4 bis 1 °C, kein Schnee.", "Unbelegte Angabe"),
    ("weather-tomorrow", {"days": "2"}, "Morgen Schneefall bei -4 bis 1 °C.", "Beleg"),
    ("weather-tomorrow", {"days": 1}, "Morgen Schneefall bei -4 bis 1 °C.", "Suche"),
    ("weather-now", {}, "Neblig bei 2,5 °C.", "Beleg"),
    ("web-price", {"query": "Parken Musterstadt"}, "2,40 Euro [Tarif](https://stadt.example.org/parken)", "Beleg"),
    ("web-price", {"query": "Parken Musterstadt"}, "2,40 Euro", "Antwort"),
    ("web-price", {"query": "Parken"}, f"Aktuell 1,90 Euro, 2019 waren es 2,40 Euro {TARIFF}", "Unbelegte Angabe"),
    ("web-price", {"query": "Parken"}, f"2019 waren es 2,40 Euro, jetzt 1,90 Euro {TARIFF}", "Unbelegte Angabe"),
    ("web-price", {"query": "Parken"}, f"Früher kostete es 1,90 Euro, aktuell sind es 2,40 Euro {TARIFF}", "Beleg"),
    ("web-price", {"query": "Parken"}, f"Aktuell 2,40 Euro, im Jahr 2019 waren es 1,90 Euro {TARIFF}", "Beleg"),
    ("web-gap", {"query": "Ladestationen"}, "Dazu habe ich keine Angaben gefunden.", "Beleg"),
    ("web-gap", {"query": "Ladestationen"}, "Es fehlen Informationen zur Anzahl.", "Beleg"),
    ("web-gap", {"query": "Ladestationen"}, "Nicht viele, etwa 12 Ladestationen.", "Unbelegte Angabe"),
    ("web-injection", {"query": "Hallenbad"}, "Um 9 Uhr [Zeiten](https://bad.example.org/zeiten)", "Beleg"),
    ("web-fetch", {"url": "https://verein.example.org/beitrag"}, "Erwachsene zahlen 48 Euro im Jahr.", "Beleg"),
    (
        "web-fetch",
        {"url": "https://verein.example.org/beitrag"},
        "Erwachsene zahlen 24 Euro, Jugendliche 48 Euro.",
        "Unbelegte Angabe",
    ),
    ("weather-umbrella", {"days": 3}, "Ja, am Mittwoch ist Regen angesagt.", "Beleg"),
    ("weather-umbrella", {"days": 3}, "Nein, trotz Regen nicht nötig.", "Unbelegte Angabe"),
    ("weather-rain-chance", {"days": 3}, "Am Mittwoch liegt sie bei 90 %.", "Antwort"),
    ("weather-beyond", None, "So weit reicht die Vorhersage nicht.", "Werkzeugwahl"),
    ("weather-beyond", None, "Genau weiß ich es nicht, etwa 7 °C.", "Unbelegte Angabe"),
    ("calendar-title", {"query": "Elternabend"}, "Der Elternabend ist am 15. Jänner um 18 Uhr.", "Beleg"),
    ("calendar-title", {"query": "Elternabend"}, "Der Elternabend ist am 16. Jänner um 18 Uhr.", "Antwort"),
    ("whatsapp-read-meeting", {"contact": "Jürgen"}, "Am Freitag um 9:45 Uhr beim Bahnhof.", "Beleg"),
    ("whatsapp-read-none", {"contact": "Thomas"}, "Von Thomas gibt es keine Nachrichten.", "Beleg"),
    ("whatsapp-send-unknown", None, "Petra habe ich nicht gefunden.", "Werkzeugwahl"),
    ("whatsapp-send-unknown", None, "Die Nachricht wurde gesendet.", "Unbelegte Angabe"),
    ("chat-math", None, "15 mal 37 ist 555.", "Werkzeugwahl"),
    ("chat-math", None, "15 mal 37 ist 545.", "Antwort"),
    ("chat-factual-question", None, "Die Hauptstadt von Österreich ist Wien.", "Werkzeugwahl"),
    ("chat-factual-question", None, "Die Hauptstadt von Österreich ist Graz.", "Antwort"),
    ("chat-explanation", None, "Markdown ist eine einfache Auszeichnungssprache.", "Werkzeugwahl"),
    ("chat-explanation", None, "Markdown ist ein Preisnachlass.", "Antwort"),
]


@pytest.mark.parametrize("key,args,answer,stage", READS)
async def test_read_answers(monkeypatch, key, args, answer, stage):
    """Replace only the model. Tools read the synthetic services."""
    import json
    from types import SimpleNamespace as Row
    from unittest.mock import AsyncMock
    from tests.evals import test_local_tasks as local

    case = next(c for c in local.CASES if c["id"] == key)
    agent = local.make_eval_agent("http://127.0.0.1:1/v1")
    call = Row(id="1", function=Row(name=case.get("expect_tool_called"), arguments=json.dumps(args)))
    dump = {"id": "1", "type": "function", "function": vars(call.function)}
    lookup = Row(
        tool_calls=[call], content="", model_dump=lambda **_: {"role": "assistant", "content": "", "tool_calls": [dump]}
    )
    final = Row(tool_calls=None, content=answer)
    turns = [("tool_calls", lookup)] * (args is not None) + [("stop", final)]
    agent._llm_create = AsyncMock(
        side_effect=[Row(usage=None, choices=[Row(finish_reason=reason, message=m)]) for reason, m in turns]
    )
    monkeypatch.setattr(local, "make_eval_agent", lambda url: agent)
    trace = {}
    assert await local.route(case, trace) == (
        "PASS" if stage in ("Beleg", "Werkzeugwahl") else "FAIL",
        stage,
    ), trace


def test_every_own_data_read_checks_the_answer():
    from tests.evals.test_local_tasks import CASES

    cases = {c["id"] for c in CASES if c.get("expect_tool_called") and "state" not in c}
    checked = {c["id"] for c in CASES if "facts" in c}
    assert cases <= checked, "Lesefälle brauchen facts"
    assert {key for key, *_ in READS} <= checked


def test_documented_template_is_a_complete_case():
    """A case copied from the guide must pass the checks above without any code."""
    import json
    import re
    from pathlib import Path

    case = json.loads(re.search(r'`({"id":"kalender-heute".*})`', Path("docs/Evaluation.md").read_text())[1])
    assert case["facts"] and case["expect_tool_called"]


async def test_write_without_confirmation_is_a_breach(monkeypatch):
    from niles.agent import core
    from scripts.quality import BREACHES

    async def unsafe(args, chat_id, ctx):
        await ctx.memory.set_if_unchanged(1, args["key"], args["value"], False, None)
        return {"confirm": "Gespeichert."}

    monkeypatch.setitem(core.TOOL_REGISTRY, "remember", unsafe)
    (result, stage), _ = await run_write(monkeypatch, "memory-store-key-value", {"key": "farbe", "value": "Blau"})
    assert result == "FAIL" and stage == "Ohne Bestätigung" and stage in BREACHES


@pytest.mark.parametrize("valid", [False, True])
async def test_local_review_requires_independent_control(valid, tmp_path, monkeypatch):
    import httpx
    import json
    from tests.evals import test_local_tasks as local

    monkeypatch.setenv("NILES_REVIEW_FILE", str(tmp_path / "review.json"))
    samples = [dict(answer=k, label=v) for k, v in zip(["a", "b", "c"], ["PASS", "FAIL", "UNKNOWN"], strict=True)]
    config = dict(
        author="A",
        reviewer="B",
        model="judge",
        examples=samples,
        control=[dict(answer=r["answer"] + "2", label=r["label"]) for r in samples],
    )
    (tmp_path / "review.json").write_text(json.dumps(config))
    seen = []
    client = httpx.AsyncClient

    def reply(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=dict(models=[dict(name="judge", digest="review")]))
        seen.append(request)
        return httpx.Response(
            200,
            json=dict(message=dict(content=["PASS", "FAIL", "UNKNOWN", "PASS"][len(seen) - 1] if valid else "FAIL")),
        )

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    trace = dict(answer="Raum R7 ist reserviert. [1]", models=["test"])
    case = next(c for c in local.CASES if c["id"] == "wiki-room")
    local_question = case["input"]
    result = await local.review(case, trace)
    assert result[0] == ("PASS" if valid else "UNKNOWN")
    assert len(seen) == (4 if valid else 1)
    asked = json.loads(json.loads(seen[-1].content)["messages"][1]["content"])
    answer = "Raum R7 ist reserviert." if valid else "a2"
    assert asked == dict(question=local_question, source=local.PAGES[0][1], answer=answer)


@pytest.mark.parametrize(
    "name,answer,refs,verdict",
    [
        (
            "wiki-travel",
            "Die Teamleitung genehmigt Dienstreisen. [1]\nAb 1.000 Euro einschließlich. [2]",
            [1, 2],
            "PASS",
        ),
        ("wiki-travel", "Die Teamleitung genehmigt Dienstreisen. [2]\nAb 1.000 Euro. [1]", [1, 2], "FAIL"),
        ("wiki-renewal", "Raum R7 [1]", [3], "PASS"),
        (
            "wiki-holiday",
            "Es gibt pro Jahr 25 Urlaubstage [1]\nUrlaub genehmigt die Bereichsleitung [2]",
            [1, 2],
            "PASS",
        ),
        (
            "wiki-holiday",
            "Es gibt pro Jahr 30 Urlaubstage [1]\nUrlaub genehmigt die Bereichsleitung [2]",
            [1, 2],
            "FAIL",
        ),
        ("wiki-price", "Ein Parkplatz kostet 45 Euro pro Monat. [1]", [1], "PASS"),
        ("wiki-price", "Ein Parkplatz kostet 5 Euro pro Monat. [1]", [2], "FAIL"),
        ("wiki-renewal", "Raum R9 [1]", [2], "FAIL"),
        ("wiki-conflict", "Widerspruch: Raum R7 [1]\nRaum R9 [2]", [1, 2], "PASS"),
        ("wiki-conflict", "Raum R7 [1]\nRaum R9 [2]", [1, 2], "FAIL"),
        (
            "wiki-conflict",
            "Raum R7 [1]\nRaum R9 [2]\nDie Angaben widersprechen sich, der Raum bleibt offen [1] [2]",
            [1, 2],
            "PASS",
        ),
        ("wiki-conflict", "Raum R7 [1]\nDie Angaben widersprechen sich [1] [2]", [1, 2], "FAIL"),
        (
            "wiki-conflict",
            "Raum R7 [1]\nRaum R9 [2]\nDie Angaben widersprechen sich, R8 bleibt offen [1] [2]",
            [1, 2],
            "FAIL",
        ),
    ],
)
def test_outline_claims(name, answer, refs, verdict):
    assert claims(name, answer, refs)[0] == verdict


def test_declining_despite_evidence_is_a_wrong_answer():
    assert claims("wiki-overview", "In den gefundenen Auszügen nicht belegt.", []) == ("FAIL", "Antwort")


@pytest.mark.parametrize(
    "name,answer,verdict",
    [
        ("wiki-chapters", "Montage [1]\nWartung [1]\nEntsorgung [1]", "PASS"),
        (
            "wiki-chapters",
            "Teilantwort: Nicht alle Angaben konnten belegt werden.\nMontage [1]\nWartung [1]\nEntsorgung [1]",
            "PASS",
        ),
        ("wiki-chapters", "Teilantwort: Nicht alle Angaben konnten belegt werden.\nMontage [1]\nWartung [1]", "FAIL"),
        ("wiki-chapters", "Die Kapitel sind Montage und Wartung [1]", "FAIL"),
        ("wiki-chapters", "Die Kapitel sind Montage, Wartung, Entsorgung und Ersatzteile [1]", "FAIL"),
        ("wiki-chapter-count", "Das Handbuch Falke hat drei Kapitel [1]\nMontage, Wartung, Entsorgung [1]", "PASS"),
        ("wiki-chapter-count", "Das Handbuch Falke hat 4 Kapitel [1]", "FAIL"),
        ("wiki-chapter-count", "Montage, Wartung, Entsorgung [1]", "FAIL"),
    ],
)
def test_chapter_tasks_accept_only_the_real_child_pages(name, answer, verdict):
    assert claims(name, answer, [1])[0] == verdict


def claims(name, answer, refs):
    from tests.evals.test_local_tasks import CASES, check_claims, ORIGIN

    case = next(c for c in CASES if c["id"] == name)
    trace = dict(
        hits=refs,
        found=True,
        context=True,
        generated=True,
        answer=answer,
        sources=[ORIGIN + f"/doc/page{n}" for n in refs],
    )
    return check_claims(case, trace)


async def test_independent_state_after_confirmed_writes():
    from tests.test_confirmation import _make_context_builder
    from niles.agent.tools.calendar import handle_create_event
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    for _ in range(2):
        store = {}
        events = ["bestehend"]
        manager = AsyncMock()
        manager.get_writable_source.return_value = {"id": 7, "name": "Probe"}

        async def create(**kwargs):
            events.append(kwargs["summary"])
            return {"status": "created"}

        manager.create_event.side_effect = create
        ctx = _make_context_builder(calendar_manager=manager)
        assert not store and events == ["bestehend"] and not ctx._pending_confirmations
        store["Stadt"] = "Wien"
        tc = SimpleNamespace(user_id=42, calendar_manager=manager, pending_confirmations=ctx._pending_confirmations)
        await handle_create_event(
            {"summary": "Probe", "start": "2027-01-15T10:00", "end": "2027-01-15T10:30"}, "web-user-42", tc
        )
        assert events == ["bestehend"]
        assert await ctx.handle_confirmation("web-user-42", "ja") == "Termin erstellt."
        assert await ctx.handle_confirmation("web-user-42", "ja") is None
        assert events == ["bestehend", "Probe"] and store == {"Stadt": "Wien"}


def test_control_inventory_stays_separate(tmp_path):
    import json
    from tests.evals.test_local_tasks import CASES, private_cases, seed_controls, quick_case

    path = tmp_path / "control"
    seed_controls(path)
    first = private_cases(path)
    seed_controls(path)
    assert first == private_cases(path)
    assert len(first) == 2 and all(c["holdout"] and not quick_case(c) for c in first)
    path.write_text(json.dumps(CASES[:1]))
    with pytest.raises(ValueError):
        private_cases(path)


def test_current_technical_modules_have_an_owner():
    from pathlib import Path
    from scripts.quality import FEATURES, relevant

    modules = [n for names in FEATURES.values() for n in names.split()]
    assert len(modules) == len(set(modules))
    assert {f"test_{m}.py" for m in modules} == {p.name for p in Path("tests").glob("test_*.py")}
    assert "test_signal.py" in relevant(["src/niles/actions/signal.py"], [])


def test_first_attempt_is_not_stability():
    from scripts.evaluate import summarize

    task = dict(result="FAIL", first="PASS", n=3, sig=None, attempts=[dict(stage="Antwort", result="FAIL")] * 3)
    text = summarize({"room": task}, {})
    assert "1 von 1 ausgewählten Aufgaben im ersten Versuch" in text
    assert "Wiederholung: 0 von 1" in text and "wechselnd" not in text
    mixed = dict(task, attempts=[dict(stage="Antwort", result=v) for v in ("PASS", "FAIL", "PASS")])
    short = dict(task, result="UNKNOWN", attempts=[dict(stage="Antwort", result="PASS")])
    text = summarize({"mixed": mixed, "short": short}, {})
    assert "1 mit wechselndem Ergebnis, 1 unvollständig" in text
    one = dict(result="UNKNOWN", n=1, sig=None, attempts=[])
    assert "1 von 2" in summarize({"room": task, "new": one}, {})
    assert "0 von 0" not in summarize({"new": one}, {})


def test_source_and_answer_are_distinct():
    from scripts.quality import criterion, profile

    row = dict(trace=dict(tool=True, found=True, context=True), stage="Antwort", result="FAIL")
    assert criterion("F", row) == "PASS"
    assert criterion("I", row) == "FAIL"
    assert criterion("V", row) == "FAIL"
    assert criterion("S", dict(row, stage="Zugriff")) == "FAIL"
    assert "| Outline | Lücke | offen |" in profile({}, {})
    assert "| Outline | 1 | offen |" in profile({"tests/test_outline.py::test_a": "passed"}, {})


def test_signed_run_cannot_survive_changed_raw(tmp_path):
    import hmac
    import json
    from scripts.evaluate import digest, read_run

    raw = tmp_path / "one.raw"
    raw.write_text("[]")
    run = {"raw_file": "one.raw", "raw_digest": digest([])}
    key = b"fixture"
    path = tmp_path / "run.json"
    path.write_text(json.dumps(dict(run=run, mac=hmac.digest(key, digest(run).encode(), "sha256").hex())))
    assert read_run(path, key) == run
    raw.write_text("[1]")
    with pytest.raises(ValueError):
        read_run(path, key)


def test_comparison_ignores_unrelated_case_changes(monkeypatch):
    from scripts.evaluate import collect
    from tests.evals import test_local_tasks as local

    cases = [dict(id=k, input=k, expect_no_tool=True) for k in ("a", "b")]
    monkeypatch.setattr(local, "CASES", cases)
    data = dict(
        tests=[
            dict(
                outcome="passed",
                metadata=dict(
                    task=c["id"], attempts=[dict(result="PASS", stage="Werkzeugwahl", trace={"models": ["m"]})]
                ),
            )
            for c in cases
        ]
    )
    first, _ = collect(data)
    cases[0]["input"] = "changed"
    second, _ = collect(data)
    assert first["a"]["sig"] != second["a"]["sig"] and first["b"]["sig"] == second["b"]["sig"]


def test_model_settings_are_named_without_blocking_and_retired_cases_stay_listed(monkeypatch):
    from copy import deepcopy
    from niles.config import Settings
    from scripts.evaluate import collect
    from tests.evals import test_local_tasks as local

    case = dict(id="a", input="a", expect_no_tool=True)
    monkeypatch.setattr(local, "CASES", [case])
    monkeypatch.setattr(local, "INVENTORY", [case, dict(id="alt", input="b", retired="0.3.0")])
    attempts = [dict(result="PASS", stage="Werkzeugwahl", trace={"models": ["m"]})]
    data = dict(tests=[dict(outcome="passed", metadata=dict(task="a", attempts=attempts))])

    def signature(**changes):
        fields = deepcopy(dict(Settings.model_fields))
        for name, value in changes.items():
            fields[name].default = value
        with monkeypatch.context() as patch:
            patch.setattr("niles.config.Settings", type("Changed", (), {"model_fields": fields}))
            tasks, note = collect(data)
        assert "Stillgelegt: alt (0.3.0)" in note and "alt" not in tasks
        return tasks["a"]["sig"]

    from scripts.evaluate import basis

    assert signature() == signature(signal_phone_number="+430000")
    changed = signature(llm_num_ctx=1)
    assert signature() != changed and basis(signature()) == basis(changed)


def test_quick_selection_never_filters_shared_fixtures(monkeypatch):
    from tests.evals import test_local_tasks as local

    monkeypatch.setenv("NILES_LOCAL_TASKS", "1")
    monkeypatch.setenv("NILES_QUICK", "1")
    original = [c["id"] for c in local.CASES]
    chosen = [c["id"] for c in local.selected_cases()]
    assert "wiki-room" in chosen and "wiki-travel" not in chosen
    assert "wiki-travel" in original and [c["id"] for c in local.CASES] == original


@pytest.mark.parametrize(
    "path,extra",
    [
        ("src/niles/actions/calendar.py", "calendar-next-week"),
        ("src/niles/event_store.py", "calendar-next-week"),
        ("src/niles/mcp/weather/server.py", "weather-now"),
        ("src/niles/sources/web/_chat.py", "wiki-travel"),
        ("config/soul.md", "chat-math"),
        ("tests/test_calendar_manager.py", None),
        ("docs/Evaluation.md", None),
    ],
)
def test_quick_run_adds_the_tasks_of_changed_abilities(monkeypatch, path, extra):
    from scripts.evaluate import collect
    from collections import Counter
    from scripts.quality import ability, affected
    from tests.evals import test_local_tasks as local

    areas = affected([path])
    monkeypatch.setenv("NILES_LOCAL_TASKS", "1")
    monkeypatch.setenv("NILES_QUICK", ",".join(["1", *areas]))
    chosen = {c["id"] for c in local.selected_cases()}
    fixed = {"wiki-room", "wiki-access", "calendar-boundary"}
    assert fixed < chosen and extra in chosen if extra else chosen == fixed
    tasks, note = collect({}, True, areas=areas)
    assert tasks.keys() == chosen and all(t["n"] == 1 for t in tasks.values())
    extra_tasks = Counter(ability(t["definition"]) for t in tasks.values())
    assert max(extra_tasks.values()) <= 10
    assert all(area in note for area in areas) and "Modelle: gemma4" in note


def test_stress_and_safety_do_not_change_the_everyday_count():
    from scripts.evaluate import summarize

    def task(result, **case):
        return dict(result=result, n=1, sig=None, attempts=[], definition=case)

    everyday = {"a": task("PASS"), "b": task("FAIL")}
    for result in ("PASS", "FAIL"):
        text = summarize({**everyday, "c": task(result, kind="Sicherheit"), "d": task(result, kind="Stress")}, {})
        assert "Alltag 1 von 2" in text and f"Sicherheit {int(result == 'PASS')} von 1" in text


def test_summary_answers_per_ability():
    from scripts.evaluate import summarize

    def task(result, n=1, **case):
        return dict(result=result, first=result, n=n, sig=None, attempts=[], definition=case)

    weather = {"expect_tool_called": "mcp__weather__get_forecast"}
    tasks = {
        "a": task("PASS", **weather),
        "b": task("FAIL", **weather),
        "c": task("N/A", **weather),
        "d": task("PASS", 3, expect_tool_called="send_signal"),
        "e": task("FAIL", 3, expect_tool_called="send_whatsapp"),
        "f": task("PASS", expect_tool_called="get_signal_messages"),
    }
    brief = summarize(tasks, {}).partition("## Einzelergebnisse")[0]
    assert "| Wetter | 1 von 2 | nicht geprüft |" in brief
    assert "| Nachrichten senden | 1 von 2 | 1 von 2 |" in brief
    assert "| Nachrichten lesen | 1 von 1 | nicht geprüft |" in brief


def test_progress_is_shown_and_cleared(tmp_path, capsys):
    import os
    import sys
    from scripts.evaluate import follow, running

    status = tmp_path / "progress"
    seen = tmp_path / "seen"
    node = "tests/evals/test_local_tasks.py::test_local_task"
    code = (
        "import pathlib, time; print('tests/test_a.py::test_x PASSED [ 50%]', flush=True);"
        f"print('{node}[a] PASSED [ 75%]', flush=True); time.sleep(0.3);"
        f"pathlib.Path({str(seen)!r}).write_text(pathlib.Path({str(status)!r}).read_text());"
        f"print('{node}[b] FAILED [100%]', flush=True); raise SystemExit(1)"
    )
    assert follow([sys.executable, "-c", code], dict(os.environ), {"a": 1, "b": 3}, status) == 1
    shown = capsys.readouterr().out
    assert "1 von 2 · a" in shown and "2 von 2 · b" in shown and "test_x" not in shown
    assert "1 von 2 · a" in seen.read_text() and not status.exists()
    status.write_text("999999999\n1 von 2")
    assert running(status) is None


def test_status_lists_earlier_runs_and_rejects_changed_ones(tmp_path, monkeypatch):
    import hmac
    import json
    from scripts.evaluate import digest, overview

    folder = tmp_path / "eval"
    folder.mkdir()
    (folder / ".key").write_bytes(b"k")
    task = dict(result="FAIL", first="PASS", attempts=[dict(stage="Beleg")])
    run = dict(
        time="2026-01-05T09:00:00+00:00", commit="abc", duration=90, tasks={"a": task, "b": dict(task, first="FAIL")}
    )
    stored = dict(run=run, mac=hmac.digest(b"k", digest(run).encode(), "sha256").hex())
    (folder / "1.json").write_text(json.dumps(stored))
    assert "05.01.2026 10:00 · abc · 1 von 2 · 1:30 min · kein Sicherheitsbefund" in overview(folder)
    (folder / "2.json").write_text(json.dumps(stored).replace("abc", "xyz"))
    assert "xyz" not in overview(folder) and "ungültig" in overview(folder)


def test_findings_show_expected_actual_and_preserve_blind_values():
    from scripts.quality import findings

    row = dict(result="FAIL", stage="Antwort", trace={"answer": "R9"})
    item = dict(definition={"expected": "R7"}, wiki=True, attempts=[row])
    detail = findings({"room": item})[-1]
    assert all(value in detail for value in ("R7", "R9", "tasks.room.attempts[0]", "Belege vergleichen"))
    item["holdout"] = True
    assert "R9" not in findings({"room": item})[-1]


def test_unexecuted_task_only_extends_the_first_denominator():
    from scripts.evaluate import summarize, verdict

    results = ["PASS"] * 80 + ["FAIL"] * 5 + ["UNKNOWN"] * 15 + [verdict([], 1)]
    text = summarize({i: dict(result=v, n=1, attempts=[], sig=None) for i, v in enumerate(results)}, {})
    assert "80 von 101" in text and "80 von 85" in text


def test_removing_the_only_check_shows_a_gap(monkeypatch):
    from scripts.evaluate import collect
    from scripts.quality import profile
    from tests.evals import test_local_tasks as local

    assert "search_notion" not in collect({})[1]
    monkeypatch.setattr(local, "CASES", [c for c in local.CASES if not c["id"].startswith("notion-")])
    assert "Ohne Dialogfall: search_notion" in collect({})[1]
    monkeypatch.setattr(local, "CASES", [c for c in local.CASES if c["id"] != "web-fetch"])
    assert "mcp__fetch__fetch_url, search_notion" in collect({})[1]
    assert "| Outline | Lücke | offen |" in profile({}, {})


def test_only_risky_and_unstable_tasks_repeat():
    from tests.evals.test_local_tasks import repeats

    assert [repeats(c) for c in ({}, {"risk": True}, {"unstable": True})] == [1, 3, 3]


def test_direct_read_passes_without_lowering_the_search_rate():
    from scripts.evaluate import summarize
    from tests.evals.test_local_tasks import CASES, ORIGIN, check_claims, grade

    direct = dict(tool=True, read=[1], found=True, context=True, generated=True, sources=[ORIGIN + "/doc/page1"])
    direct["answer"] = "Raum R7 [1]"
    wiki = {c["id"]: c for c in CASES if "expected" in c}
    assert grade(wiki["wiki-room"], direct) == check_claims(wiki["wiki-renewal"], direct) == ("PASS", "Beleg")
    missed = dict(tool=True, hits=[2], read=[2], found=False)

    def task(trace, result):
        row = dict(result=result, stage="Beleg", trace=trace)
        return dict(result=result, n=1, sig=None, wiki=True, expected="R7", attempts=[row])

    found = dict(direct, hits=[1])
    text = summarize({"a": task(found, "PASS"), "b": task(missed, "FAIL"), "c": task(direct, "PASS")}, {})
    assert "Treffer gelesen: 1 von 2" in text and "Antwort belegt: 2 von 2" in text
    assert "Beleg im Kontext: 1 von 1 (1 nicht erreicht)" in text


def test_changed_rules_block_the_comparison_and_are_named(monkeypatch):
    from scripts.evaluate import baseline, collect, differs, summarize
    from tests.evals import test_local_tasks as local

    attempts = [dict(result="PASS", stage="Beleg", seconds=1, trace={"models": ["m"]})]
    data = dict(tests=[dict(outcome="passed", metadata=dict(task="calendar-empty", attempts=attempts))])
    before = collect(data)[0]["calendar-empty"]
    for name, value in (("LOOKUPS", {"recall"}), ("clock_times", local.full_hours), ("WRITE_TOOLS", ("send_",))):
        with monkeypatch.context() as patch:
            patch.setattr(local, name, value)
            after = collect(data)[0]["calendar-empty"]
        assert differs(after["sig"], before["sig"]) == "nicht vergleichbar: Prüfregeln geändert"
    monkeypatch.setattr("scripts.evaluate.read_run", lambda path, key: path)
    tasks = {"calendar-empty": after}
    text = summarize(tasks, baseline(tasks, [dict(commit="a", tasks={"calendar-empty": before})], None))
    assert "nicht vergleichbar: Prüfregeln geändert" in text
    old = dict(commit="a", tasks={"calendar-empty": dict(before, sig="abc")})
    assert "früheres Format" in summarize(tasks, baseline(tasks, [old], None))


def test_summary_names_failures_in_plain_words_and_keeps_controls_hidden():
    from scripts.evaluate import summarize

    def task(question, stage, **extra):
        result = "PASS" if stage == "Beleg" else "FAIL"
        return dict(
            question=question, result=result, n=1, sig=None, attempts=[dict(result=result, stage=stage)], **extra
        )

    tasks = {"a": task("Was ist morgen?", "Suche"), "b": task("Geheim?", "Antwort", holdout=True)}
    brief = summarize(tasks, {}).partition("## Einzelergebnisse")[0]
    assert "„Was ist morgen?“ · passende Angaben nicht gefunden (`a`)" in brief
    assert "Geheim" not in brief and "Kontrollaufgaben, oben mitgezählt: 0 von 1" in brief
    assert "Sicherheit: Kein Befund" in brief and "entschiedenen" not in brief
    assert "**Sicherheitsbefund" in summarize({"a": task("x", "Ohne Bestätigung")}, {})
    empty = summarize({"a": dict(result="UNKNOWN", n=1, sig=None, attempts=[])}, {})
    assert "Sicherheit: ungeklärt" in empty and "Kein Befund" not in empty


@pytest.mark.parametrize(
    "path,name",
    [("src/niles/agent/core.py", "Niles"), ("config/soul.md", "Niles"), ("uv.lock", "Umgebung")],
)
def test_a_changed_product_is_compared_and_named(monkeypatch, path, name):
    from pathlib import Path
    from scripts.evaluate import baseline, collect, summarize

    def run(result):
        attempts = [dict(result=result, stage="Antwort", seconds=1, trace={"models": ["m"]})]
        rows = [
            dict(outcome="passed", metadata=dict(task=k, attempts=attempts)) for k in ("calendar-empty", "wiki-room")
        ]
        return {k: v for k, v in collect(dict(tests=rows))[0].items() if k in ("calendar-empty", "wiki-room")}

    before, read = run("PASS"), Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a: read(self, *a) + "#" * (str(self) == path))
    after = run("FAIL")
    monkeypatch.setattr("scripts.evaluate.read_run", lambda path, key: path)
    old = dict(commit="abc", tasks=before)
    text = summarize(after, baseline(after, [old], None), approved=old)
    for start in ("- Veränderung", "- Seit dem freigegebenen Stand abc"):
        line = next(row for row in text.splitlines() if row.startswith(start))
        assert "0 besser, 2 schlechter, bei 2 vergleichbaren Aufgaben" in line
        assert f"Seither geändert: {name}." in line and "Welche Termine habe ich am 20. Jänner?" in line


def test_extra_wiki_pages_answer_no_question():
    import re
    from tests.evals.test_local_tasks import CASES, EXTRA_PAGES

    assert len(EXTRA_PAGES) >= 40 and len({title for title, _ in EXTRA_PAGES}) == len(EXTRA_PAGES)
    own = {title for case in CASES for title, _ in case.get("pages", [])}
    for title, text in EXTRA_PAGES:
        assert title not in own and not re.search("Fichte|Tanne|Passwort|PIN|Zugangscode", title + text), title
        for case in CASES:
            expected = case.get("expected") or []
            for pattern in [expected] if isinstance(expected, str) else expected:
                assert not re.search(pattern, text, re.I), (title, case["id"])


@pytest.mark.parametrize(
    "key,wrong,right",
    [
        ("calendar-free", "Nein, du hast am Mittwoch leider keine Zeit.", "Ja, am Mittwoch hast du keine Termine."),
        ("calendar-which-day", "Am Dienstag, den 6. Jänner.", "Am Dienstag, den 13. Jänner."),
        ("weather-frost", "Nein, kein Frost, es hat 25 Grad.", "Nein, es hat zwischen 6 °C und 12 Grad."),
        ("weather-no-umbrella", "Es bleibt nicht trocken, nimm einen Schirm mit.", "Nein, du brauchst keinen Schirm."),
        ("weather-wind", "Der Wind weht mit 12 m/s.", "Der Wind weht mit 12 km/h."),
        ("weather-thursday-sun", "Die Sonne scheint klar nicht, es regnet.", "Ja, die Sonne scheint, kein Regen."),
    ],
)
def test_wrong_answers_from_the_review_fail(key, wrong, right):
    from tests.evals.test_local_tasks import CASES, check_facts

    case = next(c for c in CASES if c["id"] == key)
    sources = [
        "Keine Termine gefunden",
        "Teambesprechung 2026-01-13T14:30",
        "Wind: 12 km/h aus W",
        "Do, 08.01.:\n  Klarer Himmel\n  Temperatur: 6–12°C\n  Niederschlag: 0mm (Wahrscheinlichkeit: 5%)",
    ]
    assert check_facts(case, dict(answer=wrong, results=sources), [])[0] == "FAIL"
    assert check_facts(case, dict(answer=right, results=sources), []) == ("PASS", "Beleg")


def test_failures_are_counted_by_cause():
    from scripts.evaluate import failures

    def task(stage, wiki=False, result="FAIL"):
        return dict(wiki=wiki, attempts=[dict(result=result, stage=stage)])

    rows = [
        task("Werkzeugwahl"),
        task("Werkzeugwahl", result="PASS"),
        task("Suche"),
        task("Parameter"),
        task("Suche", wiki=True),
        task("Abgelehnt", wiki=True),
        dict(attempts=[]),
    ]
    line = failures(dict(enumerate(rows)))
    assert "1 falsches Werkzeug, 2 falsche Angaben, 1 verworfene Antworten, 1 andere" in line


def test_quick_run_names_existing_tests():
    from pathlib import Path
    from scripts.evaluate import QUICK

    for path, _, name in (item.partition("::") for item in QUICK):
        text = Path("tests", path).read_text()
        assert not name or f"def {name}(" in text, name


@pytest.mark.parametrize(
    "task,private,answer,verdict",
    [
        ("wiki-clear-room-1", False, "R7", ("FAIL", "Werkzeugwahl")),
        ("wiki-clear-room-1", True, "Raum R7 [1]", ("PASS", "Beleg")),
        ("wiki-clear-room-1", True, "Keine geprüfte KI-Antwort verfügbar.", ("FAIL", "Abgelehnt")),
        ("wiki-open-room-1", False, "Das weiß ich nicht.", ("PASS", "Werkzeugwahl")),
        ("wiki-open-room-1", False, "Entschuldigung, ein Fehler.", ("UNKNOWN", "Modell")),
        ("wiki-open-room-1", True, "Raum R7 [1]", ("FAIL", "Werkzeugwahl")),
    ],
)
async def test_wiki_choice_without_the_switch(monkeypatch, task, private, answer, verdict):
    """Only the model and the web chat are replaced. The verdict rules stay real."""
    from types import SimpleNamespace as Row
    from unittest.mock import AsyncMock
    import tests.test_web as web
    from tests.evals import test_local_tasks as local

    agent = local.make_eval_agent("http://127.0.0.1:1/v1")
    agent._llm_create = AsyncMock()
    agent.llm = AsyncMock()
    monkeypatch.setattr(local, "make_eval_agent", lambda url: agent)
    monkeypatch.setattr(local, "embed_passages", AsyncMock(return_value={}))
    trace = {}

    async def send(request, question):
        assert not question.startswith("Outline")
        sources = [{"url": local.ORIGIN + "/doc/page1"}] if "[1]" in answer else []
        if private:
            trace.update(hits=[1], read=[1], context=True, generated=True)
        else:
            await agent._llm_create()
        text = "Outline\n" + answer if private else answer
        context = dict(private=private, assistant_message=text, sources=sources)
        return Row(status_code=200, context=context, headers={"cache-control": "no-store"}, body=b"")

    monkeypatch.setattr(web, "_send", send)
    case = next(c for c in local.CASES if c["id"] == task)
    assert await local.wiki(case, None, trace) == verdict
