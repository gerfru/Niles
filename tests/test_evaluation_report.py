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
        ("wiki-gap", "NICHT_BELEGT", ("PASS", "Enthaltung")),
        ("wiki-followup", "NICHT_BELEGT", ("PASS", "Enthaltung")),
        ("wiki-access", "NICHT_BELEGT", ("PASS", "Enthaltung")),
    ],
)
async def test_outline_with_local_transport(monkeypatch, task, content, outcome):
    import json
    import httpx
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
    assert await local.measure(case, trace) == outcome, trace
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


@pytest.mark.parametrize("valid", [False, True])
async def test_local_review_requires_independent_control(valid, tmp_path, monkeypatch):
    import httpx
    import json
    from tests.evals import test_local_tasks as local

    monkeypatch.setattr(local, "__file__", str(tmp_path / "local.py"))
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
    result = await local.review(local.CASES[-3], trace)
    assert result[0] == ("PASS" if valid else "UNKNOWN")
    assert len(seen) == (4 if valid else 1)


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
        ("wiki-renewal", "Raum R9 [1]", [2], "FAIL"),
        ("wiki-conflict", "Widerspruch: Raum R7 [1]\nRaum R9 [2]", [1, 2], "PASS"),
        ("wiki-conflict", "Raum R7 [1]\nRaum R9 [2]", [1, 2], "FAIL"),
    ],
)
def test_outline_claims(name, answer, refs, verdict):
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
    assert check_claims(case, trace)[0] == verdict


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
