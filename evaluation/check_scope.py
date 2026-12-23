"""Offline completeness checks. No application import or test discovery."""

import argparse
import ast
import csv
import hashlib
import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path

import yaml
from measure import GROUPS


class Unique(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=True) for k, _ in node.value]
        if len(set(keys)) != len(keys):
            raise ValueError(f"Doppelter YAML-Schlüssel bei Zeile {node.start_mark.line + 1}")
        return super().construct_mapping(node, deep=deep)


def load_unique(text):
    """Use only the safe constructors and reject repeated YAML keys."""
    loader = Unique(text)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def targets(row):
    z = row["ziel"]
    return {z} if isinstance(z, str) else set(z)


def procedures(manual):
    section = manual.split("## Verfahrensübersicht für alle Produktregeln\n", 1)[1]
    return section.split("\n## ", 1)[0].splitlines()


def check(catalog, manual):
    rules, goals = set(), set()
    for line in procedures(manual):
        if not line.startswith("| ") or line.startswith("| Ablauf |"):
            continue
        _, name, refs, action, observation, fault, _ = line.split("|")
        if not all(x.strip() for x in (name, refs, action, observation, fault)):
            raise ValueError(f"Unvollständige Zeile: {name}")
        for ref in refs.split():
            if ref.isdigit():
                key = "P" + ref
                rules.add(key)
                goals.update(targets(catalog["P1"][key]))
            else:
                goals.add(ref)
    for label, found in (("P1", rules), ("ziele", goals)):
        delta = found.symmetric_difference(catalog[label])
        if delta:
            raise ValueError(f"{label} abweichend: {sorted(delta)}")
    for key, goal in catalog["ziele"].items():
        if not goal["pruefung"].strip() or not goal["soll"].strip() or goal["feld"] not in catalog["felder"]:
            raise ValueError(key)
    for group in [*catalog["pflichtvarianten"].values(), catalog["modellpruefung"]]:
        if not set(group["regeln"]) <= rules or not targets(group) <= goals:
            raise ValueError(group)
    for source, key, row, kind in items(catalog):
        method(catalog, source, key, row)
    return goals


def method(c, source, key, row):
    if source in ("K1", "AC", "K2", "K3", "S1", "Teil", "P1"):
        if not isinstance(row.get("gegenprobe"), str) or not row["gegenprobe"].strip():
            raise ValueError(f"Gegenprobe fehlt: {source}/{key}")
    if source == "Teil":
        parent = key.split("/")[0]
        code = next(c[g][parent]["messung"].split()[0] for g in ("K1", "AC", "K2", "K3", "S1") if parent in c[g])
        focus = row["umfang"]
    elif source == "P1":
        if not row.get("alternative", "").strip():
            raise ValueError(f"Zulässige Alternative fehlt: {key}")
        code, focus = "P", c["pflichtvarianten"].get(key, {}).get("messpunkt", row["weg"])
    elif source == "R":
        code, focus = "D", row["grundlage"] + " · " + row["offen"]
    elif source == "varianten":
        code, focus = "M", row["regel"]
    elif source == "S2":
        code, focus = "S", row["umfang"]
    elif source == "MCP":
        code, focus = "S", key
    else:
        code, _, focus = row.get("messung", "").partition(" ")
        if code in ("P", "S"):
            raise ValueError(key)
    recipe = c["messarten"].get(code, {})
    if not focus.strip() or not all(recipe.get(k, "").strip() for k in ("ablauf", "gegenprobe", "alternative")):
        raise ValueError(f"Unvollständige Messung: {source}/{key}")
    return code, focus, recipe


