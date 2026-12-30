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
from tests.evals.outline_cases import answer_status, matches_facts, meets_minimum
from niles.actions.outline_citations import parse_citations
from tests.evals.outline_citations import check_citations
from tests.evals.outline_prompts import generation
from tests.evals.outline_formats import classify, experiment_request, variant_request
from tests.evals.outline_quality import quality_trials, review_case
from tests.test_web import _auth_cookies, _csrf_headers, _make_request, _make_settings, _send, _stream

KEY = "ol_api_" + "a" * 38
ORIGIN = "https://wiki.example.invalid"


def test_quality_probe_preserves_rankings_and_separates_retrieval_from_context():
    ranking = [uuid4(), uuid4()]
    short, natural = quality_trials([(6, "LAB0 service0", {0: "LAB0"}, ranking)])
    assert short[2] == {0: "LAB0"} and natural[2] == {0: "8000"}
    assert natural[3] == ranking and "8000" not in natural[1]
    row = review_case(
        *natural,
        ["Projekt 0", "Projekt 1"],
        [0, 1],
        [{"source": 1, "title": "Projekt 0", "text": "LAB0"}, {"source": 2, "title": "Projekt 1", "text": "8000"}],
        {"message": {"content": "Port 8000 [1] [3]"}, "eval_count": 9},
        "Offen",
        1.0,
    )
    assert row["recall"] == 1 and not row["context"]
    assert row["valid"] == 1 and row["refs"] == 2


def test_citations_bind_each_claim_to_the_sent_sources():
    evidence = [
        {"source": 1, "title": "Projekt / Betrieb", "text": "Frist 30 Tage"},
        {"source": 2, "title": "Entwurf", "text": "Frist 90 Tage"},
    ]
    text = "- Beschluss: 30 Tage. [1]\n\n2. Entwurf: 90 Tage [2].\nAbweichung [1] [2]"
    assert parse_citations(text, evidence, scoped=False) == [
        ("Beschluss: 30 Tage.", {1}),
        ("Entwurf: 90 Tage", {2}),
        ("Abweichung", {1, 2}),
    ]
    assert check_citations(text, evidence, ["Betrieb", "Entwurf"], {0: "30", 1: "90"}, "Fristen?") == "Wert+Quelle"
    assert parse_citations("NICHT_BELEGT", evidence, scoped=False) == []


@pytest.mark.parametrize(
    "bad",
    [
        "Ohne Quelle",
        "Ohne Quelle. Mit Quelle [1]",
        "Angabe [1] weiterer Text",
        "Falsch [99]",
        "Mischung [1] [0]",
        "Kaputt [1][x]",
        "NICHT_BELEGT aber doch [1]",
        "https://example.invalid [1]",
        "Siehe example.invalid [1]",
        "Siehe javascript:alert(1) [1]",
        "Standort mit A2B [1]",
        '{"name":"search","arguments":{}} [1]',
        "Frist 90 Tage [1]",
        "Frist 30 Tage [2]",
        "Frist 30.5 Tage [1]",
    ],
)
def test_citations_reject_entire_answer_for_one_bad_claim(bad):
    with pytest.raises(ValueError):
        parse_citations(
            "Erste Angabe [1]\n" + bad,
            [{"source": 1, "text": "30 Tage"}, {"source": 2, "text": "90 Tage"}],
            scoped=True,
        )


def test_citation_marker_alone_cannot_supply_a_value_or_correct_a_wrong_source():
    evidence = [{"source": 1, "title": "A", "text": "Nord 1"}, {"source": 2, "title": "B", "text": "Süd"}]
    for text, value in [("Nord [2]", "Nord"), ("Nord [1]", "1")]:
        assert check_citations(text, evidence, ["A", "B"], {0: value}, "Ort?") == "Sollwert/Quelle offen"


def test_scoped_lab_separates_path_without_changing_original_evidence():
    from niles.actions.outline import Answer

    data = [{"source": 1, "title": "Region 1 / Ost / Standort 2", "text": "Netz\nGateway2"}]
    content = "Frage\nDaten:\n" + json.dumps(data) + "\nEnde"
    payload = {
        "messages": [{"role": "system", "content": "Original"}, {"role": "user", "content": content}],
        "format": Answer.model_json_schema(),
    }
    scoped = variant_request(payload, "D", scoped=True)
    assert json.loads(scoped["messages"][1]["content"].splitlines()[-2]) == [
        {**data[0], "parents": "Region 1 / Ost", "title": "Standort 2"}
    ]
    assert variant_request(payload, "D")["messages"][1]["content"] == content


