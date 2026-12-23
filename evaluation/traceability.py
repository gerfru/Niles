"""Derive a bidirectional index without granting or transferring verdicts."""

import json
import re
from collections import defaultdict

import criterion_links
import gaps
import probes
import run
from check_scope import items, load_unique, targets

STANDARDS = ("K1", "AC", "K2", "K3", "S1")


def reference(c, group, key):
    if group == "MCP":
        path, line = key.rsplit("/", 1)[0].split("#")
        file = path + ".mdx"
        url = c["quellen"]["S2"].replace("/tree/", "/blob/") + "/" + file + "#" + line
        return url, c["sha256"]["S2"][file]
    if group == "P1":
        return c["basis"]["produkt"], None
    if group == "R":
        return key.split(".")[0] + " · " + c[group][key]["grundlage"], None
    if group == "varianten":
        return "Qualitätsmodell " + c["basis"]["qualitaetsmodell"] + " · " + key, None
    if group == "S1":
        anchor = c[group][key].get("anker") or "cc" + key.split(".")[-1]
        return c["quellen"][group] + "#" + anchor, None
    if group == "S2":
        return c["quellen"]["S2"], None
    base = "K1" if group == "AC" else group
    if group == "K1":
        pattern = f"-C{int(key[1:].split('.')[0]):02d}-"
    elif group == "AC":
        pattern = "-Appendix-C_"
    elif group == "K2":
        pattern = "_en.json"
    else:
        pattern = "OSPS-" + key.split("-")[1] + ".yaml"
    (path,) = [p for p in c["sha256"][base] if pattern in p]
    repo, tree = c["quellen"][base].split("/tree/")
    root = repo + "/blob/" + tree.split("/")[0]
    return root + "/" + path, c["sha256"][base][path]


def check_criteria(c, groups):
    """Check structure only. A criterion never supplies evidence or a verdict."""
    run.require(set(groups) == {"ziele", "varianten", "P1", "R"})
    for group, records in groups.items():
        run.require(isinstance(records, dict) and records.keys() == c[group].keys())
        for key, criteria in records.items():
            if not isinstance(criteria, dict) or not criteria:
                raise ValueError(f"Fehlende Kriterien: {group}/{key}")
            seen = set()
            for code, text in criteria.items():
                run.require(isinstance(code, str) and re.fullmatch(r"C[0-9]{2,}", code))
                run.require(isinstance(text, str) and text.strip())
                normalized = " ".join(text.casefold().split())
                if normalized in seen:
                    raise ValueError(f"Doppeltes Kriterium: {group}/{key}/{code}")
                seen.add(normalized)