def worksheet(c, rows, manual, compare=False):
    yield [
        "Quelle",
        "ID",
        "Art",
        "Ziele",
        "Fundstelle",
        "Messart",
        "Messpunkt",
        "Verfahren",
        "Zielprüfung",
        "Gegenprobe",
        "Variante",
        "Soll",
        "Zulässige Alternative",
        "Geltung",
        "Bereitschaft",
        "Beleg",
        "Ergebnis",
    ]
    for source, key, row, kind in rows:
        if not compare and kind.startswith("Vergleich"):
            continue
        code, focus, recipe = method(c, source, key, row)
        goals = sorted(targets(row))
        ref = c["quellen"].get("K1" if source == "AC" else source, "")
        if source == "MCP":
            path, line = key.rsplit("/", 1)[0].split("#")
            ref = c["quellen"]["S2"].replace("/tree/", "/blob/") + "/" + path + ".mdx#" + line
        if source == "S1" and "anker" in row:
            ref += "#" + row["anker"]
        action, fault = recipe["ablauf"], recipe["gegenprobe"]
        if source == "Teil":
            parent = key.split("/")[0]
            group = next(g for g in ("K1", "AC", "K2", "K3", "S1") if parent in c[g])
            ref = c["quellen"]["K1" if group == "AC" else group]
        if "gegenprobe" in row:
            fault = row["gegenprobe"]
        variant = ""
        if source == "P1":
            records = [line.split("|") for line in procedures(manual) if line.startswith("| ")]
            matched = [r for r in records if key[1:] in r[2].split()]
            action = " / ".join(" ".join(v.strip() for v in r[1:2] + r[3:5]) for r in matched)
            fault = row["gegenprobe"] + " / " + " / ".join(r[5].strip() for r in matched)
            if not action or not fault:
                raise ValueError(key)
            if key in c["pflichtvarianten"]:
                group = c["pflichtvarianten"][key]
                variant = "Manuell: " + group["manuell"]
        tests = " / ".join(g + " – " + c["ziele"][g]["pruefung"] for g in goals)
        scope = " · ".join(str(row[k]) for k in ("umfang", "abweichung", "offen") if k in row)
        if scope and scope != focus:
            action = scope + " / " + action
        yield [
            source,
            key,
            kind,
            " ".join(goals),
            ref,
            code,
            focus,
            action,
            tests,
            fault,
            variant,
            row.get("regel") or " / ".join(c["ziele"][g]["soll"] for g in goals),
            row.get("alternative", recipe["alternative"]),
            "offen",
            "offen",
            "",
            "nicht ausgeführt",
        ]


def execution_rows(c):
    """Expand mandatory cases from the catalog and the packaged dialog dataset."""
    pending = ["offen", "offen", "", "nicht ausgeführt"]
    for rule, group in c["pflichtvarianten"].items():
        for case, decision in group["automatisch"].items():
            if any(
                not isinstance(decision.get(k), str) or not decision[k].strip()
                for k in ("soll", "alternative", "gegenprobe")
            ):
                raise ValueError(f"Unvollständige Erwartung {rule}/{case}")
            yield [
                "pytest",
                rule + "/" + case,
                "technischer Anteil",
                " ".join(sorted(targets(group))),
                "tests/",
                "P",
                group["messpunkt"],
                "pytest -k test_s6_" + rule.lower(),
                group["risiko"],
                decision["gegenprobe"],
                case,
                decision["soll"],
                decision["alternative"],
                *pending,
            ]
    cases = json.loads((Path(__file__).resolve().parents[1] / "tests/evals/s6_cases.json").read_text(encoding="utf-8"))
    model = c["modellpruefung"]
    if {r["rule"] for r in cases} != set(model["regeln"]) or model["wiederholungen"] < 1:
        raise ValueError("Unvollständige Modellgruppen")
    for case in cases:
        for repeat in range(1, model["wiederholungen"] + 1):
            rule = case["rule"]
            yield [
                "Dialog",
                f"{rule}/{case['id']}/{repeat}",
                "lokal mit Handurteil",
                " ".join(sorted(targets(model) & targets(c["P1"][rule]))),
                "tests/evals/s6_cases.json",
                "M",
                model["messpunkt"],
                " → ".join(case["input"]),
                model["akzeptanz"],
                c["P1"][rule]["gegenprobe"],
                str(repeat),
                case["expect"],
                c["messarten"]["M"]["alternative"],
                *pending,
            ]
    r = c["P1"]["P27"]
    limits = r["grenzen"]
    limit_text = (
        f"{limits['runden']} Runden, kein Fehler oder Abbruch, p95 höchstens "
        f"+{limits['p95_prozent']} %, Speicherspitzen höchstens +{limits['speicher_prozent']} %."
        " Ohne vergleichbare Referenz nur Messung."
    )
    for group in GROUPS:
        yield [
            "Last",
            "P27/" + "/".join(group),
            "je Profil",
            " ".join(sorted(targets(r))),
            "measure.py",
            "T",
            "Erstes Zeichen, Ende, Speicher, Token, Fehler und Abbrüche",
            "Abschnitt 6.8 pro Modellprofil",
            r["regel"],
            r["gegenprobe"],
            " / ".join(group),
            limit_text,
            r["alternative"],
            *pending,
        ]


