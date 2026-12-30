"""Offline regression tests for Make orchestration. No Ollama or product credentials."""

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import field11
import local
import progress
import run
import suite


class Workflow(unittest.TestCase):
    def test_p7_external_dataset(self):
        import p7

        root = self.base
        (root / "documents").mkdir()
        (root / "README.md").write_text("Synthetic")
        docs, questions, refs = [], [], []
        for i in reversed(range(75)):
            name = f"documents/D{i}.md"
            (root / name).write_text("Test " * (3100 if i < 5 else 1))
            docs.append(
                dict(
                    id=f"D{i}",
                    file=name,
                    title=f"Title{i}",
                    collection="Lab",
                    parent_id="D0" if i else None,
                    language="de",
                    created_at="2025-01-01",
                    updated_at="2025-01-02",
                )
            )
        categories = [n for n, count in enumerate((5, 15, 15, 15, 15, 15, 20, 20, 30)) for _ in range(count)]
        for i, category in enumerate(categories):
            questions.append(dict(id=f"Q{i}", question=f"Example {i}", language="de" if i < 90 else "en"))
            refs.append(
                dict(
                    id=f"Q{i}",
                    domain=str(i % 5),
                    category=str(category),
                    cross_language=i >= 90,
                    difficulty="easy" if i < 45 else "medium" if i < 120 else "difficult",
                    answerable=i < 135,
                    reference_answer="Test",
                    optional_documents=[],
                    required_documents=["D0"] if i < 135 else [],
                    evidence=[dict(document_id="D0", quote="Test")] if i < 135 else [],
                )
            )
        for name, data in (("documents", docs), ("questions", questions), ("references", refs)):
            run.write(root / f"{name}.json", data)
        checks = {str(f.relative_to(root)): run.digest(f) for f in root.rglob("*") if f.is_file()}
        run.write(root / "manifest.json", dict(sha256=checks))
        self.assertEqual(p7.load(root)[0]["D74"][2], 0)
        (root / "documents/D0.md").write_text("changed")
        with self.assertRaisesRegex(ValueError, "Prüfsumme"):
            p7.load(root)

    def test_p7_baseline_and_blind_evidence(self):
        import p7

        rows = [
            dict(
                id="Q1",
                question="Where?",
                answer="Here [1]",
                review_id="blind",
                context=[],
                hits=["D2", "D1"],
                links=["D1"],
                top5=["D2"],
            )
        ]
        refs = {
            "Q1": dict(
                category="fact",
                required_documents=["D1"],
                reference_answer="private key for scoring",
                evidence=[dict(document_id="D1", quote="Here")],
            )
        }
        blind, scores = p7.assess(rows, refs, {"D1": ("Title", "Here", None)})
        self.assertEqual(scores, dict(scored=1, recall3=1, recall5=0, mrr3=0.5))
        self.assertEqual(blind[0]["sources"], [("Title", "Here")])
        self.assertNotIn("reference_answer", blind[0])
        records = [dict(mode=m, run=str(n)) for n, m in enumerate(("full", "p7", "p7", "p7"))]
        with patch.object(local, "history", return_value=records), patch.dict(os.environ, FIELD="p7"):
            self.assertEqual(local.select(True), (records[1], records[3]))
        summary = dict(protocol="abc", models={}, variants={"p7": scores})
        self.assertEqual(suite.outline_delta(summary, summary), {})
        self.assertEqual(suite.outline_delta(summary, dict(summary, protocol="other"))["status"], "not_comparable")

    def test_worklist_preserves_ids_and_separates_parent(self):
        import coverage12

        items = [
            dict(id=k, status="open", dependencies=[], expected=k, method="read", control="check")
            for k in ("a", "b", "c", "d", "parent")
        ]
        items[1]["expected"] = "a"
        items[-1]["dependencies"] = ["a", "b"]
        groups = coverage12.worklist(items, {"a": "proof", "b": "proof", "c": "proof"})
        self.assertEqual(len(groups), 4)
        self.assertEqual(sorted(k for g in groups for k in g["ids"]), ["a", "b", "c", "d", "parent"])
        self.assertIn(["a", "b"], [g["ids"] for g in groups])
        self.assertEqual(next(g for g in groups if g["ids"] == ["parent"])["depends_on"], ["a", "b"])

    def test_sample_is_stable_and_never_draws_open_cases(self):
        import coverage12

        rows = {f"Dialog/P10/pi-case/{n}": "pass" for n in range(1, 4)}
        rows.update({"Dialog/P10/pi-other/1": "open", "Dialog/P10/pi-error/1": "fail"})
        sample = coverage12.sample(rows, 12)
        self.assertEqual(sample, coverage12.sample(dict(reversed(rows.items())), 12))
        self.assertEqual(len(sample["ids"]), 1)
        self.assertTrue(sample["ids"][0].startswith("Dialog/P10/pi-case/"))

    def test_shadow_never_replaces_reviews(self):
        rows = [dict(id=k, sources=[["title", "text"]]) for k in ("a", "b", "c")]
        run.write(self.base / "blind.json", rows)
        reviews = {"a": "unsupported", "b": "correct"}
        pilot = dict(
            blind_sha256=run.digest(self.base / "blind.json"),
            model_digest="ab" * 32,
            rubric="v1",
            proposals={"a": {"label": "correct", "sources": [1]}, "b": {"label": "unknown", "sources": []}},
        )
        path = self.base / "shadow.json"
        run.write(path, pilot)
        self.assertEqual(suite.shadow(self.base, reviews)["false_accept"], 1)
        self.assertEqual(suite.shadow(self.base, {})["compared"], 0)
        self.assertEqual(reviews["a"], "unsupported")
        for key, refs in (("missing", [1]), ("a", [2]), ("b", [])):
            path.write_text(json.dumps(dict(pilot, proposals={key: dict(label="correct", sources=refs)})))
            with self.assertRaises(ValueError):
                suite.shadow(self.base, reviews)

    def test_incompatible_outline_preserves_core_summary(self):
        before = dict(protocol="old", models={"gemma": "same"})
        self.assertEqual(suite.outline_delta(before, dict(before, protocol="new"))["status"], "not_comparable")
        summary = dict(
            automatic_changes={"dialog": ["fail", "pass"]},
            counts={"open": 3},
            supplement_changes={"outline/status": "not_comparable"},
        )
        decision = local.overview(summary, {})
        self.assertEqual(decision["fixed"], ["dialog"])
        self.assertEqual(decision["not_comparable"], ["outline"])

    def test_overview_identifies_comparison_without_raw_evidence(self):
        summary = dict(
            mode="full",
            commit="a" * 40,
            previous_commit="b" * 40,
            counts={"open": 1},
            automatic_changes={},
            run="/private/test",
            pending=[{"task": "private dialogue"}],
            worklist=[dict(action="review", evidence_ref="/private/trace")],
        )
        result = local.overview(summary, {"technical": {"folder": "/private/tests", "arguments": ["private"]}})
        self.assertEqual(result["mode"], "full")
        self.assertEqual(result["commit"], summary["commit"])
        self.assertEqual(result["previous_commit"], summary["previous_commit"])
        self.assertNotIn("private", json.dumps(result))

    def test_outline_sample_uses_only_reviewed_primary_cases_per_language(self):
        rows = [
            dict(
                mode="examples",
                retrieval_test=True,
                review_id=k,
                seed=42,
                intervention=False,
                number=n,
                lang=lang,
                group="fact",
            )
            for n, (k, lang) in enumerate([("a", "de"), ("b", "en"), ("c", "de")])
        ]
        run.write(self.base / "answers.json", rows)
        run.write(self.base / "reviews.json", {"a": "correct", "b": "correct"})
        self.assertEqual(suite.review_supplement(self.base)["sample"]["ids"], ["a", "b"])

    def test_tool_comparison_does_not_hide_swapped_results(self):
        rows = [dict(id=k, mode="on", repeat=1, correct=k == "a", local_date="2026-12-30") for k in "ab"]
        new = [dict(row, correct=not row["correct"]) for row in rows]
        report = dict(
            protocol="v1",
            rows=rows,
            timezone="UTC",
            digest="ab" * 32,
            tools_on=["a"],
            tools_off=[],
            temperature=0,
            context=8192,
            thinking=False,
            max_tokens=128,
        )
        changes = local.tool_changes(report, dict(report, rows=new))
        self.assertEqual(changes["routing"], {"a/on/1": [True, False], "b/on/1": [False, True]})
        for other in (dict(rows=new), dict(report, rows=new[:1]), dict(report, rows=new[::-1])):
            self.assertEqual(local.tool_changes(report, other)["status"], "not_comparable")
        with self.assertRaises(ValueError):
            local.tool_changes(report, dict(report, rows=rows + rows))

    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.enterContext(patch.object(local, "BASE", self.base))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_full_selection(self):
        targets = ["a.py", "a.py::test_sub", "b.py::test_s6_p02_event", "c.py::test_key", "a.py"]
        self.assertEqual(suite.selectors(targets), ["a.py", "c.py::test_key"])
        self.assertNotIn("(allow network-outbound", local.sandbox(offline=True)[-1])

    def test_progress_counts_finished_tests_and_limits_log_output(self):
        with (
            patch.object(progress.os, "isatty", return_value=False),
            patch.object(progress.os, "write") as write,
            patch.object(progress.time, "monotonic", side_effect=[0, 1, 65, 66]),
        ):
            counter = progress.Progress(3, 2)
            for _ in range(3):
                counter.pytest_runtest_logfinish()
            self.assertEqual(
                [call.args[1].decode() for call in write.call_args_list],
                ["Tests: 0/3 (0 %) · 00:00\n", "Tests: 2/3 (66 %) · 01:05\n", "Tests: 3/3 (100 %) · 01:06\n"],
            )

    def test_database_cleanup_on_setup_failure(self):
        for address in ("127.0.0.1:5432", "0.0.0.0:60453", "127.0.0.1:60453"):
            with (
                self.subTest(address=address),
                patch.object(local.shutil, "which", return_value="/docker"),
                patch.object(local, "command") as command,
            ):
                started = subprocess.CompletedProcess([], 0, stdout="owned\n")
                port = subprocess.CompletedProcess([], 0, stdout=address)
                command.side_effect = [started, port, started, ValueError("migration"), started]
                expected = "migration" if address == "127.0.0.1:60453" else "Testport"
                with self.assertRaisesRegex(ValueError, expected), local.postgres("image", {}):
                    self.fail("database not isolated")
                self.assertEqual(command.call_args.args[0], ["/docker", "rm", "-f", "owned"])

    def test_database_access_only_for_core(self):
        env = {"LLM_BASE_URL": "http://127.0.0.1:21434/v1"}
        prefix = local.sandbox(21434)
        with (
            patch.object(local.shutil, "which", return_value="/docker"),
            patch.object(local, "command") as command,
            patch.object(local, "report", return_value=0),
            patch.object(suite, "collect", return_value={}) as collect,
        ):
            command.side_effect = [
                subprocess.CompletedProcess([], 0, stdout=text)
                for text in ("owned", "127.0.0.1:60453", "", "", "", "receipt abc", "")
            ]
            local.execute("full", self.base, "pin", prefix, env, targets=["a.py"], image="image")
            migration, _, core, cleanup = command.call_args_list[-4:]
            self.assertEqual(migration.kwargs["env"]["POSTGRES_PORT"], "60453")
            self.assertEqual(core.kwargs["env"]["POSTGRES_HOST_PORT"], "60453")
            self.assertIn("localhost:60453", core.args[0][4])
            self.assertIn("localhost:21434", core.args[0][4])
            self.assertEqual(cleanup.args[0][-1], "owned")
            self.assertEqual(collect.call_args.args[2:4], (prefix, env))
            self.assertNotIn("EVOLUTION_POSTGRES_PASSWORD", env)
            self.assertNotIn("60453", prefix[-1])

    def test_full_collection_and_integrity(self):
        import verify
        from methods import SUITES

        ctx = dict.fromkeys(run.FIELDS, "ab" * 32)
        model = local.GEMMA_12B
        ctx.update(
            model=model,
            quantization="Q4",
            models=run.model_set(
                dict(dialog=model), [dict(name=model, digest="ab" * 32, details=dict(quantization_level="Q4"))]
            ),
        )
        run.write(self.base / "context.json", ctx)
        cases = suite.probes.plan()
        calls = []

        def measure(dest, prefix, env, targets):
            name = dest.name
            calls.append(name)
            tests = []
            if name == "technical":
                self.assertIn("NILES_EVAL_OFFLINE_REPORT", env)
                tests.append(dict(nodeid="a.py::test_skip", outcome="skipped"))
            else:
                for key in SUITES[name]:
                    for phase in ("normal", "control"):
                        k = f"{key}.{phase}"
                        case = cases[k]
                        trace = verify.Proofs().lab_trace(key, phase == "control", case["expected"])
                        passed = dict(outcome="passed")
                        tests.append(
                            dict(
                                nodeid=f"tests/evals/{name}.py::test_measure[{k}]",
                                outcome="passed",
                                setup=passed,
                                call=passed,
                                teardown=passed,
                                metadata=dict(
                                    case=k, trace=trace, values=None if case["method"] == "hybrid" else case["expected"]
                                ),
                            )
                        )
            raw = dict(
                tests=tests,
                summary=dict(collected=len(tests), total=len(tests), skipped=int(name == "technical")),
                exitcode=0,
            )
            run.write(dest / "pytest.json", raw)
            return raw

        with (
            patch.object(suite, "measure", side_effect=measure),
            patch.object(
                suite,
                "outline",
                return_value=dict(status="open", protocol="test", models={}, JSON={}, P4={}, stable=0, changes={}),
            ) as outline_stage,
            patch.object(run, "pin"),
            patch.dict(os.environ, LAB_MODEL="stale"),
        ):
            digest = suite.collect(self.base, "pin", [], {"LLM_BASE_URL": "http://127.0.0.1:11434/v1"}, ["a.py"], "abc")
        self.assertTrue(outline_stage.call_args.kwargs["production"])
        record = dict(suite=digest, pin="pin", receipt="abc")
        stages = suite.checked(self.base, record)
        self.assertEqual(calls, ["lab", "lab_dialog", "technical"])
        self.assertEqual(suite.status(stages), 1)
        self.assertEqual(stages["technical"]["pending"], {"a.py::test_skip": "skipped"})
        self.assertEqual(sum(stages["probes"]["counts"].values()), len(cases))
        self.assertGreater(stages["pairs"]["prepared"], 0)
        self.assertEqual(stages["lab"]["counts"]["match"], 18)
        self.assertEqual(stages["lab_dialog"]["counts"]["open"], 8)
        tasks = suite.probe_worklist(self.base, stages)
        self.assertEqual(sum(t["action"] == "review" for t in tasks), 8)
        self.assertEqual(sum(t["action"] == "external" for t in tasks), 144)
        self.assertEqual(sum(t["action"] == "manual" for t in tasks), 16)
        record["run"] = str(self.base / "run")
        self.assertEqual(suite.changes(record, record), {})
        self.assertIsNone(suite.changes({}, record))
        local.save(self.base / "index.json", record)
        previous = dict(run=record["run"], receipt="abc")
        local.attach_suite(previous)
        self.assertEqual(previous, record)
        other = dict(previous, run=str(self.base / "other" / "run"))
        with (
            patch.object(suite, "checked", return_value=stages),
            patch.object(
                run,
                "read",
                side_effect=[
                    {"tests": [{"nodeid": "a", "outcome": "failed"}]},
                    {"cases": {}},
                    {"tests": [{"nodeid": "a", "outcome": "passed"}]},
                    {"cases": {}},
                ],
            ),
        ):
            self.assertEqual(suite.changes(previous, other), {"technical/a": ["failed", "passed"]})
        (self.base / "lab/pytest.json").write_text("{}")
        with self.assertRaises(ValueError):
            suite.checked(self.base, record)

    def test_outline_history_is_open_and_checks_evidence(self):
        folder = self.base / "local-test" / "outline"
        folder.mkdir(parents=True)
        blind = local.save(folder / "blind.json", [])
        summary = dict(protocol="v1", models={}, JSON={}, P4={}, stable=1, changes={}, review_sha256=blind)
        record = dict(
            mode="outline",
            run=str(folder),
            pin="test",
            answers=local.save(folder / "answers.json", []),
            receipt=local.save(folder / "summary.json", summary),
        )
        local.save(folder.parent / "index.json", record)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(local.report(local.select(False)[0], record), 1)
        with self.assertRaises(ValueError):
            suite.outline_changes(summary, dict(summary, protocol="v2"))
        (folder / "answers.json").write_text("[1]")
        with self.assertRaisesRegex(ValueError, "Antworten verändert"):
            local.report(record)

    def test_prompt_reviews_do_not_count_missing_or_unknown_verdicts(self):
        local.save(self.base / "answers.json", [dict(mode="P4", review_id="a"), dict(mode="P4", review_id="b")])
        path = self.base / "reviews.json"
        local.save(path, {"a": "irrelevant"})
        self.assertEqual(suite.prompt_review(self.base), {"P4": {"irrelevant": 1, "open": 1}})
        for invalid in ({"c": "correct"}, {"a": "pass"}):
            path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                suite.prompt_review(self.base)

    def test_holdout_accuracy_excludes_repeats_and_waits_for_complete_review(self):
        local.save(
            self.base / "answers.json",
            [
                dict(mode="adaptive", holdout=True, review_id=key, seed=seed)
                for key, seed in (("a", 42), ("b", 42), ("c", 43))
            ],
        )
        path = self.base / "reviews.json"
        local.save(path, {"a": "correct", "c": "correct"})
        self.assertIsNone(suite.prompt_review(self.base)["adaptive"]["accuracy"])
        path.write_text(json.dumps({"a": "correct", "b": "partial", "c": "correct"}))
        self.assertEqual(suite.prompt_review(self.base)["adaptive"]["accuracy"], 0.5)

    def test_tool_models_use_separate_blocks_and_verify_both_reports(self):
        self.check_tool_models(local.TOOL_MODELS)

    def test_diagnostics_only_runs_weather_pair_and_outline_subset(self):
        def measure(folder, prefix, env, targets):
            self.assertEqual(env["NILES_LAB_OUTPUT"], str(folder))
            self.assertEqual(
                targets, [f"tests/evals/lab_dialog.py::test_measure[WETTER.{p}]" for p in ("normal", "control")]
            )
            for phase in ("normal", "control"):
                local.save(folder / f"WETTER.{phase}-diagnostics.json", {})
            return dict(summary=dict(passed=2), exitcode=0)

        env = dict(LLM_BASE_URL="http://127.0.0.1:12345/v1")
        with (
            patch.object(local, "git", side_effect=["pin", ""]),
            patch.object(local.os, "umask"),
            patch.object(local, "isolated", return_value=contextlib.nullcontext(([], env, None))),
            patch.object(suite, "measure", side_effect=measure),
            patch.object(local, "command") as launch,
            patch.object(run, "pin"),
        ):
            self.assertEqual(local.main("diagnostics"), 0)
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0][-2:], ["12345", "--diagnostics"])
        self.assertEqual(local.history(), [])

    def test_e4b_only_runs_one_block_and_report_needs_no_environment(self):
        os.environ["GEMMA"] = "e4b"
        self.check_tool_models(("gemma4:e4b-it-qat",))

    def test_blocked_latency_only_runs_gemma_12b(self):
        os.environ["GEMMA"] = "12b-blocks"
        self.check_tool_models(("gemma4:12b-it-qat",), flag="--blocked")

    def test_late_clock_only_runs_gemma_12b(self):
        os.environ["GEMMA"] = "12b-clock"
        self.check_tool_models(("gemma4:12b-it-qat",), flag="--clock")

    def test_invalid_gemma_does_not_fall_back_to_pair(self):
        with (
            patch.dict(os.environ, GEMMA="4b"),
            patch.object(local.os, "umask"),
            self.assertRaisesRegex(ValueError, "GEMMA=e4b"),
        ):
            local.main("tool-models")

    def test_e4b_outline_uses_retrieval_instead_of_model_replay(self):
        with (
            patch.dict(os.environ, GEMMA="e4b"),
            patch.object(local, "git", side_effect=["pin", ""]),
            patch.object(local.os, "umask"),
            patch.object(local, "command", side_effect=InterruptedError) as launch,
            self.assertRaises(InterruptedError),
        ):
            local.main("outline-gemma")
        self.assertEqual(launch.call_args.args[0][-1], "--gemma-e4b")

    def check_tool_models(self, models, flag="--compare"):
        @contextlib.contextmanager
        def isolated(folder, *, tool_model):
            path = folder / "context.json"
            local.save(path, dict(model=tool_model, model_digest="ab" * 32))
            yield [], {"LLM_MODEL": tool_model}, path

        def compare(args, *, env, check):
            self.assertEqual(args[-1], flag)
            summary = {"total_correct": 150}
            if flag in ("--blocked", "--clock"):
                summary["order"] = "blocked"
            local.save(Path(args[-2]), dict(model=env["LLM_MODEL"], summary=summary))

        with (
            patch.object(local, "git", side_effect=["pin", ""]),
            patch.object(local, "isolated", isolated),
            patch.object(local, "command", compare),
            patch.object(run, "pin"),
            patch.object(local.os, "umask"),
        ):
            self.assertEqual(local.main("tool-models"), 1)
        record = local.history()[0]
        folder = Path(record["run"])
        self.assertEqual(set(run.read(folder / "summary.json")), set(models))
        os.environ.pop("GEMMA", None)
        self.assertEqual(local.report(record), 1)
        (folder / "gemma4" / "routing.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Werkzeugantworten"):
            local.report(record)

    def test_retrieval_interventions_do_not_inflate_primary_accuracy(self):
        local.save(
            self.base / "answers.json",
            [
                dict(mode="examples", retrieval_test=True, review_id=k, seed=42, intervention=k == "b")
                for k in ("a", "b")
            ],
        )
        local.save(self.base / "reviews.json", {"a": "partial", "b": "correct"})
        result = suite.prompt_review(self.base)["examples"]
        self.assertEqual(result["accuracy"], 0)
        self.assertEqual(result["interventions"], {"correct": 1})

    def test_model_review_separates_parser_and_answer_failures(self):
        local.save(
            self.base / "answers.json",
            [
                dict(
                    mode="A",
                    holdout=True,
                    review_id="a",
                    raw_review_id="x",
                    seed=42,
                    group="fact",
                    expected={"0": ["1"]},
                    rejection="format",
                ),
                dict(mode="A", holdout=True, review_id="b", raw_review_id="y", seed=42, group="missing", expected={}),
            ],
        )
        self.assertIsNone(suite.prompt_review(self.base)["A"]["raw_accuracy"])
        local.save(self.base / "reviews.json", dict(a="error", x="correct", b="unsupported", y="unsupported"))
        result = suite.prompt_review(self.base)["A"]
        self.assertEqual((result["raw_accuracy"], result["accuracy"]), (0.5, 0))
        self.assertEqual((result["correct_raw_rejected"], result["incorrect_passed"]), (1, 1))

    def test_invalid_extra_collection(self):
        self.assertEqual(suite.status({"lab": {"error": "ValueError"}}), 2)
        for node in ("a.py::test_s6_p01", "a.py::test_duplicate"):
            entry = dict(nodeid=node, outcome="passed")
            with self.assertRaises(ValueError):
                suite.technical(dict(tests=[entry, entry], summary=dict(collected=2)))

    def test_partial_run_does_not_replace_last(self):
        with patch.object(local, "command", return_value=subprocess.CompletedProcess([], 2, "")):
            with self.assertRaises(ValueError):
                local.execute("quick", self.base, "pin")
        self.assertEqual(local.history(), [])

    def test_open_cases_keep_failure_and_index(self):
        with patch.object(
            local,
            "command",
            side_effect=[
                subprocess.CompletedProcess([], 1, "receipt abc counts {}"),
                subprocess.CompletedProcess(
                    [],
                    1,
                    json.dumps(
                        dict(
                            release=False,
                            counts={"open": 1},
                            mode="benchmark",
                            commit="pin",
                            missing=[],
                            observations=dict(cases=[], fields={}, automatic={}, manual={}),
                        )
                    ),
                ),
            ],
        ):
            folder = self.base / "local-one"
            folder.mkdir()
            self.assertEqual(local.execute("benchmark", folder, "pin"), 1)
            self.assertEqual(local.select(False)[0]["receipt"], "abc")

    def test_compare_skips_other_modes(self):
        new = dict(mode="quick", run="new")
        old = dict(mode="quick", run="old")
        with patch.object(local, "history", return_value=[new, dict(mode="full", run="other"), old]):
            self.assertEqual(local.select(True), (new, old))

    def test_no_implicit_downgrade(self):
        with self.assertRaises(ValueError):
            local.select(True)
        os.environ["RUN"] = "partial"
        with self.assertRaises(ValueError):
            local.select(False)

    def test_markdown_separates_verdicts_and_repeats(self):
        keys = [f"Dialog/P10/test/{i}" for i in range(1, 4)]
        summary = dict(mode="full", commit="abc", missing=[])
        data = dict(cases=keys, automatic=dict.fromkeys(keys, "pass"), manual={}, fields={"06": keys})
        report = local.markdown(summary, data, self.base, {})
        self.assertIn("| Technik | 1/1 | 100.0 %", report)
        self.assertIn("| Fachurteil | 0/0 | – | 0 | 1 |", report)
        self.assertIn("| PASS | UNKNOWN | Vertrauenswürdigkeit", report)
        self.assertIn("lab · nicht ausgeführt", report)
        self.assertIn("Entscheidung offen", report)
        data["automatic"][keys[1]] = "fail"
        summary["automatic_changes"] = {keys[1]: ["pass", "fail"], keys[2]: [None, "fail"]}
        report = local.markdown(summary, data, self.base, {})
        self.assertEqual(report.count("technisch PASS → FAIL"), 1)
        self.assertIn("| Technik | 0/1 | 0.0 % | 1", report)

    def test_markdown_missing_and_na(self):
        missing = "pytest/P32/check"
        data = dict(cases=[missing, "R/1"], automatic={}, manual={"R/1": "na"}, fields={"12": [missing]})
        summary = dict(mode="quick", commit="abc", missing=[missing])
        report = local.markdown(summary, data, self.base, {})
        self.assertIn("| Sicherheit · Technik | 0/0 | – | 0 | 0 | 0 | 1 |", report)
        self.assertIn("| Fachurteil | 0/0 | – | 0 | 0 | 1 | 0 |", report)
        self.assertIn("| – | N/A | nicht zugeordnet", report)
        self.assertNotIn("Zusatzprüfungen", report)

    def test_markdown_does_not_change_evidence(self):
        folder = self.base / "run"
        folder.mkdir(mode=0o700)
        digest = local.save(folder / "receipt.json", dict(files={}))
        summary = dict(mode="quick", commit="abc", missing=[])
        details = dict(cases=[], fields={}, automatic={}, manual={})
        for _ in range(2):
            local.save_markdown(summary, details, dict(run=str(folder)), {})
        run.checked_receipt(folder, digest)
        (output,) = (self.base / "reports").glob("*.md")
        output.write_text("changed")
        with self.assertRaises(ValueError):
            local.save_markdown(summary, details, dict(run=str(folder)), {})
        self.assertEqual(output.read_text(), "changed")

    def test_historical_measurement_requires_matching_sheet_and_receipt(self):
        old, current = "a" * 40, "b" * 40
        cases, sheet = run.inventory()
        results = dict.fromkeys(run.wanted_for("quick", cases), "pass")
        receipt = dict(commit=old, run="test", mode="quick", sheet=sheet, results=results, files={}, changes={})
        folder = self.base / "run"
        folder.mkdir(mode=0o700)
        path = folder / "receipt.json"
        digest = local.save(path, receipt)
        args = ["run.py", "report", str(folder), "--summary", "--observations", "--commit", old, "--receipt", digest]
        with (
            patch("sys.argv", args),
            patch.object(run, "git_output", return_value=current.encode()),
            patch.object(run, "pin") as pin,
            patch.object(run, "inventory", return_value=(cases, sheet)) as inventory,
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(run.main(), 0)
            pin.assert_called_once_with(current)
            data = json.loads(out.getvalue())
            self.assertEqual((data["commit"], data["observations"]["reporter"]), (old, current))
            inventory.return_value = (cases, "different")
            with self.assertRaises(ValueError):
                run.main()
            inventory.return_value = (cases, sheet)
            path.write_text("{}")
            with self.assertRaises(ValueError):
                run.main()

    def test_manual_report(self):
        os.environ.update(RUN="out", RECEIPT="abc", PIN="pin", PREVIOUS="old", PREVIOUS_RECEIPT="def")
        current, previous = local.select(False)
        self.assertEqual((current["receipt"], previous["receipt"]), ("abc", "def"))

    def test_reject_context_change(self):
        record = dict(mode="benchmark", sheet="same", context={"model": "a"}, results={})
        with self.assertRaises(ValueError):
            run.differences(record, dict(record, context={"model": "b"}))

    def test_tampering(self):
        path = self.base / "receipt.json"
        expected = local.save(path, {"files": {}})
        run.checked_receipt(self.base, expected)
        path.write_text(json.dumps({"files": {}, "other": 1}))
        with self.assertRaises(ValueError):
            run.checked_receipt(self.base, expected)

    def test_cache_copies_only_verified_encoding(self):
        cache = self.base / "source"
        cache.mkdir()
        (cache / "other").write_bytes(b"other")
        token = cache / local.ENCODING_FILE
        token.write_bytes(b"fixture")
        with (
            patch.dict(os.environ, TIKTOKEN_CACHE_DIR=str(cache)),
            patch.object(local, "ENCODING_HASH", local.sha(token)),
        ):
            target = Path(local.tokenizer_cache(self.base))
            self.assertEqual(list(target.iterdir()), [target / local.ENCODING_FILE])
            self.assertEqual((target / local.ENCODING_FILE).read_bytes(), b"fixture")

    def test_invalid_cache_fails_closed(self):
        (self.base / local.ENCODING_FILE).write_bytes(b"bad")
        with patch.dict(os.environ, DATA_GYM_CACHE_DIR=str(self.base)), patch.object(local, "ENCODING_HASH", "invalid"):
            with self.assertRaisesRegex(ValueError, "cl100k_base"):
                local.tokenizer_cache(self.base)
        self.assertFalse((self.base / "tiktoken").exists())

    def test_tokenizer_failure_precedes_server(self):
        with self.mock_environment() as start, patch.object(local, "command", side_effect=ValueError) as probe:
            with self.assertRaises(ValueError):
                with local.isolated(self.base):
                    self.fail("missing tokenizer admitted")
            self.assertIn(local.ENCODING_PROBE, probe.call_args.args[0])
            self.assertIn("TIKTOKEN_CACHE_DIR", probe.call_args.kwargs["env"])
            start.assert_not_called()

    @contextlib.contextmanager
    def mock_environment(self):
        os.environ.update(PATH="/usr/bin", OLLAMA_MODELS=str(self.base), EXAMPLE_PRIVATE="private")
        with (
            patch.object(local.sys, "platform", "darwin"),
            patch.object(local.sys, "version_info", (3, 14)),
            patch.object(Path, "is_file", return_value=True),
            patch.object(
                local.shutil,
                "disk_usage",
                return_value=local.shutil.disk_usage(self.base)._replace(free=local.MIN_FREE),
            ),
            patch.object(local.shutil, "which", return_value="/ollama"),
            patch.object(local.importlib.metadata, "version"),
            patch.object(local, "api"),
            patch.object(local.subprocess, "Popen") as start,
            patch.object(local, "tokenizer_cache", return_value="cache"),
        ):
            yield start

    def test_topology(self):
        config = field11.load_unique(field11.COMPOSE.read_text())
        self.assertEqual(field11.verify(config), 8)
        for key, value in {
            "privileged": True,
            "cap_add": ["SYS_ADMIN"],
            "cap_drop": [],
            "volumes": ["/var/run/docker.sock:/var/run/docker.sock"],
            "ports": ["8080:80"],
            "networks": ["niles_network", "gateway-vikunja"],
            "deploy": {},
            "network_mode": "host",
            "security_opt": [],
        }.items():
            with self.subTest(key=key), patch.dict(config["services"]["niles_core"], {key: value}):
                with self.assertRaisesRegex(ValueError, "services/niles_core"):
                    field11.verify(config)
        config["services"]["extra"] = {}
        with self.assertRaisesRegex(ValueError, "services/extra"):
            field11.verify(config)

    def test_probe_requires_policy_denial(self):
        for error in (PermissionError, ConnectionRefusedError):
            with (
                patch.object(local.socket, "create_connection", side_effect=error) as connect,
                patch.object(local.sys, "argv", ["probe"]),
            ):
                if error is PermissionError:
                    exec(local.PROBE, {})  # noqa: S102 - fixed local probe
                    self.assertEqual([c.args[0][1] for c in connect.call_args_list], [11434, 5432])
                else:
                    with self.assertRaises(ConnectionRefusedError):
                        exec(local.PROBE, {})  # noqa: S102 - fixed local probe

    def test_capacity_before_server(self):
        with self.mock_environment() as start:
            local.shutil.disk_usage.return_value = local.shutil.disk_usage.return_value._replace(
                free=local.MIN_FREE - 1
            )
            with self.assertRaisesRegex(ValueError, "2 GiB"), local.isolated(self.base):
                self.fail("disk guard bypassed")
            start.assert_not_called()

    def test_server_probe_precedes_launch(self):
        with self.mock_environment() as start, patch.object(local, "command", side_effect=[None, ValueError]) as probe:
            with self.assertRaises(ValueError), local.isolated(self.base):
                self.fail("unverified server profile")
            self.assertIn(local.SERVER_PROFILE, probe.call_args.args[0])
            self.assertNotIn("localhost:*", local.sandbox(21434)[-1])
            for port in (11434, 5432):
                self.assertIn(f'(deny network-outbound (remote tcp "localhost:{port}"))', local.SERVER_PROFILE)
            start.assert_not_called()

    def test_failed_probe_stops_owned_process(self):
        with self.mock_environment() as start, patch.object(local, "command", side_effect=[None, None, ValueError]):
            start.return_value.poll.return_value = None
            with self.assertRaises(ValueError):
                with local.isolated(self.base):
                    self.fail("failed probe admitted")
            self.assertNotIn("EXAMPLE_PRIVATE", start.call_args.kwargs["env"])
            start.return_value.terminate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
