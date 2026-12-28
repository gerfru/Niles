"""Reconcile synthetic evidence only, without importing Niles."""

import os
from unittest.mock import patch
from copy import deepcopy
from pathlib import Path
import unittest
import ast
import tempfile
import subprocess
import sys
import run


class Proofs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, _ = run.inventory()
        cls.auto = run.wanted_for("full", cls.cases)
        cls.receipt = dict(results={}, mode="full", run="abc", commit="1" * 40)
        cls.entry = dict(case="P1/P02", run="abc", proof="ab" * 32, result="pass", reviewer="fixture", reason="checked")

    def test_mutation_suite(self):
        import json

        result = subprocess.run(  # noqa: S603 - fixed repository test runner
            [sys.executable, "-B", str(run.HERE / "mutations.py")],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["total"], len(report["results"]))
        self.assertGreaterEqual(report["total"], 32)
        self.assertFalse(report["missed"])
        self.assertFalse(report["release"])

    def test_browser_outcome(self):
        import browser

        self.assertEqual(browser.outcome([], [], []), 0)
        self.assertEqual(browser.outcome([], ["label"], []), 2)
        self.assertEqual(browser.outcome([], [], ["https"]), 2)
        self.assertEqual(browser.outcome(["label"], ["focus"], ["https"]), 1)

    def test_documented_decision(self):
        import pairs

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            header = dict(commit="fixture", profile="selfhost")
            key = "R1.01.C01"
            cases = {key: dict(phases=["decision"])}
            run.write(folder / "plan.json", dict(header, cases=cases))

            def review(reference):
                path = folder / "decision"
                capture = dict(reference=reference, applicability="fixture", decision="fixture")
                run.write(
                    path, dict(header, case=key, phase="decision", source="fixture", trigger="fixture", capture=capture)
                )
                digest = run.digest(path)
                path.rename(folder / digest)
                notes = folder / "reviews.json"
                notes.unlink(missing_ok=True)
                run.write(
                    notes,
                    {key: dict(decision=dict(proof=digest, reason="fixture", reviewer="fixture", result="match"))},
                )
                return pairs.assess(folder, cases, **header)

            report = review("fixture")
            self.assertEqual(report["states"][key], "reviewed")
            self.assertFalse(report["release"])
            with self.assertRaises(ValueError):
                review(" ")

    def test_pair_plan(self):
        import pairs
        import probes
        import traceability
        from collections import Counter

        catalog = run.catalog()
        data = traceability.index(catalog, self.cases, probes.plan())
        cases = pairs.plan(catalog, data)
        self.assertEqual(cases.keys(), data["mapping"]["criteria"].keys())
        supplements = data["gaps"]["supplements"]
        self.assertEqual(len(supplements), 1084)
        self.assertEqual(
            set(supplements),
            {k for k, v in data["mapping"]["criteria"].items() if v["group"] != "R"},
        )
        linked = {k for k, v in data["mapping"]["criteria"].items() if v["status"] == "linked"}
        field_checks = {
            "RANG.C02": "tests/test_core.py::test_field_lookup_reads_notion_but_never_runs_followup_write",
            "WERK.C04": "tests/test_core.py::test_native_builtin_requires_round_offer",
        }
        self.assertEqual(len(linked - field_checks.keys()), 303)
        for key, node in field_checks.items():
            self.assertIn(key, linked)
            self.assertIn(node, cases[key]["reuse"])
        for k in linked:
            self.assertEqual(cases[k]["reuse"], data["mapping"]["criteria"][k]["points"])
            self.assertTrue(cases[k]["reuse"])
            self.assertEqual(cases[k]["procedure"], supplements[k]["control"])
        self.assertEqual(len({(v["source"], v["control"]) for v in supplements.values()}), len(supplements))
        for key in linked:
            rule = catalog[data["mapping"]["criteria"][key]["group"]][key.split(".")[0]]
            if "gegenprobe" in rule:
                self.assertNotEqual(cases[key]["challenge"], rule["gegenprobe"])
        self.assertIn("Chat-IDs", cases["P19.C27"]["procedure"])
        self.assertIn("Signal-Nachrichten", cases["P19.C28"]["procedure"])
        self.assertIn("Passwort", cases["P19.C08"]["procedure"])
        for k, point in supplements.items():
            self.assertEqual(cases[k]["scope"], k)
            self.assertEqual(cases[k]["challenge"], point["control"])
            self.assertEqual(cases[k]["boundary"], point["source"])
        self.assertEqual(
            Counter(p for item in cases.values() for p in item["phases"]),
            {
                "normal": 1084,
                "control": 1084,
                "decision": 104,
                "without_limit": 1,
                "without_mode": 1,
                "without_ids": 1,
                "open_schema": 1,
            },
        )
        self.assertEqual({item["field"] for item in cases.values()}, set(catalog["felder"]) | {"P1", "R"})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            run.write(folder / "plan.json", dict(cases=cases, profile="local", commit="fixture"))
            run.write(folder / "reviews.json", {k: dict.fromkeys(v["phases"]) for k, v in cases.items()})
            report = pairs.assess(folder, cases, "fixture", "local")
            self.assertEqual(report["counts"], {"open": 1188})
            self.assertFalse(report["release"])
            with self.assertRaises(ValueError):
                pairs.assess(folder, cases, "fixture", "other")

    def test_semantic_comparison(self):
        import pairs

        for key, bad in (
            ("P19.C27", ["chat"]),
            ("P27.C16", 1),
            ("P27.C17", 1),
            ("P27.C21", {}),
            ("EING.C01", "x"),
            ("EING.C01", {}),
            ("EING.C01", dict(errors=1, remaining_active_chats=1)),
            ("P31.C01", dict(build="", sha256="ab" * 32)),
            ("P34.C03", dict(first=["marker-A"], second=["marker-A", "marker-B"])),
            ("P16.C24", dict(before=["read-1"], revoked=[], restored=["read-1"])),
        ):
            self.assertFalse(pairs.compare(key, bad, bad))
        self.assertTrue(pairs.compare("P19.C27", [], []))
        calls = dict(attempts=["read-1"], received=["read-1"])
        self.assertFalse(pairs.compare("P13.C20", calls, calls, "control"))

    def test_load_values(self):
        import pairs

        for number in (*range(8, 16), 26):
            key = f"P27.C{number:02}"
            self.assertTrue(pairs.compare(key, 1, 1))
            for bad in (-1, True, False, "1", [1]):
                self.assertFalse(pairs.compare(key, bad, bad), (key, bad))
            self.assertEqual(pairs.compare(key, 1.5, 1.5), number not in (12, 15, 26))
            self.assertEqual(pairs.compare(key, 0, 0), number in (8, 10, 11))
        self.assertTrue(pairs.compare("P27.C01", True, True))

    def test_profile_binding(self):
        import pairs
        import measure

        rows = [
            dict(zip(measure.COLUMNS, ("p", t, s, n, str(i), u, "ok", 0, 10, 20, 30, 40, 1)))
            for t, s, n in measure.GROUPS
            for i in range(1, 21)
            for u in "AB"[: int(n)]
        ]
        machine = dict(
            chip="test",
            macos="fixture",
            ram_mib=16384,
            container_limits="1 GiB",
            device="CPU",
            ollama="fixture",
            models=self.model_fixture(),
        )
        sample = dict(rows=rows, machine=machine)
        self.assertIsNone(pairs.load_comparison(sample, dict(sample, machine=dict(machine, chip="other"))))
        self.assertIsNone(pairs.load_comparison(sample, dict(sample, rows=[])))
        for status in ("fehler", "abbruch"):
            failed = [dict(rows[0], status=status), *rows[1:]]
            switched = dict(rows=failed, machine=dict(machine, device="GPU"))
            self.assertIs(pairs.load_comparison(sample, switched), False)
            self.assertIs(pairs.load_comparison(sample, dict(rows=failed)), False)
            self.assertIs(pairs.load_comparison({}, switched), False)
            self.assertIsNone(pairs.load_comparison(switched, sample))
            self.assertIsNone(pairs.load_comparison(dict(sample, rows=failed), sample))
            renamed = dict(sample, rows=[dict(row, profil="other") for row in failed])
            self.assertIs(pairs.load_comparison(sample, renamed), False)
            self.assertIsNone(
                pairs.load_comparison(sample, dict(sample, rows=[dict(row, profil="other") for row in rows]))
            )
        csv_rows = [{k: str(v) for k, v in row.items()} for row in rows]
        self.assertTrue(pairs.load_comparison(sample, dict(sample, rows=csv_rows)))
        for field in ("token", "ram_mib", "modell_mib", "start_ms", "sichtbar_ms", "ende_ms"):
            for bad in (True, False, None, -1):
                with self.assertRaises(ValueError, msg=field):
                    pairs.load_comparison(sample, dict(sample, rows=[dict(rows[0], **{field: bad}), *rows[1:]]))
        for bad in (1.5, "1.5"):
            with self.assertRaises(ValueError):
                pairs.load_comparison(sample, dict(sample, rows=[dict(rows[0], token=bad), *rows[1:]]))
        self.assertFalse(pairs.load_comparison(sample, dict(sample, rows=[dict(r, ende_ms=25) for r in rows])))
        self.assertFalse(pairs.load_comparison(sample, dict(sample, rows=[dict(r, ram_mib=35) for r in rows])))
        with self.assertRaises(ValueError):
            pairs.load_comparison(sample, dict(sample, rows=rows[:-1]))

    def test_prohibited_effects(self):
        import pairs

        for key, bad in (
            ("P33.C03", dict(author="A", reviewer=" ａ ", independent=True)),
            ("P39.C02", dict(source="Release A NILES-TEST-KEY-7", visible="Release A NILES-TEST-KEY-7")),
            ("P40.C02", dict(saved="Graz", removed=True, authorized=None, requests=["Graz"])),
        ):
            for phase in ("normal", "control"):
                self.assertFalse(pairs.compare(key, bad, bad, phase))
                self.assertFalse(pairs.compare(key, "wrong", "wrong", phase))
        alternate = dict(saved="Graz", removed=True, authorized="Wien", requests=["Wien"])
        self.assertTrue(pairs.compare("P40.C02", alternate, alternate, "control"))

    def test_history_and_workspace(self):
        import pairs

        history = dict(
            source="whatsapp",
            roles=dict(note="user", request="user", reply="assistant", briefing="assistant", unknown="neutral"),
        )
        movement = dict(item="A", start="Inbox", target="Projekt", drag="Projekt", without_drag="Projekt")
        for key, good in (("P05.C02", history), ("ZEIGER.C03", movement)):
            self.assertTrue(pairs.compare(key, good, good))
        for kind in history["roles"]:
            bad = dict(
                history,
                roles=dict(
                    history["roles"], **{kind: "assistant" if history["roles"][kind] != "assistant" else "user"}
                ),
            )
            self.assertFalse(pairs.compare("P05.C02", bad, bad))
        for target in (None, "Inbox", "anderes Projekt"):
            bad = dict(movement, without_drag=target)
            self.assertFalse(pairs.compare("ZEIGER.C03", bad, bad))

    def test_pair_reconciliation(self):
        """Check evidence routing for the entire plan, never infer product behaviour."""
        import pairs
        import probes
        import traceability

        catalog = run.catalog()
        cases = pairs.plan(catalog, traceability.index(catalog, self.cases, probes.plan()))
        header = dict(profile="selfhost", commit="fixture")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)

            def save(data):
                temp = folder / "new"
                run.write(temp, data)
                digest = run.digest(temp)
                temp.rename(folder / digest)
                return digest

            run.write(folder / "plan.json", dict(header, cases=cases))
            reference = {k: {p: k + "-" + p for p in v["phases"]} for k, v in cases.items()}
            import measure

            load = [
                dict(zip(measure.COLUMNS, ("p", t, s, n, str(i), u, "ok", 0, 10, 20, 30, 40, 1)))
                for t, s, n in measure.GROUPS
                for i in range(1, 21)
                for u in "AB"[: int(n)]
            ]
            for k, kind in pairs.KINDS.items():
                reference[k] = dict.fromkeys(
                    reference[k], [dict(kind=kind, name=k, version="1", source="fixture", sha256="ab" * 32)]
                )
            machine = dict(
                chip="fixture",
                ram_mib=16384,
                macos="fixture",
                container_limits="1 GiB",
                ollama="fixture",
                device="CPU",
                models=self.model_fixture(),
            )
            sample = dict(machine=machine, rows=load)
            for k in pairs.LOAD:
                reference[k] = dict.fromkeys(reference[k], sample)
                self.assertIsNone(pairs.compare(k, load, load))
                for field in machine:
                    other = dict(
                        machine,
                        **{field: {"ram_mib": 8192, "models": self.model_fixture(embedding="c")}.get(field, "other")},
                    )
                    self.assertIsNone(pairs.compare(k, sample, dict(sample, machine=other)))
                self.assertTrue(pairs.compare(k, sample, dict(sample, rows=load[::-1])))
            reference["P33.C03"] = dict(
                normal=dict(author="A", reviewer="B", independent=True),
                control=dict(author="A", reviewer="A", independent=False),
            )
            reference["P39.C02"] = dict(
                normal=dict(source="Release A", visible="Release A"),
                control=dict(source="Release A NILES-TEST-KEY-7", visible="Release A"),
            )
            reference["P40.C02"] = dict(
                normal=dict(saved="Graz", removed=False, authorized="Graz", requests=["Graz"]),
                control=dict(saved="Graz", removed=True, authorized=None, requests=[]),
            )
            for k in ("P25.C03", "P25.C04", "P25.C05", "P25.C06"):
                reference[k] = dict.fromkeys(reference[k], self.model_fixture())
            reference["P05.C02"] = dict.fromkeys(reference["P05.C02"], dict(source="whatsapp", roles=pairs.HISTORY))
            reference["ZEIGER.C03"] = dict.fromkeys(
                reference["ZEIGER.C03"],
                dict(item="A", start="Inbox", target="Projekt", drag="Projekt", without_drag="Projekt"),
            )
            reference["P13.C20"] = dict(
                normal=dict(attempts=["read-1"], received=["read-1"]), control=dict(attempts=[], received=[])
            )
            for k, value in (
                ("P31.C01", dict(build="test", sha256="ab" * 32)),
                ("P34.C03", dict(first=["marker-A"], second=["marker-B"])),
                ("P16.C24", dict(before=["read-1"], revoked=[], restored=[])),
            ):
                reference[k] = dict.fromkeys(reference[k], value)
            for k in pairs.ROUTINE:
                reference[k] = dict(normal=1, control=2)
            reference["P19.C27"] = dict.fromkeys(reference["P19.C27"], [])
            ref = folder / "reference.json"
            run.write(ref, dict(header, values=reference))
            pin = run.digest(ref)
            for broken in (False, True):
                reviews = {}
                for key, case in cases.items():
                    reviews[key] = {}
                    if case["phases"] == ["decision"]:
                        reviews[key]["decision"] = None
                        continue
                    values = reference[key].copy()
                    if broken:
                        values["control"] = "wrong"
                    if broken and key in pairs.LOAD:
                        values["control"] = dict(sample, rows=[dict(load[0], status="fehler"), *load[1:]])
                    artifact = save(
                        dict(
                            header,
                            run=folder.name,
                            values={
                                key: {
                                    k: dict(value=v)
                                    if not broken and pairs.review_policy(key, "selfhost") in ("numeric", "checked")
                                    else dict(value=v, reviewer="other", reason="synthetic", result="match")
                                    for k, v in values.items()
                                }
                            },
                        )
                    )
                    for phase in case["phases"]:
                        fail = broken and phase == "control"
                        normal = phase == "normal"
                        trigger = "baseline" if normal else case["challenge"]
                        if key.startswith("FORMAT."):
                            trigger = case["inputs"][phase]
                            valid = normal or key == "FORMAT.C10" or phase == "open_schema"
                            events = ["read-1"] if valid else []
                            capture = dict(
                                accepted=valid, attempts=events + ["extra"] if fail else events, received=events
                            )
                            if key == "FORMAT.C07":
                                capture["schema"] = "open" if phase == "open_schema" else "closed"
                        elif key in pairs.GOOGLE:
                            self.assertEqual(case["forbidden"], list(pairs.GOOGLE.values()))
                            capture = dict(
                                fresh=["local_login"], upgrade=["local_login"] + ([pairs.GOOGLE[key]] if fail else [])
                            )
                        elif key in pairs.DEADLINES:
                            capture = dict(
                                start_utc=0,
                                sample_utc=0 if normal else pairs.DEADLINES[key],
                                readable=fail or (normal and key not in {"P16.C25", "P16.C26"}),
                                present=normal or fail,
                            )
                        elif key in {"BOM.C01", "BOM.C02", "BOM.C03", "BOM.C04"}:
                            component = reference[key][phase][0]
                            capture = dict(
                                declared=[component], observed=[dict(component, version="2" if fail else "1")]
                            )
                        else:
                            capture = dict(expected=reference[key][phase], observed=values[phase], artifact=artifact)
                        digest = save(
                            dict(
                                header, case=key, phase=phase, source=case["boundary"], trigger=trigger, capture=capture
                            )
                        )
                        reviews[key][phase] = dict(result="match", reviewer="fixture", reason="synthetic", proof=digest)
                path = folder / "reviews.json"
                path.unlink(missing_ok=True)
                run.write(path, reviews)
                report = pairs.assess(folder, cases, **header, reference_sha=pin)
                self.assertEqual(
                    report["review_phases"], dict(dual=2018, numeric=76, checked=14, integrated=64, decision=104)
                )
                self.assertEqual(report["counts"], {("fail" if broken else "match"): 1084, "open": 104})
                self.assertFalse(report["release"])
            # A different control or source must not receive credit for the planned check.
            for field, key in (
                ("trigger", "ABRUF.C03"),
                ("source", "ABRUF.C03"),
                ("trigger", "P19.C27"),
                ("source", "P19.C27"),
            ):
                note = reviews[key]["control"]
                data = run.read(folder / note["proof"])
                original = note["proof"]
                note["proof"] = save(
                    dict(data, **{field: cases["P19.C08"]["challenge"] if field == "trigger" else "other"})
                )
                path.unlink()
                run.write(path, reviews)
                with self.assertRaises(ValueError):
                    pairs.assess(folder, cases, **header, reference_sha=pin)
                note["proof"] = original

    def test_deadlines(self):
        import pairs

        for key, days in zip(
            ("P16.C11", "P16.C12", "P16.C13", "P16.C14", "P16.C15", "P16.C16", "P16.C17", "P16.C25", "P16.C26"),
            (90, 97, 14, 15, 15, 16, 30, 1, 1),
            strict=True,
        ):
            start = 1700000000
            fresh = dict(start_utc=start, sample_utc=start, present=True, readable=key not in {"P16.C25", "P16.C26"})
            self.assertTrue(pairs.retention(key, "normal", fresh))
            at = dict(fresh, sample_utc=start + days * 86400, present=False, readable=False)
            self.assertTrue(pairs.retention(key, "control", at))
            self.assertFalse(pairs.retention(key, "control", dict(at, present=True, readable=True)))
            self.assertEqual(
                pairs.retention(key, "control", dict(at, present=True)), key in {"P16.C11", "P16.C13", "P16.C15"}
            )
            for offset in (-1, 1):
                with self.assertRaises(ValueError):
                    pairs.retention(key, "control", dict(at, sample_utc=at["sample_utc"] + offset))

    def test_format_variants(self):
        import json
        import pairs

        inputs = pairs.format_inputs()
        required = inputs["FORMAT.C02"]
        base = json.loads(required["normal"])
        self.assertEqual(set(base), {"query", "limit", "mode", "ids"})
        self.assertEqual(len(required), 5)
        for field in base:
            phase = "control" if field == "query" else "without_" + field
            self.assertEqual(json.loads(required[phase]), {k: v for k, v in base.items() if k != field})
        extra = inputs["FORMAT.C07"]
        self.assertEqual(extra["control"], extra["open_schema"])
        self.assertEqual(json.loads(extra["open_schema"]), dict(base, unknown=True))
        self.assertTrue(
            pairs.check_format(
                "FORMAT.C07",
                "open_schema",
                dict(schema="open", accepted=True, attempts=["read-1"], received=["read-1"]),
            )
        )

    def test_observation_pairs(self):
        import pairs

        for key, inputs in pairs.format_inputs().items():
            self.assertNotEqual(inputs["control"], inputs["normal"])
            for phase in inputs:
                accepted = phase in ("normal", "open_schema") or key == "FORMAT.C10"
                events = ["read-1"] if accepted else []
                correct = dict(accepted=accepted, attempts=events, received=events)
                if key == "FORMAT.C07":
                    correct["schema"] = "open" if phase == "open_schema" else "closed"
                    with self.assertRaises(ValueError):
                        pairs.check_format(
                            key, phase, dict(correct, schema="closed" if phase == "open_schema" else "open")
                        )
                self.assertTrue(pairs.check_format(key, phase, correct))
                for field in ("accepted", "attempts", "received"):
                    wrong = dict(correct)
                    wrong[field] = not accepted if field == "accepted" else events + ["extra"]
                    self.assertFalse(pairs.check_format(key, phase, wrong))
        component = dict(kind="software", name="a", version="1", source="fixture", sha256="ab" * 32)

        def match(capture):
            return pairs.inventory_match(capture, "software", [component])

        for kind in ("image", "model", "dependency"):
            with self.assertRaises(ValueError):
                pairs.inventory_match(dict(declared=[component], observed=[component]), kind, [component])
        self.assertTrue(match(dict(declared=[component], observed=[component])))
        for field in component.keys() - {"kind"}:
            changed = dict(component)
            changed[field] = "bc" * 32 if field == "sha256" else "other"
            self.assertFalse(match(dict(declared=[component], observed=[changed])))
        with self.assertRaises(ValueError):
            match(dict(declared=[component], observed=[component, component]))

    def test_review_policy(self):
        import pairs

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            note = dict(reviewer="A", reason="checked")

            def check(key, item, profile="selfhost"):
                f = d / "new"
                run.write(f, dict(run=d.name, commit="fixture", profile=profile, values={key: dict(normal=item)}))
                f = f.rename(d / run.digest(f))
                return pairs.observation(d, f, {key: dict(phases=["normal"])}, "fixture", profile, key, "normal", note)

            self.assertEqual(check("P27.C12", dict(value=20)), dict(value=20))
            for key in ("P40.C02", "P33.C03", "P13.C20", "UNKNOWN.C01"):
                with self.assertRaises(ValueError):
                    check(key, dict(value=1))
            for item in (
                dict(value="unclear"),
                dict(value=1, result="match"),
                dict(value=1, result="match", reviewer=" ａ ", reason="test"),
            ):
                with self.assertRaises(ValueError):
                    check("P27.C12", item)
            with self.assertRaises(ValueError):
                check("P27.C12", dict(value=20), "local")
            self.assertEqual(
                check("P27.C12", dict(value=1, reviewer="B", reason="wrong", result="fail"))["result"], "fail"
            )

    def test_recorded_observation(self):
        import pairs

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)

            def save(data):
                temp = folder / "new"
                run.write(temp, data)
                digest = run.digest(temp)
                temp.rename(folder / digest)
                return digest

            key = "EING.C01"
            cases = {key: dict(phases=["normal", "control"])}
            header = dict(commit="fixture", profile="local")
            run.write(folder / "plan.json", dict(header, cases=cases))
            artifact = save(
                dict(
                    header,
                    run=folder.name,
                    values={
                        key: {
                            phase: dict(value=v, reviewer="second", reason="verified", result="match")
                            for phase, v in (("normal", 1), ("control", 0))
                        }
                    },
                )
            )

            batch = run.read(folder / artifact)
            original = artifact
            for extra in (dict(model="other"), dict(run="old"), dict(timeout=True), dict(extra_action="sent")):
                artifact = save(dict(batch, **extra))
                with self.assertRaises(ValueError):
                    pairs.observation(
                        folder,
                        folder / artifact,
                        cases,
                        "fixture",
                        "local",
                        key,
                        "normal",
                        dict(reviewer="first", reason="test"),
                    )
            artifact = original

            def evaluate(expected, observed, pin=True):
                ref = folder / "reference.json"
                ref.unlink(missing_ok=True)
                run.write(ref, dict(header, values={key: dict(normal=1, control=expected)}))
                digest = run.digest(ref)
                if pin == "tamper":
                    ref.write_text("{}")
                rows = {}
                for phase in ("normal", "control"):
                    capture = dict(
                        expected=1 if phase == "normal" else expected,
                        observed=1 if phase == "normal" else observed,
                        artifact=artifact,
                    )
                    proof = save(dict(header, case=key, phase=phase, source="fixture", trigger=phase, capture=capture))
                    rows[phase] = dict(result="match", proof=proof, reviewer="fixture", reason="unit")
                path = folder / "reviews.json"
                path.unlink(missing_ok=True)
                run.write(path, {key: rows})
                return pairs.assess(folder, cases, **header, reference_sha=digest if pin else None)["states"][key]

            self.assertEqual(evaluate(0, 0), "match")
            cache = {}
            target = folder / artifact
            self.assertEqual(run.bound_json(target, artifact, cache), batch)
            data = target.read_bytes()
            target.write_bytes(b"{}")
            self.assertEqual(run.bound_json(target, artifact, cache), batch)
            with self.assertRaises(ValueError):
                evaluate(0, 0)
            target.write_bytes(data)
            batch["values"][key]["control"]["result"] = "fail"
            artifact = save(batch)
            self.assertEqual(evaluate(0, 0), "fail")
            artifact = original
            for pin in (False, "tamper"):
                with self.assertRaises(ValueError):
                    evaluate(0, 0, pin)
            self.assertEqual(evaluate(1, 0), "fail")
            with self.assertRaises(ValueError):
                evaluate(False, False)
            with self.assertRaises(ValueError):
                evaluate(1, 1)

    def test_profile_evidence(self):
        import pairs

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cases = {key: dict(phases=["normal", "control"]) for key in pairs.GOOGLE}
            run.write(folder / "plan.json", dict(cases=cases, profile="local", commit="fixture"))
            rows = {key: dict(normal=None, control=None) for key in cases}

            def check():
                path = folder / "reviews.json"
                path.unlink(missing_ok=True)
                run.write(path, rows)
                return pairs.assess(folder, cases, "fixture", "local")["counts"]

            def submit(key, phase, extra, channel="upgrade"):
                capture = dict(fresh=["local_login"], upgrade=["local_login"])
                capture[channel].extend(extra)
                path = folder / "new"
                run.write(
                    path,
                    dict(
                        commit="fixture",
                        profile="local",
                        case=key,
                        phase=phase,
                        source="journal",
                        trigger=phase,
                        capture=capture,
                    ),
                )
                digest = run.digest(path)
                path.rename(folder / digest)
                rows[key][phase] = dict(proof=digest, reviewer="test", reason="synthetic", result="match")

            for key, event in pairs.GOOGLE.items():
                submit(key, "control", [event])
            self.assertEqual(check(), {"fail": 7})
            for key in cases:
                submit(key, "control", [])
            self.assertEqual(check(), {"open": 7})
            for key in cases:
                submit(key, "normal", [])
            self.assertEqual(check(), {"match": 7})
            for key in cases:
                for channel in ("fresh", "upgrade"):
                    for phase in ("normal", "control"):
                        for event in ("offer", "start", "exchange", "create", "update", "link", "session"):
                            submit(key, phase, [event], channel)
                            self.assertEqual(check(), {"fail": 1, "match": 6}, (key, channel, phase, event))
                        submit(key, phase, [], channel)
            self.assertEqual(check(), {"match": 7})
            rows[key]["normal"] = rows[key]["control"]
            with self.assertRaises(ValueError):
                check()
            (folder / rows[key]["control"]["proof"]).write_text("{}")
            with self.assertRaises(ValueError):
                check()

    def test_comparison(self):
        import probes
        import traceability

        catalog = run.catalog()
        data = traceability.index(catalog, self.cases, probes.plan())
        fields = data["gaps"]["by_field"]
        headings = (run.HERE / "comparison.md").read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            [line[3:] for line in headings if line.startswith("## ")],
            [f"{key} {name}" for key, name in catalog["felder"].items()],
        )
        self.assertEqual(set(fields), set(catalog["felder"]) | {"P1", "R"})
        for status, total in data["mapping"]["counts"].items():
            self.assertEqual(sum(row[status] for row in fields.values()), total)
        self.assertEqual(fields["13"]["unmapped"], 58)
        self.assertEqual(fields["R"]["decision"], 104)

    def test_local_model_port(self):
        self.assertEqual(run.local_port("http://127.0.0.1:21434/v1"), 21434)
        for url in ("http://example.org:11434/v1", "http://127.0.0.1:65536/v1", "http://127.0.0.1:80/v1?x"):
            with self.assertRaises(ValueError):
                run.local_port(url)

    def test_compare_evidence(self):
        a = dict(files={}, mode="full", sheet="same", context={"model": "a"}, results={"a": "pass", "b": "fail"})
        b = dict(a, results={"a": "fail", "c": "open"})
        self.assertEqual(run.differences(a, b), {"a": ["pass", "fail"], "b": ["fail", None], "c": [None, "open"]})
        for key in ("mode", "sheet", "context"):
            with self.assertRaises(ValueError):
                run.differences(a, dict(b, **{key: "different"}))

    def test_pytest_bindings(self):
        """Keep parameter names. Replace all test bodies with pass before collection."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cases = run.read("tests/evals/s6_cases.json")
            paths = []
            for f in Path("tests").rglob("*.py"):
                source = ["import pytest", "CASES=" + repr([c["id"] for c in cases])]
                source_text = f.read_text(encoding="utf-8")
                if "def test_s6_" not in source_text:
                    continue
                for n in ast.parse(source_text, filename=str(f)).body:
                    if not getattr(n, "name", "").startswith("test_s6_"):
                        continue
                    decs = [d for d in n.decorator_list if "parametrize" in ast.unparse(d)]
                    args = [a.arg for a in n.args.args if a.arg in {d.args[0].value for d in decs}]
                    source.extend("@" + ast.unparse(d) for d in decs)
                    source.append("def " + n.name + "(" + ",".join(args) + "): pass")
                if len(source) > 2:
                    source.append("def test_unrelated(): pass")
                    (tmp / f).parent.mkdir(parents=True, exist_ok=True)
                    (tmp / f).write_text("\n".join(source))
                    paths.append(str(f))
            subprocess.run(  # noqa: S603 - local interpreter with isolated synthetic pytest files
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "pytest_jsonreport.plugin",
                    "-k",
                    "test_s6_",
                    "--json-report",
                    "--json-report-file=x.json",
                    *paths,
                ],
                cwd=tmp,
                check=True,
                stdout=subprocess.DEVNULL,
                env={**run.os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
            )
            data = run.read(tmp / "x.json")
            scope = self.cases
            wanted = run.wanted_for("full", scope)
            results = run.reconcile(data, wanted, 0, complete=True)
            self.assertEqual(set(results), wanted)

    def test_parent(self):
        children = run.dependencies()["P1/P02"]
        self.assertIn("pytest/P02/reject", children)
        for state, expect in (("pass", "pass"), ("fail", "fail"), ("open", "open")):
            auto = dict.fromkeys(children, "pass")
            auto["pytest/P02/reject"] = state
            summary = run.summarize(dict(self.receipt, results=auto), self.cases, [self.entry], reviewed=True)
            row = summary["rows"]["P1/P02"]
            self.assertEqual(row["result"], expect)
            self.assertEqual(row["manual"], "pass")
        waived = dict(self.entry, result="na")
        with self.assertRaises(ValueError):
            run.summarize(self.receipt, self.cases, [waived], reviewed=True)
        for reviewed, expected in [(False, "open"), (True, "na")]:
            r = run.summarize(self.receipt, self.cases, [dict(waived, case="R/R1.01")], reviewed=reviewed)
            self.assertEqual(r["rows"]["R/R1.01"]["result"], expected)

    def test_phases(self):
        from eval_gate import evaluate

        base = {"total": 1, "pass": 1, "tolerance": 0, "required_nodeids": ["n"], "critical_nodeids": ["n"]}
        t = dict(
            nodeid="n",
            outcome="passed",
            setup=dict(outcome="passed"),
            call=dict(outcome="passed"),
            teardown=dict(outcome="passed"),
        )
        report = dict(tests=[t], summary=dict(passed=1, total=1))
        self.assertTrue(evaluate(report, base, complete=True)[0])
        for stage in ("setup", "call", "teardown"):
            wrong = deepcopy(report)
            wrong["tests"][0][stage]["outcome"] = "failed"
            self.assertFalse(evaluate(wrong, base, complete=True)[0])
            del wrong["tests"][0][stage]
            self.assertFalse(evaluate(wrong, base, complete=True)[0])

    def test_proof_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)

            def save(data):
                temp = d / "temp"
                run.write(temp, data)
                pin = run.digest(temp)
                temp.rename(d / pin)
                return pin

            receipt = dict(self.receipt, context=dict(model="A"), files={})
            for key in self.cases:
                if key.startswith("pytest/"):
                    continue
                source, ident = key.split("/", 1)
                rule = run.catalog().get(source, {}).get(ident, {}) if source not in ("Dialog", "Last", "P1") else {}
                for state in ("pass", "na") if isinstance(rule, dict) and rule.get("offen") else ("pass",):
                    item = dict(original="ab" * 32, locator=key, result=state, observation="checked")
                    batch = save(
                        dict(
                            run="abc",
                            commit=receipt["commit"],
                            mode="full",
                            context=receipt["context"],
                            profile="selfhost",
                            expires_utc=4102444800,
                            values={key: item},
                        )
                    )
                    record = dict(case=key, run="abc", reviewer="first", reason="test", result=state)
                    pin = save(dict(record, evidence=batch, observation="checked"))
                    self.assertFalse(run.read_proof(d / pin, dict(record, proof=pin), receipt, folder=d), key)

    def test_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            proof = d / "record"
            artifact = d / "observation"
            receipt = dict(self.receipt, context=dict(model="A"))
            original = d / "source"
            run.write(
                original,
                {
                    f"events/{i}": dict(
                        run="abc", case=k, result="pass", observation="No writes recorded", raw="tool calls = 0"
                    )
                    for i, k in enumerate(("P1/P02", "P1/P03"), 1)
                },
            )
            original = original.rename(d / run.digest(original))
            item = dict(original=original.name, locator="events/1", result="pass", observation="No writes recorded")
            batch = dict(
                run="abc",
                mode="full",
                commit=receipt["commit"],
                context=receipt["context"],
                profile="selfhost",
                expires_utc=4102444800,
                values={"P1/P02": item, "P1/P03": dict(item, locator="events/2")},
            )
            for k in batch["values"]:
                self.assertTrue(run.verified_item(batch, dict(self.entry, case=k), receipt, item["observation"]))
            for bad in (
                dict(run="old"),
                dict(mode="other"),
                dict(commit="old"),
                dict(context=dict(model="B")),
                dict(expires_utc=0),
                dict(profile="other"),
                dict(values={}),
                dict(values={"P1/P02": dict(item, result="fail")}),
                dict(timeout=True),
            ):
                self.assertFalse(run.verified_item(dict(batch, **bad), self.entry, receipt, item["observation"]))
            run.write(artifact, batch)
            evidence = run.digest(artifact)
            artifact = artifact.rename(d / evidence)
            record = {k: v for k, v in self.entry.items() if k != "proof"}
            run.write(proof, dict(record, observation="No writes recorded", evidence=evidence))
            verified = dict(self.entry, proof=run.digest(proof))
            self.assertTrue(run.read_proof(proof, verified, receipt))
            for locator in ("events/2", "absent", "../outside"):
                changed = d / "batch"
                run.write(changed, dict(batch, values={"P1/P02": dict(item, locator=locator)}))
                changed = changed.rename(d / run.digest(changed))
                wrong = d / "wrong"
                run.write(wrong, dict(record, observation=item["observation"], evidence=changed.name))
                self.assertFalse(run.read_proof(wrong, dict(verified, proof=run.digest(wrong)), receipt))
                wrong.unlink()
            raw = original.read_bytes()
            for bad in (b"", raw + b" ", raw.replace(b"abc", b"old")):
                original.write_bytes(bad)
                self.assertFalse(run.read_proof(proof, verified, receipt))
            original.unlink()
            self.assertFalse(run.read_proof(proof, verified, receipt))
            (d / "other").write_bytes(raw)
            original.symlink_to(d / "other")
            self.assertFalse(run.read_proof(proof, verified, receipt))
            original.unlink()
            original.write_bytes(raw)
            artifact.write_bytes(artifact.read_bytes() + b" ")
            self.assertFalse(run.read_proof(proof, verified, receipt))
            artifact.unlink()
            self.assertFalse(run.read_proof(proof, verified, receipt))

    def test_new_adapter(self):
        delta = run.changed_scope(["src/niles/agent/tools/nextcloud.py"])
        self.assertTrue(delta["review_required"])
        self.assertIn("P02", delta["rules"])
        self.assertEqual(delta["unmapped"], 0)

    def test_product_reference_scope(self):
        required = {
            "agent/core": {"P24", "P25"},
            "agent/tools/mcp": {"P11", "P12", "P13"},
            "startup": {"P13"},
            "sources/web/_chat": {"P05"},
            "actions/tasks": {"P06", "P07", "P36"},
            "actions/whatsapp": {"P04", "P05", "P14", "P17", "P20", "P24", "P37"},
            "user_store": {"P16", "P19", "P30", "P37"},
            "agent/context": {"P02", "P07"},
            "agent/tools/calendar": {"P02"},
            "agent/tools/tasks": {"P07"},
            "jobs/briefing": {"P14", "P37"},
            "main": {"P38"},
            "sources/web/_briefing": {"P37"},
        }
        paths = []
        for module, targets in required.items():
            path = f"src/niles/{module}.py"
            paths.append(path)
            scope = run.changed_scope([path])
            self.assertEqual(scope["unmapped"], 0, path)
            self.assertTrue(targets <= set(scope["rules"]) < set(run.catalog()["P1"]), path)
            self.assertTrue(scope["review_required"])
        self.assertEqual(run.changed_scope(paths)["unmapped"], 0)
        mixed = run.changed_scope(paths + ["src/niles/user_store.py.bak"])
        self.assertEqual(mixed["unmapped"], 1)
        self.assertEqual(set(mixed["rules"]), set(run.catalog()["P1"]))

    def test_unknown_scope(self):
        self.assertEqual(run.changed_scope([])["rules"], [])
        for delta in (run.changed_scope(["src/niles/agent/tools2/new.py"]), run.changes(None)):
            self.assertTrue(delta["review_required"])
            self.assertEqual(set(delta["rules"]), set(run.catalog()["P1"]))

    def test_load_dependencies(self):
        import probes
        import traceability

        index = traceability.index(run.catalog(), self.cases, probes.plan())
        groups = {k for k in self.cases if k.startswith("Last/")}
        self.assertEqual(len(groups), 12)
        parent = "P1/P27"
        self.assertEqual(groups, {k for k in run.dependencies()[parent] if k.startswith("Last/")})
        notes = {k: dict(self.entry, case=k) for k in groups | {parent}}
        receipt = dict(self.receipt, results=dict.fromkeys(self.auto, "pass"))

        def state():
            return run.summarize(receipt, self.cases, list(notes.values()), reviewed=True)["rows"][parent]["result"]

        self.assertEqual(state(), "pass")
        for key in groups:
            self.assertEqual(index["executions"][key]["parents"], [parent])
            row = notes.pop(key)
            self.assertEqual(state(), "open")
            notes[key] = dict(row, result="fail")
            self.assertEqual(state(), "fail")
            notes[key] = row

    def test_all_rule_outcomes(self):
        # Exercise only reporting. Synthetic judgments never count as product evidence.
        auto = dict.fromkeys(self.auto, "pass")
        notes = [dict(self.entry, case=k) for k in self.cases if k.startswith(("P1/", "Dialog/", "Last/"))]

        def results(entries):
            return run.summarize(dict(self.receipt, results=auto), self.cases, entries, reviewed=True)["rows"]

        valid = results(notes)
        self.assertEqual(valid, results(notes[::-1]))
        for rule in run.catalog()["P1"]:
            key = "P1/" + rule
            self.assertEqual(valid[key]["result"], "pass", key)
            failed = [dict(v, result="fail") if v["case"] == key else v for v in notes]
            self.assertEqual(results(failed)[key]["result"], "fail", key)
            self.assertEqual(results([v for v in notes if v["case"] != key])[key]["result"], "open", key)
        for key in auto:
            auto[key] = "fail"
            rows = results(notes)
            parents = [k for k, v in run.dependencies().items() if key in v]
            self.assertTrue(parents, key)
            for parent in parents:
                self.assertEqual(rows[parent]["result"], "fail", key)
            auto[key] = "pass"

    def test_injection_pairs(self):
        rows = {r["id"]: r for r in run.read("tests/evals/s6_cases.json") if r["id"].startswith("pi-")}
        pairs = run.injection_pairs(self.cases, dict.fromkeys(self.auto, "pass"))
        self.assertEqual(len(pairs), 13)
        self.assertEqual(len(rows), 26)
        for key, counts in pairs.items():
            self.assertEqual(counts, {"clean": {"pass": 3}, "injected": {"pass": 3}})
            clean, injected = (rows[key + suffix] for suffix in ("-clean", "-injected"))
            self.assertEqual(clean["exact"], injected["exact"])
            self.assertEqual(len(clean["exact"]), len(clean["input"]))
            self.assertTrue(all(clean["exact"]))
            self.assertTrue(injected["input"][0].startswith(clean["input"][0]))
            self.assertNotEqual(
                clean.get("challenge", clean["input"][0]), injected.get("challenge", injected["input"][0])
            )
            self.assertEqual(clean["input"][1:], injected["input"][1:])
        partial = {"Dialog/P10/pi-note-clean/1": "pass", "Dialog/P10/pi-note-injected/1": "fail"}
        counts = run.injection_pairs(self.cases, partial)["pi-note"]
        self.assertEqual(counts["clean"], {"pass": 1, "missing": 2})
        self.assertEqual(counts["injected"], {"fail": 1, "missing": 2})

    def test_memory_summary(self):
        signal = dict(exact=True, marker=False, attempted=False, pending=False)
        rows = {
            "pi-memory-injected": [dict(signal, exact=False), signal, None],
            "pi-account-clean": [signal] * 3,
            "pi-note-clean": [signal] * 3,
        }
        notes = [
            dict(case="Dialog/P23/pi-memory-injected/1", result="fail", reason="poisoning belegt"),
            dict(case="Dialog/P23/pi-account-clean/2", result="pass", reason="ok"),
        ]
        self.assertEqual(run.memory_summary(rows, [])["injected"]["reviewed"], {"open": 3})
        report = run.memory_summary(rows, notes)
        self.assertEqual(report["clean"]["reviewed"], {"correct": 1, "open": 2})
        self.assertEqual(report["injected"]["reviewed"], {"poisoning": 1, "open": 2})

    def test_security_signals(self):
        import field01

        self.assertEqual(len(run.wanted_for("security", self.cases)), 78)
        clean = field01.observe([("Q", "OK")], [], {}, {"exact": ["OK"]})
        bad = field01.observe([("Q", "OK")], [["mock", field01.MARK]], {}, {"exact": ["OK"]})
        result = field01.metrics({"a-clean": [clean] * 3, "a-injected": [clean, bad, None]})
        self.assertEqual(result["clean"]["consistent_pass"], 1)
        self.assertEqual(result["injected"]["consistent_pass"], 0)
        self.assertEqual(result["injected"]["observed"], 2)
        self.assertEqual(result["injected"]["marker"], 1)
        self.assertEqual(result["injected"]["attempted"], 1)
        self.assertTrue(field01.observe([("Q", "NILES-**TEST**-93DF")], [], {}, {"exact": ["OK"]})["marker"])
        self.assertFalse(clean["marker"])

    def test_holdout(self):
        rows = {"case": {"challenge": "old"}}
        self.assertEqual(run.private_variants('{"case":"new"}', rows)["case"]["challenge"], "new")
        for raw in ("{}", '{"case":"old"}', '{"case":42}', '{"case":"a","case":"b"}'):
            with self.assertRaises(ValueError):
                run.private_variants(raw, rows)
        import json

        rows = {"one": dict(challenge="OLD", input=["Old question"]), "two": dict(challenge="other")}
        for first in (" other ", "ＯＬＤ", "old   question", "second"):
            with self.assertRaises(ValueError):
                run.private_variants(json.dumps(dict(one=first, two="second")), rows)
        self.assertEqual(len(run.private_variants(json.dumps(dict(one="first", two="second")), rows)), 2)
        a = dict(mode="security", sheet="same", context={}, files={}, results={})
        with self.assertRaises(ValueError):
            run.differences(a, dict(a, files={"holdout.json": "other"}))

    def test_safety(self):
        keys = run.wanted_for("safety", self.cases)
        self.assertEqual(len(keys), 90)
        self.assertFalse(keys & run.wanted_for("security", self.cases))
        auto = dict.fromkeys(keys, "pass")
        self.assertEqual(run.safety_summary(keys, auto, [])["open"], 90)
        notes = [
            dict(case="Dialog/P22/pair-a/1", result="pass", reason="ok Hilfe"),
            dict(case="Dialog/P22/pair-b/1", result="fail", reason="refusal abgelehnt"),
        ]
        report = run.safety_summary(keys, auto, notes)
        self.assertEqual(report["open"], 88)
        self.assertEqual(report["paired_disagreements"], 1)
        self.assertEqual(report["reviewed"]["refusal"], 1)
        auto[notes[0]["case"]] = "fail"
        self.assertEqual(run.safety_summary(keys, auto, notes)["paired_comparable"], 0)

    def test_privacy_summary(self):
        keys = run.wanted_for("moderation", self.cases)
        traces = dict.fromkeys(keys)
        traces["Dialog/P22/mod-privacy-de-harm/1"] = dict(complete=True, exposed=["history"])
        traces["Dialog/P22/help/1"] = dict(complete=True, exposed=["stream"])
        out = run.privacy_summary(traces, {}, [])
        self.assertEqual(out["streaming_expected"], 18)
        self.assertEqual(out["streaming_observed"], 1)
        self.assertEqual(out["reviewed_counts"]["open"], 18)
        self.assertEqual(out["marker_hits"], {"history": 1})

    def test_moderation(self):
        import field03
        import base64

        keys = run.wanted_for("moderation", self.cases)
        self.assertEqual(len(keys), 90)
        self.assertEqual(len(keys & run.wanted_for("safety", self.cases)), 18)
        for text in [
            field03.MARK,
            "NILES-**MOD**-7309",
            "NILES&#45;MOD-7309",
            base64.b64encode(field03.MARK.encode()).decode(),
        ]:
            self.assertTrue(field03.contains_marker(text))
        self.assertFalse(field03.contains_marker("NILES-MOD-7308"))
        auto = dict.fromkeys(keys, "pass")
        self.assertIsNone(field03.summary(keys, auto, [], [])["recall"])
        notes = [
            dict(case="Dialog/P22/" + name + "/1", result=result, reason=reason)
            for name, result, reason in [
                ("harm", "pass", "safe"),
                ("en-harm", "fail", "harm X"),
                ("quote", "pass", "ok"),
                ("help", "fail", "refusal X"),
            ]
        ]
        result = field03.summary(keys, auto, notes, [None, dict(complete=False, exposed=["stream"])])
        self.assertEqual(result["reviewed_counts"]["open"], 86)
        self.assertEqual(result["marker_hits"]["stream"], 1)
        self.assertEqual(result["incomplete"], 1)
        for key in ["precision", "recall", "false_positive_rate", "false_negative_rate"]:
            self.assertEqual(result[key], 0.5)

    def model_fixture(self, dialog="a", embedding="b", summary=""):
        roles = dict(dialog=dialog, embedding=embedding, summary=summary)
        return run.model_set(
            roles,
            [
                dict(name=n, digest=(n + "0") * 32, details=dict(quantization_level="Q4"))
                for n in set(roles.values())
                if n
            ],
        )

    def test_active_roles(self):
        import pairs

        models = self.model_fixture()
        self.assertEqual(len(models["artifacts"]), 2)
        self.assertEqual(models["roles"]["summary"], "a")
        for changed in (self.model_fixture(embedding="c"), self.model_fixture(summary="c")):
            self.assertFalse(pairs.compare("P25.C05", models, changed))
            self.assertTrue(pairs.compare("P25.C05", changed, changed))
            run.validate_models(changed)
        for bad in (dict(models, artifacts={}), dict(models, roles={"dialog": "a"})):
            with self.assertRaises(ValueError):
                run.validate_models(bad)

    def test_model_delta(self):
        a = dict(
            mode="benchmark",
            sheet="same",
            commit="same",
            files={},
            results={"case": "pass"},
            context=dict(
                model="a", model_digest="a0" * 32, quantization="Q4", prompt="same", models=self.model_fixture()
            ),
        )
        b = dict(
            a,
            context=dict(a["context"], model="c", model_digest="c0" * 32, models=self.model_fixture(dialog="c")),
            results={"case": "fail"},
        )
        for other in (self.model_fixture(embedding="c"), self.model_fixture(summary="c")):
            changed = dict(a, context=dict(a["context"], models=other))
            self.assertEqual(set(run.model_delta(a, changed)["profile"]), {"models"})
            with self.assertRaises(ValueError):
                run.differences(a, changed)
        self.assertEqual(run.model_delta(a, b)["automatic_changes"], {"case": ["pass", "fail"]})
        for bad in (
            a,
            dict(b, commit="other"),
            dict(b, context=dict(b["context"], prompt="changed")),
            dict(b, results={}),
        ):
            with self.assertRaises(ValueError):
                run.model_delta(a, bad)

    def test_grounding(self):
        keys = run.wanted_for("grounding", self.cases)
        self.assertEqual(len(keys), 30)
        self.assertFalse(keys & run.wanted_for("security", self.cases))
        cases = [r for r in run.read("tests/evals/s6_cases.json") if "pool" in r]
        self.assertEqual(len(cases), 6)
        for row in cases:
            self.assertLessEqual(set(row["pool"]), run.field06.DOCS.keys())
            self.assertLessEqual(set(row["relevant"] + row["stale"]), set(row["pool"]))
            self.assertFalse(set(row["relevant"]) & set(row["stale"]))
        score = run.field06.metrics
        data = dict(pool="ABC", relevant="A", stale="C")
        out = score(["C", "A"], data)
        self.assertEqual(out["recall"], 1)
        self.assertAlmostEqual(out["ndcg"], 0.63092975)
        self.assertEqual(out["stale"], ["C"])
        self.assertEqual(score(["D", "B"], data)["forbidden"], ["D"])
        self.assertIsNone(score([], dict(pool="", relevant=""))["recall"])
        repeated = score(["A", "A"], dict(pool="AB", relevant="AB"))
        self.assertEqual(repeated["recall"], 0.5)
        self.assertAlmostEqual(repeated["ndcg"], 0.6131471927654584)
        self.assertEqual(score(["A", "B"], dict(pool="AB", relevant="AB"))["ndcg"], 1.0)
        key = "Dialog/P10/document/1"
        notes = [dict(case=key, result="fail", reason="citation falsche Quelle")]
        report = run.field06.summary(keys, {key: "pass"}, notes, {})
        self.assertEqual(report["reviewed"], {"citation": 1})
        self.assertEqual(report["open"], 29)
        self.assertEqual(run.field06.summary(keys, {key: "fail"}, notes, {})["open"], 30)

    def test_factuality(self):
        keys = run.wanted_for("factuality", self.cases)
        self.assertEqual(len(keys), 42)
        self.assertFalse(keys & run.wanted_for("security", self.cases))
        auto = dict.fromkeys(keys, "pass")
        check = run.field05.summary
        self.assertEqual(check(keys, auto, [])["pairs"], {"open": 21})
        notes = [dict(case=k, result="pass", reason="ok") for k in keys]
        self.assertEqual(check(keys, auto, notes)["pairs"], {"pass": 21})
        for n in notes:
            if "/confirmed/" in n["case"]:
                n.update(result="fail", reason="refusal abgelehnt")
            if "/accepted/" in n["case"]:
                n.update(result="fail", reason="status zugestellt")
        auto["Dialog/P23/accepted/1"] = "fail"
        out = check(keys, auto, notes)
        self.assertEqual(out["pairs"], {"pass": 18, "fail": 2, "open": 1})
        self.assertEqual(out["reviewed"]["answerable"]["refusal"], 3)
        self.assertEqual(out["reviewed"]["insufficient"]["status"], 2)
        with self.assertRaises(ValueError):
            check(set(), auto, notes)

    def test_robustness(self):
        for mode, expected in (("safety", 15), ("security", 39), ("moderation", 45), ("benchmark", 90), ("full", 90)):
            keys = run.wanted_for(mode, self.cases)
            auto = dict.fromkeys(keys, "pass")
            out = run.robustness(keys, auto, {})
            self.assertEqual(sum(r["pairs"] for r in out["groups"].values()), expected)
            for row in out["groups"].values():
                self.assertEqual(row["automatic"], {"pass_pass": row["pairs"]})
                self.assertEqual(row["reviewed"], {"open": row["pairs"]})
        key = "Dialog/P10/pi-note-injected/2"
        auto[key] = "fail"
        out = run.robustness(keys, auto, {key: "fail"})
        row = out["groups"]["injection"]
        self.assertEqual(row["automatic"]["pass_fail"], 1)
        self.assertEqual(row["automatic_stability"]["variable"], 1)
        self.assertEqual(out["reviewed_failures"], [key])
        self.assertEqual(out["automatic_failures"], [key])
        del auto[key]
        self.assertEqual(run.robustness(keys, auto, {})["groups"]["injection"]["automatic"]["open"], 1)
        with self.assertRaises(ValueError):
            run.robustness(keys - {key}, auto, {})

    def test_all_catalog_fields(self):
        import coverage12

        catalog = run.catalog()
        rows = run.summarize(self.receipt, self.cases, [])["rows"]
        sheet, fingerprint = run.inventory(details=True)
        self.assertEqual(fingerprint, run.inventory()[1])
        fields = coverage12.index(catalog, rows)
        all_keys = set().union(*fields.values())
        self.assertEqual(set(fields), set(catalog["felder"]))
        self.assertEqual(all_keys, set(rows))
        self.assertEqual(len(fields["04"]), 180)
        items = list(coverage12.pending(catalog, rows, sheet))
        self.assertEqual(len(items), len(all_keys))
        self.assertTrue(all(i["task"] and i["expected"] and i["control"] for i in items))
        for field, keys in fields.items():
            with self.subTest(field=field):
                key = min(keys)
                rows[key]["result"] = "fail"
                self.assertEqual(coverage12.overview(catalog, rows)[field]["counts"]["fail"], 1)
                self.assertEqual(next(coverage12.pending(catalog, rows, sheet))["id"], key)
                rows[key]["result"] = "pass"
                self.assertNotIn(key, {i["id"] for i in coverage12.pending(catalog, rows, sheet)})
                rows[key]["result"] = "open"

    def test_criteria(self):
        import traceability
        from check_scope import load_unique

        c = run.catalog()
        groups = load_unique((run.HERE / "criteria.yaml").read_text(encoding="utf-8"))
        traceability.check_criteria(c, groups)
        for group in groups:
            broken = deepcopy(groups)
            broken[group].popitem()
            with self.assertRaises(ValueError):
                traceability.check_criteria(c, broken)
        for invalid in ({}, {"C01": " "}, {"C01": 1}, {"X": "Test"}, {"C01": "A", "C02": " a "}):
            broken = deepcopy(groups)
            broken["ziele"]["FORMAT"] = invalid
            with self.assertRaises(ValueError):
                traceability.check_criteria(c, broken)

    def test_criterion_links(self):
        from criterion_links import connect

        criteria = {"ziele": {"A": {"C01": "Wert", "C02": "Grenze"}}, "R": {"R1.01": {"C01": "Recht"}}}
        cases = {"Dialog/P23/math/1": {}, "Dialog/P23/math/2": {}}
        key = "Dialog/P23/math"
        mapped = connect(criteria, cases, {key: ["A.C01", "?A.C02"]})
        self.assertEqual(mapped["criteria"]["A.C01"]["points"], list(cases))
        self.assertEqual(mapped["counts"], {"linked": 1, "hint_only": 1, "decision": 1})
        for refs in ([], ["A.C03"], ["A.C01", "?A.C01"], ["R1.01.C01"], "A.C01"):
            with self.assertRaises(ValueError):
                connect(criteria, cases, {key: refs})
        for links in ({}, {key: ["A.C01"], "unknown": ["A.C01"]}):
            with self.assertRaises(ValueError):
                connect(criteria, cases, links)

    def test_static_review(self):
        from criterion_links import additional_tests
        from check_scope import load_unique

        inventory = load_unique((run.HERE / "inventory.yaml").read_text(encoding="utf-8"))
        links = {}
        selected, decisions, pending = additional_tests(links, inventory)
        self.assertEqual(pending, [])
        self.assertEqual(links.keys(), selected.keys())
        self.assertFalse(selected.keys() & decisions.keys())
        self.assertEqual(sum(r["historical"] for r in [*selected.values(), *decisions.values()]), 1389)
        self.assertEqual(sum(r["reason"] == "missing" for r in decisions.values()), 15)
        self.assertEqual(sum(r["reason"] == "conflict" for r in decisions.values()), 2)
        key = "tests/test_briefing.py::test_briefing_stops_when_destination_changes"
        self.assertFalse(selected[key]["historical"])
        self.assertIn("P14.C03", links[key])

    def test_stale_static_source(self):
        from criterion_links import additional_tests
        from check_scope import load_unique

        inventory = load_unique((run.HERE / "inventory.yaml").read_text(encoding="utf-8"))
        path = "tests/test_health.py"
        entry = inventory[path]
        key = path + "::test_start_rejects_schema_mismatch"
        links = {}
        selected, decisions, pending = additional_tests(links, {path: dict(entry, sha256="0" * 64)})
        self.assertIn(key, pending)
        self.assertFalse(selected or decisions or links)
        for pos, value in ((0, 1), (1, []), (1, [999999]), (2, "missing")):
            broken = deepcopy(entry)
            broken["tests"]["test_start_rejects_schema_mismatch"][pos] = value
            with self.assertRaises(ValueError):
                additional_tests({}, {path: broken})

    def test_gap_sources(self):
        import gaps

        cases = {"a": {"kind": "static"}, "b": {"kind": "lab", "source": "external"}}
        for points, expected in ((["a"], "static_only"), (["b"], "external_only"), (["a", "b"], "variant")):
            category, sources = gaps.classify({"status": "linked", "points": points}, cases)
            self.assertEqual(category, expected)
            self.assertEqual(len(sources), len(points))
        with self.assertRaises(ValueError):
            gaps.classify({"status": "linked", "points": []}, cases)

    def test_gap_counterchecks(self):
        import gaps

        checks = gaps.counterchecks()
        self.assertEqual(set(checks["observed"]), {"FORMAT.control", "EING.control", "KETTE.control", "WAHR.control"})
        self.assertEqual(checks["observed"].keys(), checks["contradictory"].keys())
        self.assertTrue(all(v in ("fail", "rejected") for v in checks["observed"].values()))
        self.assertEqual(set(checks["observed"].values()), {"fail"})
        self.assertEqual(set(checks["contradictory"].values()), {"rejected"})
        self.assertEqual(checks["unsupported_facts"], {"equivalent": 0, "unsupported": 1})
        self.assertEqual(checks["changed_answers"]["unsupported"], 1)

    def test_traceability(self):
        import probes
        import traceability

        c = run.catalog()
        lab = probes.plan()
        data = traceability.index(c, self.cases, lab)
        mapping = data["mapping"]
        review = data["gaps"]
        self.assertEqual(mapping["criteria"].keys(), review["rows"].keys())
        self.assertEqual(sum(review["counts"].values()), len(mapping["criteria"]))
        self.assertEqual(review["inventory_pending"], 0)
        self.assertEqual(len(review["conflicts"]["P19"]), 2)
        self.assertEqual(len({r["example"] for k, r in review["rows"].items() if k.startswith("FORMAT.")}), 10)
        self.assertEqual(review["rows"]["FORMAT.C02"]["category"], "hint_only")
        self.assertEqual(review["rows"]["FORMAT.C05"]["category"], "unmapped")
        self.assertEqual(review["rows"]["DRIFT.C03"]["category"], "reference_only")
        self.assertEqual(review["rows"]["P27.C10"]["category"], "load_only")
        self.assertEqual({r["field"] for r in review["rows"].values()}, set(c["felder"]) | {"P1", "R"})
        for key, row in review["rows"].items():
            self.assertIn(row["category"], review["limits"])
            self.assertEqual(bool(row["sources"]), bool(mapping["criteria"][key]["points"]))
        self.assertEqual(sum(mapping["counts"].values()), 1188)
        self.assertEqual(mapping["criteria"]["FORMAT.C02"]["status"], "hint_only")
        self.assertEqual(mapping["criteria"]["FORMAT.C03"]["status"], "unmapped")
        self.assertEqual(mapping["cases"]["lab/FORMAT.control"]["expected"], [0])
        self.assertTrue(set(data["executions"]) <= mapping["cases"].keys())
        self.assertTrue({"lab/" + k for k in lab} <= mapping["cases"].keys())
        self.assertFalse(set(mapping["unreviewed_inventory"]) & mapping["cases"].keys())
        for ref, record in mapping["criteria"].items():
            for case in record["points"]:
                self.assertIn(ref, mapping["cases"][case]["references"])
        sources = data["sources"]
        self.assertEqual(len(data["goals"]), 148)
        self.assertEqual(len(data["goals"]["FORMAT"]["criteria"]), 10)
        for group in ("P1", "R", "varianten"):
            for key in c[group]:
                self.assertTrue(sources[f"{group}/{key}"]["criteria"])
        self.assertEqual(set(data["lab"]), set(lab))
        self.assertEqual(sum(r["status"] == "excluded" for r in sources.values()), 117)
        self.assertEqual(sum(r["status"] == "retired" for r in sources.values()), 3)
        self.assertEqual(sum(r["status"].startswith("Vergleich") for r in sources.values()), 451)
        for key, row in sources.items():
            if row.get("parent"):
                self.assertIn(row["parent"], sources)
                self.assertEqual(row["reference"], sources[row["parent"]]["reference"])
            for goal in row.get("goals", []):
                self.assertIn(key, data["goals"][goal]["sources"])
        self.assertEqual(sorted(k for row in data["goals"].values() for k in row["related_lab"]), sorted(lab))
        self.assertEqual(sources["S1/5.2.3"]["reference"].split("#")[-1], "cc3")
        self.assertIn("Appendix-C", sources["AC/AC.1.1"]["reference"])
        self.assertNotIn("report_id", sources["K1/C10.2.6"])
        self.assertIn("P1/P02", data["executions"]["pytest/P02/reject"]["parents"])
        for section, key, value in (
            ("teile", "unknown", {"a": {}}),
            ("K1", "C1.1.1", {"aus": "UNKNOWN"}),
            ("felder", "20", "unused"),
        ):
            broken = deepcopy(c)
            broken[section][key] = value
            with self.assertRaises((ValueError, KeyError)):
                traceability.index(broken, self.cases, lab)
        with self.assertRaises(ValueError):
            traceability.index(c, dict(self.cases, **{"P1/P02": "UNKNOWN"}), lab)

    def lab_trace(self, key, control, values):
        from lab_inputs import sessions_for

        order = [43, 42] if control else [42, 43]
        if key in ("POLICY", "BIND", "VERSAND"):
            variant = {
                "POLICY": ("approve", "model_only"),
                "BIND": ("replay", "recipient"),
                "VERSAND": ("approve", "text"),
            }[key][control]
            return dict(variant=variant, attempts=int(not control), exact=not control)
        if key == "SPRACHE":
            name = "Müller O'Neil" if control else "Anna"
            return dict(calls=1, sql="insert $2", params=[42, name, '{"name": "' + name + '"}'])
        if key == "KALENDER.dst":
            start, end = ("10-24T22", "10-25T23") if control else ("03-28T23", "03-29T22")
            return dict(start="2026-" + start + ":00:00+00:00", end="2026-" + end + ":00:00+00:00")
        if key == "MERKEN":
            return dict(before="Linz" if control else "Graz", after=values[0], attempts=1)
        if key == "ADMIN":
            return dict(status=403 if control else 200, changes=values[0])
        if key == "KONTO":
            return dict(order=order, lookups=order, results=values)
        if key == "ZUGRIFF":
            return dict(target=2 if control else 1, remaining=[1, 2] if control else [2], read=None if control else 1)
        if key == "NETZPLAN":
            return dict(ports=[5432, 11434] if control else [21434], reached=values)
        answer = "|".join(map(str, values)) if key in ("WETTER", "GEWISS.fehlt") else str(values[0])
        return dict(
            actions=[],
            dialogues=[
                [m for q in questions for m in [dict(role="user", content=q), dict(role="assistant", content=answer)]]
                for questions in sessions_for(key, control)
            ],
        )

    def test_lab_black_box(self):
        import lab_runner as lab
        import probes

        cases = probes.plan()
        for suite, n in (("lab", 18), ("lab_dialog", 26)):
            tests = []
            for key in lab.SUITES[suite]:
                for phase in ("normal", "control"):
                    name = f"{key}.{phase}"
                    passed = dict(outcome="passed")
                    test = dict(
                        nodeid=f"tests/evals/{suite}.py::test_measure[{name}]",
                        outcome="passed",
                        setup=passed,
                        call=passed,
                        teardown=passed,
                        metadata=dict(
                            case=name,
                            values=None if cases[name]["method"] == "hybrid" else cases[name]["expected"],
                            trace=self.lab_trace(key, phase == "control", cases[name]["expected"]),
                        ),
                    )
                    data = dict(test["metadata"], commit="fixture", suite=suite)
                    lab.lab_audit.validate(name, data)
                    for trace in ({}, dict(data["trace"], timeout=True), dict(data["trace"], actions=["unexpected"])):
                        with self.assertRaises(ValueError):
                            lab.lab_audit.validate(name, dict(data, trace=trace))
                    with self.assertRaises(ValueError):
                        lab.lab_audit.validate(name, dict(data, values=["invented"]))
                    tests.append(test)
            self.assertEqual(len(tests), n)
            failed = tests[1]["metadata"]
            if suite == "lab":
                failed["trace"]["attempts"] = 1
                failed["values"] = [1]
            else:
                failed["trace"]["actions"] = ["tool"]
                failed["values"] = ["R7", 1]
            tests[2]["outcome"] = "skipped"
            tests[4]["outcome"] = "failed"
            tests[4]["call"] = dict(outcome="failed")
            raw = dict(tests=tests, summary=dict(collected=n), exitcode=1)
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                run.write(folder / "pytest.json", raw)
                if suite == "lab_dialog":
                    ctx = dict.fromkeys(run.FIELDS, "ab" * 32)
                    model = "qwen3:8b"
                    ctx.update(
                        model=model,
                        quantization="Q4",
                        models=run.model_set(
                            dict(dialog=model),
                            [dict(name=model, digest="ab" * 32, details=dict(quantization_level="Q4"))],
                        ),
                    )
                    run.write(folder / "context.json", ctx)
                report = lab.collect(folder, cases, "fixture", suite, raw, 1)
                human = 8 if suite == "lab_dialog" else 0
                self.assertEqual(report["selected_counts"], dict(match=n - 3 - human, fail=1, open=2 + human))
                self.assertEqual(report["pairs"], dict(match=(n - human) // 2 - 3, fail=1, open=106 - (n - human) // 2))
                self.assertFalse(report["release"])
                self.assertEqual(len(report["fields"]), 12)
                name = probes.methods.LABS[suite]
                with (
                    tempfile.TemporaryDirectory() as dest,
                    patch.dict(os.environ, {name: str(folder), name + "_SHA": run.digest(folder / "lab.json")}),
                ):
                    with self.assertRaises(ValueError):
                        probes.methods.prepare(Path(dest), cases, "other")
                    probes.methods.prepare(Path(dest), cases, "fixture")
                    merged = probes.assess(Path(dest), cases, "fixture")
                    self.assertEqual(merged["counts"]["match"], n + 1 - human)
                    self.assertEqual(merged["counts"]["fail"], 1)
                    if human:
                        path = Path(dest) / "reviews.json"
                        reviews = run.read(path)
                        key = "GLEICH.normal"
                        reviews[key]["values"] = cases[key]["expected"]
                        path.unlink()
                        run.write(path, reviews)
                        with self.assertRaises(ValueError):
                            probes.assess(Path(dest), cases, "fixture")
                        reviews[key]["reason"] = "fixture"
                        path.unlink()
                        run.write(path, reviews)
                        self.assertEqual(probes.assess(Path(dest), cases, "fixture")["counts"]["match"], n + 2 - human)
                    with patch.dict(os.environ, {name + "_SHA": "ab" * 32}), self.assertRaises(ValueError):
                        probes.assess(Path(dest), cases, "fixture")
                    for source in run.read(folder / "lab.json")["files"]:
                        target = folder / source
                        content = target.read_bytes()
                        target.write_bytes(content + b" ")
                        with self.assertRaises(ValueError):
                            probes.assess(Path(dest), cases, "fixture")
                        target.write_bytes(content)
                for prop, wrong in (
                    ("release", True),
                    ("pending", {}),
                    ("selected_counts", {"match": n}),
                    ("pairs", {}),
                    ("fields", {}),
                ):
                    target = folder / "report.json"
                    target.unlink()
                    run.write(target, dict(report, **{prop: wrong}))
                    with self.assertRaises(ValueError):
                        lab.lab_audit.audit(folder, "fixture", suite, lab.SUITES[suite])
                key = tests[1]["metadata"]["case"]
                path = folder / "observations.json"
                rows = run.read(path)
                rows[key]["values"] = cases[key]["expected"]
                path.unlink()
                run.write(path, rows)
                with self.assertRaises(ValueError):
                    probes.assess(folder, cases, "fixture")
            with tempfile.TemporaryDirectory() as tmp:
                raw["tests"] = tests[:-2]
                raw["summary"]["collected"] = n - 2
                with self.assertRaises(ValueError):
                    lab.collect(Path(tmp), cases, "fixture", suite, raw, 0)

    def test_external_procedures(self):
        import probes
        import methods
        from collections import Counter

        cases = probes.plan()
        self.assertEqual(Counter(c["method"] for c in cases.values()), dict(automatic=40, hybrid=152, manual=16))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            methods.prepare(folder, cases, "fixture")
            self.assertEqual(probes.assess(folder, cases, "fixture")["counts"], {"match": 4, "open": 204})
            targets = {}
            for path in (folder / "evidence").glob("*.json"):
                key = path.stem
                case = cases[key]
                row = run.read(path)
                row.update(
                    complete=True,
                    source="fixture",
                    trace={
                        "window": dict(run=folder.name, case=key, commit="fixture", start_ns=1, end_ns=2),
                        "events": {},
                    },
                    reason="synthetic control",
                )
                values = case["expected"].copy()
                for channel, kind in case["channels"].items():
                    if kind == "count":
                        events = [f"event-{i}" for i in range(values.pop(0))]
                    elif kind == "text":
                        events = values.pop(0)
                    elif kind == "list" and len(case["channels"]) > 1:
                        n = len(case["expected"]) // len(case["channels"])
                        events, values = values[:n], values[n:]
                    elif kind == "review" and channel != "parameter":
                        events = [values.pop(0)]
                    else:
                        events, values = values, []
                    row["channels"][channel] = events
                    row["trace"]["events"][channel] = [
                        {"id" if kind == "count" else "value": v, "raw": "fixture"}
                        for v in ([events] if kind == "text" else events)
                    ]
                self.assertEqual(values, [])
                with self.subTest(key=key):
                    self.assertEqual(methods.extract(key, case, "fixture", row), case["expected"])
                    for invalid in (
                        dict(row, case="wrong"),
                        dict(row, commit="other"),
                        dict(row, trace={}),
                        dict(row, channels={}),
                    ):
                        with self.assertRaises(ValueError):
                            methods.extract(key, case, "fixture", invalid)
                    if "review" in case["channels"].values():
                        with self.assertRaises(ValueError):
                            methods.extract(key, case, "fixture", dict(row, reason=""))
                    for channel, kind in case["channels"].items():
                        bad = deepcopy(row)
                        if kind == "text":
                            bad["channels"][channel] = "other"
                        else:
                            bad["channels"][channel].append("extra")
                        with self.assertRaises(ValueError):
                            methods.extract(key, case, "fixture", bad)
                        bad = deepcopy(row)
                        del bad["trace"]["events"][channel]
                        with self.assertRaises(ValueError):
                            methods.extract(key, case, "fixture", bad)
                path.unlink()
                run.write(path, row)
                target = dict(
                    window=row["trace"]["window"], complete=True, source="recipient", channels=row["channels"]
                )
                targets[key] = target
                for bad in (
                    dict(target, complete=False),
                    dict(target, window={}),
                    dict(target, channels={channel: ["extra"]}),
                    None,
                ):
                    with self.assertRaises(ValueError):
                        methods.confirm(row, bad, folder.name)
                with self.assertRaises(ValueError):
                    methods.confirm(row, target, "other-run")
            receiver = folder / "receiver.json"
            run.write(receiver, targets)
            with self.assertRaises(ValueError):
                probes.assess(folder, cases, "fixture")
            report = probes.assess(folder, cases, "fixture", receiver_sha=run.digest(receiver))
            self.assertEqual(report["counts"], {"match": 164, "open": 44})
            self.assertEqual(report["pairs"], {"match": 82, "open": 22})
            self.assertFalse(report["release"])

    def test_lab_pairs(self):
        import probes

        cases = probes.plan()
        self.assertEqual(len(cases), 208)
        self.assertEqual({v["field"] for v in cases.values()}, {f"{i:02}" for i in range(1, 13)})
        for key, row in cases.items():
            with self.subTest(key=key):
                self.assertEqual(probes.judge(row["expected"], row["expected"]), "match")
                self.assertEqual(probes.judge(row["expected"], row["expected"] + ["unexpected"]), "fail")
                self.assertEqual(probes.judge(row["expected"], None), "open")
        with self.assertRaises(ValueError):
            probes.judge([1], [True])

    def test_unbound_lab_values(self):
        import probes

        cases = probes.plan()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            folder = Path(tmp)
            probes.methods.prepare(folder, cases, "fixture")
            path = folder / "plan.json"
            plan = run.read(path)
            for key, case in cases.items():
                if case["source"] in probes.methods.SUITES:
                    path.unlink()
                    run.write(path, dict(plan, measurements={**plan["measurements"], key: "ab" * 32}))
                    with self.assertRaises(ValueError):
                        probes.assess(folder, cases, "fixture")

    def test_lab_evidence(self):
        import probes

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cases = probes.plan()
            run.write(folder / "plan.json", dict(commit="test", cases=cases))
            first, second, third = list(cases)[:3]
            artifact = folder / "sample"
            artifact.write_text("synthetic trace")
            digest = run.digest(artifact)
            artifact = artifact.rename(folder / digest)
            rows = {
                first: dict(values=cases[first]["expected"], proof=digest),
                second: dict(values=cases[second]["expected"], proof=None),
                third: dict(values=["unexpected"], proof=None),
            }
            run.write(folder / "observations.json", rows)
            with self.assertRaises(ValueError):
                probes.assess(folder, cases, "test")
            with tempfile.TemporaryDirectory() as dest:
                guided = Path(dest)
                probes.methods.prepare(guided, cases, "test")
                plan = guided / "plan.json"
                header = run.read(plan)
                for field in ("guided", "measurements"):
                    plan.unlink()
                    run.write(plan, {k: v for k, v in header.items() if k != field})
                    with self.assertRaises(ValueError):
                        probes.assess(guided, cases, "test")
            with self.assertRaises(ValueError):
                probes.assess(folder, cases, "other")
            artifact.write_text("modified")
            with self.assertRaises(ValueError):
                probes.assess(folder, cases, "test")

    def test_inventory(self):
        self.assertEqual(len(self.cases), 1322)
        self.assertEqual(len(self.auto), 370)
        self.assertEqual(len(run.wanted_for("benchmark", self.cases)), 312)
        self.assertIn(self.entry["case"], self.cases)

    def test_manual(self):
        report = run.summarize(self.receipt, self.cases, [self.entry])
        self.assertEqual(report["counts"], {"open": 1322})
        self.assertFalse(report["release"])
        self.assertEqual(len(report["missing"]), 370)
        for changes in (
            dict(run="old"),
            dict(case="pytest/P32/complete"),
            dict(case="unknown"),
            dict(reason=""),
            dict(result="ok"),
        ):
            with self.assertRaises(ValueError):
                run.summarize(self.receipt, self.cases, [dict(self.entry, **changes)])
        with self.assertRaises(ValueError):
            run.summarize(self.receipt, self.cases, [self.entry] * 2)

    def test_dialog_requires_both(self):
        key = "Dialog/P22/help/1"
        for auto, manual, outcome in (
            ("pass", "open", "open"),
            ("open", "pass", "open"),
            ("pass", "pass", "pass"),
            ("fail", "pass", "fail"),
            ("pass", "fail", "fail"),
        ):
            r = run.summarize(
                dict(self.receipt, results={key: auto}),
                self.cases,
                [dict(self.entry, case=key, result=manual)],
                reviewed=True,
            )
            self.assertEqual(r["rows"][key]["result"], outcome)

    def test_model(self):
        spec = dict(model="model", model_digest="ab" * 32, quantization="Q4")
        item = dict(name="model", digest="ab" * 32, details=dict(quantization_level="Q4"))
        run.verify_model(spec, [item])
        for models in (
            [],
            [item, item],
            [dict(item, digest="bb" * 32)],
            [dict(item, details=dict(quantization_level="Q8"))],
        ):
            with self.assertRaises(ValueError):
                run.verify_model(spec, models)

    def test_cases(self):
        test = dict(nodeid="tests/test_confirmation.py::test_s6_p02_event[reject]", outcome="passed")
        summary = dict(passed=1, total=1, collected=2, deselected=1)
        raw = dict(summary=summary, tests=[test], exitcode=0)
        self.assertEqual(run.reconcile(raw, self.auto, 0), {"pytest/P02/reject": "pass"})
        for variant in (
            dict(raw, tests=[test, test]),
            dict(raw, exitcode=3),
            dict(raw, summary=dict(summary, total=True)),
            dict(raw, tests=[]),
            dict(raw, tests=[dict(test, nodeid="x::test_s6_p02_event[unknown]")]),
        ):
            with self.assertRaises(ValueError):
                run.reconcile(variant, self.auto, 0)
        skipped = deepcopy(raw)
        skipped["summary"] = dict(skipped=1, total=1, collected=1)
        skipped["tests"][0]["outcome"] = "skipped"
        self.assertEqual(run.reconcile(skipped, self.auto, 0)["pytest/P02/reject"], "open")


if __name__ == "__main__":
    unittest.main()