def items(c):
    for source in ("K1", "AC", "K2", "K3", "S1", "P1", "R", "varianten"):
        for key, row in c[source].items():
            if "ziel" not in row:
                if not (row.get("aus") or row.get("quelle")):
                    raise ValueError(key)
                continue
            yield source, key, row, "bedingt" if "offen" in row else "prüfen"
            if source in ("K1", "K2", "K3", "AC", "S1"):
                for suffix, part in c["teile"].get(key, {}).items():
                    yield "Teil", f"{key}/{suffix}", part, "Teilnachweis"
    s = c["S2"]
    for group in ("rollen", "rollenzuordnung"):
        for name, row in s[group].items():
            if "ziel" not in row and row.get("grund") in c["gruende"]:
                continue
            yield "S2", group + "/" + name, row, "Rolle prüfen"
    yield "S2", "profilnachweis", s["profilnachweis"], "je Gegenstelle"
    revision = s["rollen"]["mitgelieferte_server"]["erwartet_mit_niles"]
    for rev, documents in s["fundstellen"].items():
        for doc, row in documents.items():
            for kind, lines in row.items():
                if kind != "ziel":
                    for line in lines:
                        scope = "Profil" if rev == revision else "Vergleich"
                        yield "MCP", f"{rev}/{doc}#L{line}/{kind}", row, f"{scope} · {kind}"


def technical_nodes(repo):
    """Derive exact node IDs once from the checked source tree."""
    nodes = {}
    for file in (repo / "tests").rglob("test_*.py"):
        data = file.read_text(encoding="utf-8")
        if "def test_s6_p" not in data:
            continue
        for fn in ast.parse(data).body:
            if not getattr(fn, "name", "").startswith("test_s6_p"):
                continue
            parts = fn.name.split("_", 3)
            params = [
                ast.literal_eval(d.args[1])
                for d in reversed(fn.decorator_list)
                if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "parametrize"
            ]
            cases = ["-".join(values) for values in itertools.product(*params)] if params else [parts[-1]]
            for case in cases:
                node = file.relative_to(repo).as_posix() + "::" + fn.name + (f"[{case}]" if params else "")
                if node in nodes:
                    raise ValueError("Doppelte Testkennung")
                nodes[node] = f"pytest/{parts[2].upper()}/{case}"
    return nodes


def test_index(repo, c):
    variants = defaultdict(list)
    for value in technical_nodes(repo).values():
        _, rule, case = value.split("/")
        variants[rule].append(case)
    if set(variants) != set(c["pflichtvarianten"]):
        raise ValueError("Fehlende oder unbekannte Testgruppe")
    for key, cases in variants.items():
        if len(set(cases)) != len(cases) or sorted(cases) != sorted(c["pflichtvarianten"][key]["automatisch"]):
            raise ValueError(f"Abweichende Varianten: {key}")
    local = repo / "tests/evals"
    cases = json.loads((local / "s6_cases.json").read_text(encoding="utf-8"))
    ids = {row["id"] for row in cases}
    if (
        not cases
        or len(ids) != len(cases)
        or any(
            not row["expect"] or not row["input"] or row["rule"] not in c["modellpruefung"]["regeln"] for row in cases
        )
    ):
        raise ValueError("Modellfälle unvollständig")
    funcs = ast.parse((local / "s6_local.py").read_text(encoding="utf-8")).body
    (fn,) = [f for f in funcs if getattr(f, "name", "") == "test_s6_dialog"]
    (repeat,) = [ast.literal_eval(d.args[1]) for d in fn.decorator_list if d.args[0].value == "repeat"]
    if repeat != list(range(1, c["modellpruefung"]["wiederholungen"] + 1)):
        raise ValueError("Abweichende Wiederholungen")
    print("Patchvarianten", sum(map(len, variants.values())), "Dialoge", len(ids), "je", len(repeat))


