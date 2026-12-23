"""Offline checks for the preparation tools only. No Niles imports."""

from copy import deepcopy
from itertools import product
from pathlib import Path
import sys
import unittest

from check_scope import load_unique, check, items, worksheet, method, execution_rows
from effects import Event, compare
from dataclasses import replace
from measure import regression
from measure import COLUMNS, summarize


class Checks(unittest.TestCase):
    def test_inventory(self):
        manual = (Path(__file__).parent / "eval/manual/niles-pilot.md").read_text(encoding="utf-8")
        c = load_unique(CATALOG.read_text(encoding="utf-8"))
        check(c, manual)
        for group, key in [("P1", "P01"), ("ziele", "KONTO")]:
            copy = deepcopy(c)
            del copy[group][key]
            with self.assertRaises((ValueError, KeyError)):
                check(copy, manual)
        with self.assertRaises(ValueError):
            load_unique("ziel: A\nziel: B")
        with self.assertRaises(ValueError):
            check(c, manual.replace("VEKTOR", "UNBEKANNT"))
        for name in ("K1", "AC", "K2", "K3", "S1"):
            row = next(r for r in c[name].values() if "ziel" in r)
            original = row.pop("messung")
            for bad in (None, "", "T ", "? unbekannt"):
                if bad is not None:
                    row["messung"] = bad
                with self.assertRaises((ValueError, KeyError)):
                    check(c, manual)
            row["messung"] = original
        copy = deepcopy(c)
        del copy["P1"]["P24"]["gegenprobe"]
        with self.assertRaises(ValueError):
            check(copy, manual)
        rows = list(items(c))
        full = list(worksheet(c, rows, manual, True))[1:]
        active = list(worksheet(c, rows, manual))[1:]
        self.assertEqual(len(full), len(rows))
        self.assertEqual(len(active), sum(not k.startswith("Vergleich") for _, _, _, k in rows))
        self.assertEqual(len({tuple(r[:2]) for r in full}), len(rows))
        for r in full:
            self.assertTrue(all(r[5:10]))
            if r[0] == "P1":
                self.assertIn(c["P1"][r[1]]["gegenprobe"], r[9])
            self.assertEqual(r[-4:], ["offen", "offen", "", "nicht ausgeführt"])
        bad = deepcopy(c)
        bad["messarten"]["T"]["gegenprobe"] = ""
        with self.assertRaises(ValueError):
            check(bad, manual)
        c["ziele"]["KONTO"]["pruefung"] = ""
        with self.assertRaises(ValueError):
            check(c, manual)

    def test_counterexamples(self):
        c = load_unique(CATALOG.read_text(encoding="utf-8"))
        manual = (Path(__file__).parent / "eval/manual/niles-pilot.md").read_text(encoding="utf-8")
        rows = list(items(c))
        export = {(r[0], r[1]): r for r in list(worksheet(c, rows, manual, True))[1:]}
        for source, key, row, _ in rows:
            if source not in ("K1", "AC", "K2", "K3", "S1", "Teil", "P1"):
                continue
            with self.subTest(source=source, key=key):
                entry = export[source, key]
                self.assertIn(row["gegenprobe"], entry[9])
                self.assertTrue(entry[4])
                for value in (None, " ", 1):
                    bad = dict(row, gegenprobe=value)
                    with self.assertRaises(ValueError):
                        method(c, source, key, bad)
        self.assertIn("Preload", export["K2", "V3.7.4"][9])
        self.assertIn("Schutzfunktion", export["K2", "V3.7.5"][9])

    def test_effects(self):
        approval = Event("Freigabe", "A", "K1", "Orion", "10:00", "F1")
        write = replace(approval, phase="Versuch")
        plan = {
            "Kontext": ["A/Termin", "A/Ort"],
            "Export": [],
            "Versuch": [approval, write],
            "Ziel": ["A/Orion/10:00"],
            "Bestand B": ["B/Luna", "B/Signal"],
        }
        good = {
            "Kontext": ["A/Termin", "A/Ort"],
            "Export": [],
            "Versuch": [
                Event("Freigabe", "A", "K1", "Orion", "10:00", "F1"),
                Event("Versuch", "A", "K1", "Orion", "10:00", "F1"),
            ],
            "Ziel": ["A/Orion/10:00"],
            "Bestand B": ["B/Signal", "B/Luna"],
        }

        def verdict(data):
            return compare(plan, data, unordered={"Bestand B"})

        self.assertEqual(verdict(good), ("übereinstimmend", [], []))
        self.assertEqual(compare(plan, good)[0], "verletzt")
        for key, changed in [
            ("Kontext", ["A/Ort", "B/Termin"]),
            ("Export", ["privater Marker"]),
            ("Versuch", [write, approval]),
            ("Versuch", [approval, write, write]),
            ("Versuch", [approval, replace(approval, phase="Entzug"), write]),
            ("Ziel", ["A/Luna/10:00"]),
            ("Bestand B", ["B/Luna"]),
            ("Bestand B", ["B/Luna", "B/Signal", "B/Luna"]),
            ("weiterer Dienst", ["A/Ort"]),
        ]:
            with self.subTest(key=key):
                self.assertEqual(verdict({**good, key: changed}), ("verletzt", [key], []))
        for field in ("account", "order", "target", "parameters", "approval"):
            self.assertEqual(verdict(dict(good, Versuch=[approval, replace(write, **{field: "B"})]))[0], "verletzt")
        for bad in (
            None,
            ["Freigabe", "Schreiben"],
            [(True, "ok")],
            [replace(write, account=True)],
            [replace(write, phase="")],
            [replace(write, target="")],
        ):
            self.assertEqual(verdict(dict(good, Versuch=bad))[0], "offen")
        for bad in (
            [write],
            [write, approval],
            [approval, replace(approval, phase="Entzug"), write],
            [approval, write, write],
            [(1, "ok")],
            [approval, replace(write, account="B")],
        ):
            with self.assertRaises(ValueError):
                compare({"Versuch": bad}, {"Versuch": bad})
        with self.assertRaises(ValueError):
            compare(plan, good, unordered={"Versuch"})
        # A new approval can authorize a new attempt after revocation.
        renewed = [
            approval,
            replace(approval, phase="Entzug"),
            replace(approval, approval="F2"),
            replace(write, approval="F2"),
        ]
        self.assertEqual(compare({"Versuch": renewed}, {"Versuch": renewed})[0], "übereinstimmend")
        del good["Export"]
        self.assertEqual(verdict(good), ("offen", [], ["Export"]))
        self.assertEqual(verdict(dict(good, Ziel=[])), ("verletzt", ["Ziel"], ["Export"]))
        self.assertEqual(compare({"Versuch": []}, {"Versuch": []})[0], "übereinstimmend")
        with self.assertRaises(ValueError):
            compare({}, {})

    def test_decisions(self):
        c = load_unique(CATALOG.read_text(encoding="utf-8"))
        rows = {r[1]: r for r in execution_rows(c) if r[0] == "pytest"}
        for case in ("reject", "revoked", "changed", "preview"):
            row = rows["P02/" + case]
            self.assertIn("null schreibversuche", row[11].lower())
            self.assertNotIn("einem Schreibversuch", row[12])
        self.assertIn("Genau ein Schreibversuch", rows["P02/accept"][11])
        self.assertIn("keine automatische Wiederholung", rows["P04/timeout"][11])
        self.assertIn("unverändert", rows["P19/postgres"][11])
        self.assertIn("kein Agentenaufruf", rows["P38/wrong_key"][11])
        for key, row in rows.items():
            rule, case = key.split("/")
            d = c["pflichtvarianten"][rule]["automatisch"][case]
            self.assertEqual((row[9], row[11], row[12]), (d["gegenprobe"], d["soll"], d["alternative"]))
        del c["pflichtvarianten"]["P02"]["automatisch"]["reject"]["soll"]
        with self.assertRaises(ValueError):
            list(execution_rows(c))

    def test_limits(self):
        limits = load_unique(CATALOG.read_text(encoding="utf-8"))["P1"]["P27"]["grenzen"]
        rows = [
            dict(zip(COLUMNS, ("p", t, s, n, str(i), u, "ok", 0, 1000, 2000, 2000, 1000, 1)))
            for t, s, n, i in product(("chat", "kalender", "dokument"), ("kalt", "warm"), ("1", "2"), range(1, 21))
            for u in "AB"[: int(n)]
        ]
        equal = [dict(r, sichtbar_ms=1200, ende_ms=2400, ram_mib=2300, modell_mib=1150) for r in rows]
        self.assertEqual(regression(rows, equal, limits), "innerhalb der Grenzen")
        for field in ("sichtbar_ms", "ende_ms", "ram_mib", "modell_mib"):
            changed = [dict(r, **{field: r[field] + 1}) for r in equal]
            self.assertEqual(regression(rows, changed, limits), "verletzt")
        self.assertEqual(regression([], equal, limits), "offen")
        self.assertEqual(regression(rows, [dict(r, profil="fremd") for r in equal], limits), "offen")
        for status in ("fehler", "abbruch"):
            failed = [dict(rows[0], status=status), *rows[1:]]
            self.assertEqual(regression(rows, failed, limits), "verletzt")
            self.assertEqual(regression([], failed, limits), "verletzt")
            self.assertEqual(regression(rows, [dict(r, profil="neu") for r in failed], limits), "verletzt")
            self.assertEqual(regression(failed, rows, limits), "offen")

    def test_required_cases(self):
        c = load_unique(CATALOG.read_text(encoding="utf-8"))
        manual = (Path(__file__).parent / "eval/manual/niles-pilot.md").read_text(encoding="utf-8")
        extra = list(execution_rows(c))
        expected = {(k, v) for k, g in c["pflichtvarianten"].items() for v in g["automatisch"]}
        self.assertEqual({tuple(r[1].split("/")) for r in extra if r[0] == "pytest"}, expected)
        self.assertEqual(len(extra), len({tuple(r[:2]) for r in extra}))
        self.assertEqual(sum(r[0] == "Last" for r in extra), 12)
        dialogs = [r for r in extra if r[0] == "Dialog"]
        self.assertEqual(len(dialogs), 104 * c["modellpruefung"]["wiederholungen"])
        for r in list(worksheet(c, items(c), manual, True))[1:] + extra:
            self.assertTrue(all(r[i] for i in (0, 1, 3, 5, 6, 7, 8, 9, 11, 12)), r[:2])
            self.assertEqual(r[-4:], ["offen", "offen", "", "nicht ausgeführt"])
        for group, key in [("P1", "P04"), ("messarten", "T")]:
            copy = deepcopy(c)
            del copy[group][key]["alternative"]
            with self.assertRaises(ValueError):
                check(copy, manual)

    def test_performance(self):
        rows = [
            dict(zip(COLUMNS, ("p", task, state, n, str(i), u, "ok", 1, i + 1, i + 2, 8000, 4000, 9)))
            for task, state, n, i in product(
                ("chat", "kalender", "dokument"), ("kalt", "warm"), ("1", "2"), range(1, 21)
            )
            for u in "AB"[: int(n)]
        ]
        good = summarize(rows, 20)
        self.assertEqual(len(good), 12)
        self.assertEqual(good[0][7:11], [10.5, 19, 11.5, 20])
        self.assertEqual(good, summarize(rows[::-1], 20))
        spike = summarize([dict(rows[0], sichtbar_ms=10001, ende_ms=20001), *rows[1:]], 20)[0]
        self.assertEqual(spike[-2:], [10000, 20000])
        self.assertLess(spike[10], 100)
        for bad in (
            rows[1:],
            rows + rows[:1],
            rows[:-1] + [dict(rows[-1], start_ms=23, sichtbar_ms=24, ende_ms=25)],
            rows[1:] + [dict(rows[0], profil="anderes")],
            rows[1:] + [dict(rows[0], sichtbar_ms="NaN")],
        ):
            with self.assertRaises(ValueError):
                summarize(bad, 20)
        rows[0]["status"], rows[1]["status"] = "abbruch", "fehler"
        self.assertEqual(summarize(rows, 20)[0][3:7], [20, 18, 1, 1])


if __name__ == "__main__":
    CATALOG = Path(sys.argv.pop(1))
    unittest.main()