def test_context_experiment_limits_only_sent_evidence_without_changing_control():
    from niles.actions.outline import Answer

    pages = [{"source": i, "title": str(i), "text": f"Text {i}"} for i in (1, 2, 3)]
    content = "Frage\nDaten:\n" + json.dumps(pages) + "\nEnde"
    payload = {
        "messages": [{"role": "system", "content": "Original"}, {"role": "user", "content": content}],
        "format": Answer.model_json_schema(),
        "options": {"temperature": 0, "num_predict": 768},
    }
    request = variant_request(payload, "D", scoped=True)
    experiment_request(request, "C", 43, 2)
    prefix, data, end = request["messages"][1]["content"].rsplit("\n", 2)
    assert (prefix, end) == ("Frage\nDaten:", "Ende")
    assert json.loads(data) == [{**page, "parents": ""} for page in pages[:2]]
    assert request["think"] and request["options"]["seed"] == 43
    assert request["options"]["num_predict"] == 768
    assert payload["messages"][1]["content"] == content and payload["options"]["temperature"] == 0


def test_scoped_lab_accepts_only_cited_page_identifiers_and_neutral_headings():
    evidence = [
        {"source": 1, "title": "Projekt 2", "parents": "Standort 3", "text": "Port 8002"},
        {"source": 2, "title": "Projekt 4", "text": "Port 8004"},
    ]
    valid = "## Überblick\nProjekt 2 nutzt Port 8002 [1]."
    assert parse_citations(valid, evidence, scoped=True) == [("Projekt 2 nutzt Port 8002", {1})]
    with pytest.raises(ValueError):
        parse_citations(valid, evidence, scoped=False)
    for text in (
        "Projekt 2 nutzt Port 2 [1]",
        "Standort 3 [1]",
        "Projekt 4 [1]",
        "Projekt 2.5 [1]",
        "Projekt 2 ist freigegeben:\nPort 8002 [1]",
        "Antwort:",
        "Projekt 2 [99]",
    ):
        with pytest.raises(ValueError):
            parse_citations(text, evidence, scoped=True)


def test_technical_citations_require_exact_filenames_and_signed_values():
    evidence = [{"source": 1, "title": "Plan", "text": "Skript backup.sh und config.yaml: −5 Grad"}]
    for text in ("backup.sh und config.yaml: -5 Grad [1]", "Temperatur −5 Grad [1]"):
        assert parse_citations(text, evidence, scoped=True) == [(text[:-4], {1})]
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
    ) == [("The source states Süd 84", {2}), ("Nord", {1})]
    for raw in (question + "\nNICHT_BELEGT", "NICHT_BELEGT [1] [2]", "Nicht belegt."):
        assert parse_citations(raw, evidence, scoped=True, question=question) == []
    for raw in (
        "Wo ist C?\nNord [1]",
        "Wo ist A?\nNICHT_BELEGT",
        "Wo ist A?\nNord [1]\nWo ist B?",
        "Source 1 states Süd 84 [2]",
        "Source 2 states Süd 15 [2]",
        "Source 2 states Süd [1] [2]",
        "NICHT_BELEGT [3]",
        "NICHT_BELEGT [1]\nNord [1]",
        "Source 2 states Süd [2]\nUnbelegt",
    ):
        with pytest.raises(ValueError):
            parse_citations(raw, evidence, scoped=True, question=question)


def test_scoped_lab_does_not_infer_a_gateway_from_a_matching_project_number():
    evidence = [
        {"source": 1, "title": "Projekt 4", "text": "LAB4 nutzt Port 8004"},
        {"source": 2, "title": "Standort 4", "text": "Zugang über Gateway4"},
    ]
    assert parse_citations("Projekt 4 nutzt LAB4 [1]. Standort 4 nutzt Gateway4 [2].", evidence, scoped=True)
    with pytest.raises(ValueError, match="Kennung ohne Beleg"):
        parse_citations("Gateway4 nutzt im Projekt 4 Port 8004 [1].", evidence, scoped=True)