def index(c, report, lab, *, rows=None):
    criteria = load_unique((run.HERE / "criteria.yaml").read_text(encoding="utf-8"))
    check_criteria(c, criteria)
    sources = {}
    for paths in c["sha256"].values():
        run.require(paths and all(re.fullmatch(r"[a-f0-9]{64}", value) for value in paths.values()))
    run.require(set(c["felder"]) == {v["feld"] for v in c["ziele"].values()} | set(c["varianten"]))
    run.require(set(c["varianten"]) == {"04"})
    goals = {
        k: dict(field=v["feld"], requirement=v["soll"], procedure=v["pruefung"], sources=[], related_lab=[])
        for k, v in c["ziele"].items()
    }
    for key, goal in goals.items():
        goal["criteria"] = criteria["ziele"][key]
    parents = {}
    for group in STANDARDS:
        for key, row in c[group].items():
            run.require(key not in parents and len(row.keys() & {"aus", "ziel", "quelle"}) == 1)
            parents[key] = group
            if "ziel" not in row:
                link, digest = reference(c, group, key)
                reason = c["gruende"][row["aus"]] if "aus" in row else row["quelle"]
                run.require(reason)
                sources[group + "/" + key] = dict(
                    reason_id=row.get("aus"),
                    status="excluded" if "aus" in row else "retired",
                    reason=reason,
                    reference=link,
                    sha256=digest,
                )
    for key, parts in c["teile"].items():
        run.require(key in parents and "ziel" in c[parents[key]][key] and parts)
    for section in ("rollen", "rollenzuordnung"):
        for key, row in c["S2"][section].items():
            if "ziel" not in row:
                sources[f"S2/{section}/{key}"] = dict(
                    status="excluded", reason=c["gruende"][row["grund"]], scope=row["umfang"]
                )
    for group, key, row, status in items(c):
        uid = group + "/" + key
        parent = None
        base, original = group, key
        if group == "Teil":
            original = key.split("/")[0]
            base = parents[original]
            parent = base + "/" + original
            run.require(parent in sources)
        ref, digest = reference(c, base, original)
        run.require(uid not in sources and ref)
        if status.startswith("Vergleich"):
            run.require(uid not in report)
        else:
            run.require(uid in report and targets(row) == set(report[uid].split()))
        entry = dict(
            status=status,
            reference=ref,
            sha256=digest,
            parent=parent,
            goals=sorted(targets(row)),
            report_id=uid if uid in report else None,
        )
        if group in criteria:
            entry["criteria"] = criteria[group][key]
        for k in ("offen", "abweichung", "umfang", "aus", "regel", "messung", "gegenprobe", "grenzen"):
            if k in row:
                entry[k] = row[k]
        sources[uid] = entry
        for goal in entry["goals"]:
            goals[goal]["sources"].append(uid)
    run.require(all(v["sources"] for v in goals.values()))
    dependencies = defaultdict(list)
    for rule, children in run.dependencies().items():
        run.require(rule in report and children <= report.keys())
        for child in children:
            dependencies[child].append(rule)
    executions = {}
    for uid, refs in report.items():
        if uid in sources:
            continue
        kind, rule, _ = uid.split("/", 2)
        run.require(kind in ("Dialog", "pytest", "Last") and "P1/" + rule in sources)
        run.require(refs and set(refs.split()) <= goals.keys())
        executions[uid] = dict(rule="P1/" + rule, parents=sorted(dependencies[uid]), goals=refs.split())
    for uid, data in executions.items():
        for goal in data["goals"]:
            goals[goal].setdefault("executions", []).append(uid)
    for name, case in lab.items():
        goal = name.split(".")[0]
        if goal == "04":
            goal = "SERIE" if name.startswith("04.history.") else "RANG"
            run.require(goal in sources["varianten/04"]["goals"] and case["field"] == "04")
        else:
            run.require(goals[goal]["field"] == case["field"])
        goals[goal]["related_lab"].append(name)
    run.require(set(report) == set(executions) | {k for k, v in sources.items() if v.get("report_id")})
    if rows is None:
        rows, _ = run.inventory(details=True)
    mapping = criterion_links.build(criteria, executions, lab, rows)
    return dict(
        mapping=mapping,
        gaps=gaps.review(c, mapping),
        fields=c["felder"],
        sources=sources,
        goals=goals,
        executions=executions,
        lab={k: dict(field=v["field"], method=v["method"], source=v["source"]) for k, v in lab.items()},
    )


def main():
    rows, sheet = run.inventory(details=True)
    report = {key: row["Ziele"] for key, row in rows.items()}
    c = run.catalog()
    data = index(c, report, probes.plan(), rows=rows)
    data.update(
        observations_sha256=run.digest(run.HERE / "observations.yaml"),
        challenges_sha256=run.digest(run.HERE / "challenges.yaml"),
        inventory_sha256=run.digest(run.HERE / "inventory.yaml"),
        links_sha256=run.digest(run.HERE / "links.yaml"),
        criteria_sha256=run.digest(run.HERE / "criteria.yaml"),
        lab_sha256=run.digest(run.HERE / "probes.yaml"),
        methods_sha256=run.digest(run.HERE / "methods.yaml"),
        catalog_sha256=run.digest(run.HERE / "catalog.yaml"),
        sheet=sheet,
        baseline=c["basis"],
        cutoff=c["stichtag"],
        release=False,
    )
    print(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