def section_hashes(catalog):
    return {
        key: hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()
        for key, value in catalog.items()
    }


def review_delta(old, new):
    for group in sorted(old.keys() | new.keys()):
        if old.get(group) == new.get(group):
            continue
        a, b = old.get(group, {}), new.get(group, {})
        if not isinstance(a, dict) or not isinstance(b, dict):
            print("changed", group)
            continue
        for key in sorted(a.keys() | b.keys(), key=str):
            if key not in b or key not in a or a[key] != b[key]:
                print("removed" if key not in b else "added" if key not in a else "changed", group, key)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--repo", type=Path, help="Quellbaum mit angewandtem Patch")
    parser.add_argument("--csv", type=Path, help="Neues Arbeitsblatt, überschreibt keine Datei")
    parser.add_argument("--vergleich", action="store_true", help="Auch abweichende MCP-Fundstellen ausgeben")
    parser.add_argument("--previous", type=Path, help="Freigegebener Vorgängerkatalog für die Änderungsprüfung")
    parser.add_argument("--candidate", type=Path, help="Neue Vergleichsdatei zur Prüfung. Erfordert --previous.")
    args = parser.parse_args()
    base = Path(__file__).parent
    c = load_unique(args.catalog.read_text(encoding="utf-8"))
    if args.previous:
        prior = load_unique(args.previous.read_text(encoding="utf-8"))
        review_delta(prior, c)
    reviewed = json.loads((base / "scope.lock").read_text(encoding="utf-8"))
    current = section_hashes(c)
    changed = sorted(k for k in current.keys() | reviewed.keys() if current.get(k) != reviewed.get(k))
    if args.candidate:
        if not args.previous or args.csv or section_hashes(prior) != reviewed:
            parser.error("Geschützten Vorgängerkatalog angeben. Kein CSV-Export für einen Entwurf.")
        with args.candidate.open("x", encoding="utf-8") as file:
            json.dump(current, file, indent=2)
            file.write("\n")
        print("Nur Entwurf. Keine Freigabe und kein Prüflauf.")
        return
    if changed:
        raise ValueError(f"Fachliche Änderung noch nicht übernommen: {changed}")
    manual = (base / "eval/manual/niles-pilot.md").read_text(encoding="utf-8")
    goals = check(c, manual)
    rows = list(items(c))
    keys = {(s, k) for s, k, _, _ in rows}
    if len(keys) != len(rows) or any(not targets(r) or targets(r) - goals for _, _, r, _ in rows):
        raise ValueError("Mehrdeutige Fundstelle oder fehlendes Ziel")
    for name, digest in json.loads((base / "stand.json").read_text()).items():
        if name.startswith("tests/"):
            if not args.repo:
                continue
            p = args.repo / name
        else:
            p = args.catalog if name == "Katalog" else base / name
        if hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Stand geändert: {name}. Diff prüfen und Referenz vorher neu bestätigen.")
    if args.repo:
        test_index(args.repo, c)
    extra = list(execution_rows(c))
    if len({tuple(r[:2]) for r in extra}) != len(extra) or any(not all(r[:13]) for r in extra):
        raise ValueError("Fehlende oder doppelte Pflichtvariante")
    if args.csv:
        with args.csv.open("x", encoding="utf-8-sig", newline="") as out:
            w = csv.writer(out, delimiter=";")
            w.writerows(worksheet(c, rows, manual, args.vergleich))
            w.writerows(extra)
    print("Gesamtbestand einschließlich Vergleich", dict(Counter(s for s, *_ in rows)))
    if args.csv:
        print(
            "Exportierte Zeilen",
            len(extra) + sum(args.vergleich or not kind.startswith("Vergleich") for *_, kind in rows),
        )
    print("Nur Struktur geprüft.")


if __name__ == "__main__":
    main()