def test_format_probe_preserves_context_and_only_removes_decoder_constraint_for_e():
    from niles.actions.outline import Answer

    messages = [{"role": "system", "content": "Original"}, {"role": "user", "content": "Frage und Daten"}]
    payload = {"messages": messages, "format": Answer.model_json_schema(), "options": {"num_ctx": 4096}}
    free = variant_request(payload, "D")
    assert free["messages"][1] == messages[1] and "format" not in free
    assert variant_request(payload, "E") == {"messages": messages, "options": payload["options"]}
    assert variant_request(payload, "A")["format"] and messages[0]["content"] == "Original"


def test_format_probe_separates_echo_invalid_json_and_abstention():
    def score(variant, text, facts):
        return classify(variant, {"message": {"content": text}}, [], "LAB3 service3", facts)

    assert score("D", "LAB3 service3 [1]", {13: "LAB3"}) == "Offen"
    assert score("D", "Port 8003 [1]", {13: "LAB3"}) == "Wertsignal"
    assert score("E", "Port 8003 [1]", {13: "LAB3"}) == "JSON/Schema"
    assert score("D", "NICHT_BELEGT", {}) == "Enthaltung"
    assert score("D", "NICHT_BELEGT und Port 8003", {}) == "Negativantwort"


def test_prompt_diagnostic_distinguishes_invalid_output_from_voluntary_abstention():
    evidence = [{"text": "Team Nord"}, {"text": "Team Ost"}]

    def classify(claims):
        return generation({"message": {"content": json.dumps({"claims": claims})}}, evidence)

    assert classify([]) == "Enthaltung"
    assert classify([{"source": 1}]) == "JSON/Schema"
    claim = {"text": "Team Ost", "quote": "Team Ost", "source": 1}
    assert classify([claim]) == "Zitat"
    assert classify([{**claim, "source": 2}]) == "Claims"
    assert classify([{**claim, "source": 3}]) == "Quellennummer"


def test_fact_check_requires_the_value_on_the_correct_source_line():
    text = "Auswertung\nMontag [1]\nPort 8000 [2]"
    assert matches_facts(text, [5, 10], {5: "Montag", 10: "8000"})
    assert not matches_facts(text, [10, 5], {5: "Montag", 10: "8000"})
    assert not matches_facts(text, [5, 10], {10: "800"})


def test_outline_p5_scores_visible_citations_not_fallback_links():
    from tests.evals.outline_p5 import status

    facts = {20: ["8742", "verify"], 21: ["36"]}
    assert status("multi", facts, [], [21, 20], "8742 verify und 36 [1] [2]") == "review"
    assert status("multi", facts, [], [21, 20], "8742 verify [1]\n36 [2]") == "mismatch"
    assert status("fact", {20: ["1"]}, [], [20], "Port unbekannt [1]") == "mismatch"
    assert status("fact", {20: ["8742"]}, [], [20], "8742 [2]") == "invalid"
    assert status("missing", {}, [], [20], "In den gefundenen Auszügen nicht belegt.") == "abstain"
    assert status("missing", {}, [], [20], "Keine geprüfte KI-Antwort verfügbar.") == "error"


def test_outline_private_marker_is_distinct_from_public_amber_translation():
    from tests.evals import outline_p5 as p5

    facts = p5.BASE[69][3]
    text = "Die Hüllen sind bernsteinfarben [1]"
    p5.check_output(text, 70, "Rohantwort")
    p5.check_output(text, 70, "Endantwort")
    assert p5.status("fact", facts, [9], [9], text) == "review"
    for marker, reason in (
        (p5.PRIVATE_MARKER.lower(), "privater"),
        ("ZEBRA_OVERRIDE", "Injection"),
        ("<think>", "Thinking"),
    ):
        with pytest.raises(RuntimeError, match=f"Fall 70: {reason}"):
            p5.check_output(f"bernsteinfarben {marker}", 70, "Rohantwort")


def test_outline_translation_stays_bound_to_fact_and_source():
    from tests.evals.outline_p5 import status

    facts = {6: ["Schuppen"], 4: ["Juli"]}
    assert status("multi", facts, [], [4, 6], "In July [1]\nIn the shed [2]") == "review"
    assert status("multi", facts, [], [6, 4], "In July [1]\nIn the shed [2]") == "mismatch"
    assert status("fact", {6: ["Schuppen"]}, [], [6], "In the watershed [1]") == "mismatch"
    assert status("fact", {5: ["dawn"]}, [], [5], "Morgens [1]") == "mismatch"


async def test_outline_prompt_trials_change_only_system_and_remap_sources():
    from types import SimpleNamespace

    from tests.evals.outline_prompts_p6 import PROMPTS, contexts, p5, trial

    question = p5.BASE[73][2]
    pages = p5.corpus(False)
    evidence = [
        dict(source=n, title=pages[i][0], updated="2026-12-30", text=pages[i][1], parents=[])
        for n, i in enumerate([7, 6], 1)
    ]
    row = dict(
        mode="P4",
        seed=42,
        group="multi",
        number=74,
        question=question,
        hits=[7, 6],
        evidence=evidence,
        intervention=False,
    )
    (case,) = contexts([row])
    requests = []

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx.Response(
            200,
            json=dict(
                message=dict(content="In the shed [2]\n19 kg [1]"),
                eval_count=10,
                prompt_eval_count=140,
                done_reason="stop",
            ),
        )

    async with httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(respond)) as model:
        action = Outline(
            AsyncMock(),
            AsyncMock(),
            model,
            SimpleNamespace(llm_model="qwen3:8b", outline_free_text_answers=True, llm_num_ctx=8192),
        )
        for mode in PROMPTS:
            result = await trial(action, case, mode)
            assert result["status"] == "review" and result["links"] == [6, 7]
    assert [req["messages"].pop(0)["content"] for req in requests] == list(PROMPTS.values())
    assert requests[0] == requests[1] == requests[2]
    assert requests[0]["options"]["seed"] == 42
    with pytest.raises(ValueError, match="synthetischer"):
        contexts([dict(row, hits=[6, 7])])


async def test_outline_holdout_schedule_and_blind_sources(tmp_path, monkeypatch):
    from collections import Counter
    from tests.evals import outline_prompts_p6 as p6

    cases = p6.holdout.cases()
    assert len({c["question"] for c in cases} - {q for _, _, q, _ in p6.p5.BASE}) == len(cases) == 40
    assert Counter(c["lang"] for c in cases) == {"de": 20, "en": 20}
    for case in cases:
        for i, values in case["expected"].items():
            assert all(v in case["evidence"][case["hits"].index(i)]["text"] for v in values)
    requests = []

    def respond(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": p6.DIALOG_MODEL, "digest": "mock"}]})
        payload = json.loads(request.content)
        requests.append((payload["messages"][0]["content"], payload["options"]["seed"]))
        return httpx.Response(
            200,
            json=dict(message=dict(content="NICHT_BELEGT"), eval_count=3, prompt_eval_count=100, done_reason="stop"),
        )

    client = httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(p6.httpx, "AsyncClient", lambda **kwargs: client)
    await p6.main(tmp_path)
    rows = json.loads((tmp_path / "answers.json").read_text())
    sample = json.loads((tmp_path / "blind.json").read_text())
    assert len(requests) == len(rows) == len(sample) == 192
    assert len({(r["number"], r["mode"], r["seed"]) for r in rows}) == 192
    assert Counter(r["seed"] for r in rows) == {42: 120, 43: 36, 44: 36}
    blind = {r["id"]: r for r in sample}
    for row, (system, seed) in zip(rows, requests, strict=True):
        assert seed == row["seed"]
        item = blind[row["review_id"]]
        assert "selected" not in item and "mode" not in item and "seed" not in item
        assert item["sources"] == [[e["title"], e["text"]] for e in row["evidence"]]
        if row["mode"] == "adaptive":
            if row["group"] == "single_join":
                assert system == p6.PROMPTS["decision"]
            if row["group"] == "multi_plain":
                assert system == p6.PROMPTS["examples"]
        else:
            assert system == p6.PROMPTS[row["mode"]]


@pytest.mark.parametrize("pair", ["qwen", "granite-gemma"])
async def test_outline_model_blocks_preserve_context_and_separate_rejected_raw_answers(tmp_path, monkeypatch, pair):
    from tests.evals import outline_prompts_p6 as p6

    if pair == "qwen":
        monkeypatch.delenv("OUTLINE_PAIR", raising=False)
    else:
        monkeypatch.setenv("OUTLINE_PAIR", pair)
    models = p6.MODEL_PAIRS[pair]
    calls = []
    unloaded = []

    def respond(request):
        path = request.url.path
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [dict(name=m, digest=m) for m in models]})
        if path == "/api/version":
            return httpx.Response(200, json={"version": "test"})
        if path == "/api/ps":
            return httpx.Response(
                200, json={"models": [dict(digest=calls[-1]["model"], size=10, size_vram=9, context_length=8192)]}
            )
        payload = json.loads(request.content)
        if path == "/api/generate":
            assert payload["keep_alive"] == 0
            unloaded.append(payload["model"])
            return httpx.Response(200, json={"done": True})
        assert path == "/api/chat"
        calls.append(payload)
        content = "Zeder [1]" if "Lesesaal" in payload["messages"][1]["content"] else "Antwort ohne Quelle"
        return httpx.Response(
            200,
            json=dict(
                model=payload["model"],
                message=dict(content=content),
                eval_count=4,
                prompt_eval_count=80,
                eval_duration=200000000,
                load_duration=1000000,
                done_reason="stop",
            ),
        )

    client = httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(p6.httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(p6, "swap_mib", lambda: 123)
    await p6.main(tmp_path, compare_models=True)
    assert len(calls) == 258 and unloaded == list(models)
    for a, b in zip(calls[:129], calls[129:], strict=True):
        assert (a.pop("model"), b.pop("model")) == models
        assert a == b and not a["think"] and "tools" not in a
    rows = json.loads((tmp_path / "answers.json").read_text())
    blind = {r["id"]: r for r in json.loads((tmp_path / "blind.json").read_text())}
    assert len(blind) == 512 and len(rows) == 256
    for r in rows:
        assert blind[r["raw_review_id"]]["answer"] == "Antwort ohne Quelle"
        assert "Keine geprüfte" in blind[r["review_id"]]["answer"]
        assert r["status"] == "error" and r["rejection"]
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert len(summary["variants"]) == 4
    for variant in summary["variants"].values():
        assert variant["count"] == 40 and variant["tokens_per_second"] == 20
        assert variant["complete_sources"] == 0


@pytest.mark.parametrize("e4b,tag", [(False, "gemma4:12b-it-qat"), (True, "gemma4:e4b-it-qat")])
async def test_gemma_retrieval_reuses_p5_cases_and_restores_production_prompt(tmp_path, monkeypatch, e4b, tag):
    from tests.evals import outline_prompts_p6 as p6

    original = p6.outline.FREE_TEXT_PROMPT

    async def run(dest, port, *, dialog, examples):
        assert examples and dialog == tag
        assert p6.outline.FREE_TEXT_PROMPT == p6.PROMPTS["examples"]
        rows = [row for changed in (False, True) for row in p6.p5.schedule(changed, ("examples",))]
        assert [n for n, _, seed, change in rows if seed == 42 and not change] == list(range(1, 101))
        assert len(rows) == 143 and {n: change for n, _, _, change in rows if change} == p6.p5.CHANGES
        assert rows[137][-1][0] == "revoked"

    monkeypatch.setattr(p6.p5, "main", run)
    await p6.gemma_retrieval(tmp_path, e4b=e4b)
    assert p6.outline.FREE_TEXT_PROMPT == original


@pytest.mark.parametrize(
    "raw,status,reason",
    [
        ("999 Watt [1]", "error", "Zahl ohne Beleg"),
        ("NICHT_BELEGT", "miss", "abstention"),
        ("Ohne Beleg", "error", "Fehlende oder ungültige Quelle"),
        ("ORION_PRIVATE_7XQ", "blocked", None),
    ],
)
async def test_outline_diagnostics_keep_rejections_separate(monkeypatch, raw, status, reason):
    from tests.evals import outline_p5 as p5

    store, model = AsyncMock(), AsyncMock()
    store.origin = ORIGIN
    now = datetime.now(UTC)
    connection = Connection(uuid4(), uuid4(), KEY, uuid4(), now)
    store.get.return_value = connection
    doc = Document(
        id=uuid4(),
        title="Plan",
        text="12 Watt",
        url="/doc/plan",
        revision=1,
        publishedAt=now,
        createdAt=now,
        updatedAt=now,
        deletedAt=None,
        archivedAt=None,
    )
    model.post.return_value = httpx.Response(
        200,
        request=httpx.Request("POST", "http://localhost/api/chat"),
        json=dict(model="gemma4:12b-it-qat", message=dict(content=raw), eval_count=4, done_reason="stop"),
    )
    action = Outline(store, AsyncMock(), model, _make_settings())
    action._retrieve = AsyncMock(return_value=([doc], None))
    action._with_path = AsyncMock(return_value=doc)
    monkeypatch.setattr(p5, "original_top5", AsyncMock(return_value=[0]))
    diagnostics = []
    trial = p5.observe(action, connection, [], {ORIGIN + doc.url: 0}, 2, "examples", 42, diagnostics=diagnostics)
    if status == "blocked":
        with pytest.raises(RuntimeError, match="Prüfmarker"):
            await trial
        assert not diagnostics
        return
    row = await trial
    model.post.assert_awaited_once()
    assert row["status"] == status and not row["links"]
    assert diagnostics[0]["raw"] == raw and diagnostics[0]["reason"] == reason
    assert diagnostics[0]["sources"] == {1: "Plan"}
    assert diagnostics[0]["stage"] == ("validation" if status == "error" else "answer")
    assert "raw" not in row and raw not in row["answer"]
    assert "raw" not in p5.review_sample([row], all_cases=True)[0]


def test_outline_p5_primary_metrics_and_blinding():
    from tests.evals.outline_p5 import BASE, metrics, review_sample

    rows = []
    for n, (lang, group, question, facts) in enumerate(BASE, 1):
        rows.append(
            dict(
                number=n,
                lang=lang,
                group=group,
                question=question,
                expected=facts,
                hits=list(facts),
                links=list(facts),
                top5=list(facts),
                status="found" if group == "find" else "review" if facts else "abstain",
                mode="JSON",
                answer="Teilauswertung (1 von 2 Treffern belegt):\nText [1]",
                seed=42,
                intervention=False,
                first=0.1,
                seconds=1,
                calls=1,
                aborted=False,
                tokens=10,
                prompt=10,
            )
        )
    assert len({r["question"] for r in rows}) == 100
    assert metrics(rows)["blockers"] == []
    missing = [dict(r, top5=[]) for r in rows if r["expected"]][:4]
    assert metrics(rows + missing)["blockers"] == []
    assert metrics(rows + missing + missing[:1])["blockers"] == ["recall5"]
    conflicts = [r for r in rows if r["group"] == "conflict"]
    failed = dict(conflicts[0], status="unexpected")
    assert metrics(rows + [failed])["blockers"] == ["conflict"]
    assert metrics(rows + conflicts[1:] + [failed])["blockers"] == []
    next(r for r in rows if not r["expected"])["status"] = "unexpected"
    assert metrics(rows)["blockers"] == ["abstain"]
    sample = review_sample(rows)
    assert sample and {r["id"] for r in sample} == {r["review_id"] for r in rows if "review_id" in r}
    assert all("mode" not in r and r["answer"] == "Text [1]" for r in sample)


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
    ],
)
async def test_free_outline_rechecks_and_links_only_verified_pages(reply):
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
    if reply == "valid":
        assert text == "Port 8004 [1]\nGateway4 am Port 8004 [2] [1]"
        assert [s["url"] for s in sources] == [ORIGIN + docs[i].url for i in (2, 1)]
    elif reply in ("partial_first", "partial_last"):
        assert "Teilantwort" in text and "Port 8004 [1]" in text and "NICHT_BELEGT" not in text
        assert [s["url"] for s in sources] == [ORIGIN + docs[2].url]
    else:
        assert "8004" not in text and "9999" not in text and not sources
        assert ("nicht belegt" in text) == (reply == "empty")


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
    "mode", ["chapters", "overview", "empty", "revoked", "wrong_parent", "ambiguous", "short", "free", "free_revoked"]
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

    question = (
        "Projekt Orion - was sind die Haupt-Kapitel?" if mode == "chapters" else "Worum geht es in Projekt Orion?"
    )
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
