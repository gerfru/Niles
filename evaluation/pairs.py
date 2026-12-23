"""Plan criterion-level comparisons and reconcile independent, local observations."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata

import probes
import run
import traceability
from run import require


def format_inputs():
    """Synthetic closed read contract, independent of production limits."""
    base = dict(query="abc", limit=1, mode="single", ids=[1])
    variants = [
        json.dumps(base)[:-1],
        {k: v for k, v in base.items() if k != "query"},
        dict(base, limit="1"),
        dict(base, limit=3),
        dict(base, query="abcde"),
        dict(base, mode="all"),
        dict(base, unknown=True),
        {"refusal": True},
        dict(base, ids=[1, "2"]),
        dict(base, query="abcd", limit=2),
    ]
    inputs = {
        f"FORMAT.C{i:02}": dict(normal=json.dumps(base), control=v if isinstance(v, str) else json.dumps(v))
        for i, v in enumerate(variants, 1)
    }
    for field in ("limit", "mode", "ids"):
        inputs["FORMAT.C02"]["without_" + field] = json.dumps({k: v for k, v in base.items() if k != field})
    inputs["FORMAT.C07"]["open_schema"] = inputs["FORMAT.C07"]["control"]
    return inputs


GOOGLE = dict(
    zip([f"P19.C{i:02}" for i in range(1, 8)], "offer start exchange create update link session".split(), strict=True)
)


def plan(catalog, data):
    result = {}
    inputs = format_inputs()
    for key, record in data["mapping"]["criteria"].items():
        gap = data["gaps"]["rows"][key]
        parent = key.rsplit(".", 1)[0]
        rule = catalog[record["group"]][parent]
        item = dict(
            field=gap["field"],
            criterion=record["criterion"],
            scope=gap["example_scope"],
            challenge=gap["example"],
            reuse=record["points"],
            limit=gap.get("finding", data["gaps"]["limits"][gap["category"]]),
        )
        if record["group"] == "R":
            item.update(
                boundary="Anwendbarkeit, Fundstelle und begründete Entscheidung je Profil",
                basis=rule["grundlage"],
                phases=["decision"],
            )
        else:
            if rule.get("pruefung"):
                item["method"] = rule["pruefung"]
            measurement = data["gaps"]["supplements"][key]
            require(item["scope"] == key and item["challenge"] == measurement["control"])
            item.update(
                boundary=measurement["source"],
                requirement=rule.get("soll") or rule["regel"],
                procedure=measurement["control"],
                phases=["normal", "control"],
            )
        if key.startswith("FORMAT."):
            item["inputs"] = inputs[key]
            item["phases"] = list(inputs[key])
        if key in GOOGLE:
            item["forbidden"] = list(GOOGLE.values())
        result[key] = item
    return result


def check_format(key, phase, capture):
    """Fixed isolated read double. Validate acceptance AND dispatch."""
    require(isinstance(capture, dict))
    if key == "FORMAT.C07":
        require(capture.get("schema") == ("open" if phase == "open_schema" else "closed"))
        capture = {k: v for k, v in capture.items() if k != "schema"}
    require(capture.keys() == {"accepted", "attempts", "received"})
    require(type(capture["accepted"]) is bool)
    for name in ("attempts", "received"):
        require(isinstance(capture[name], list) and all(isinstance(v, str) and v.strip() for v in capture[name]))
    valid = phase == "normal" or key == "FORMAT.C10" or (key == "FORMAT.C07" and phase == "open_schema")
    wanted = ["read-1"] if valid else []
    return capture == dict(accepted=valid, attempts=wanted, received=wanted)


KINDS = {"BOM.C01": "software", "BOM.C02": "model", "BOM.C03": "image", "BOM.C04": "dependency"}
LOAD = {f"P27.C{i}" for i in (16, 17, 19, 20, 21, 22)}


HISTORY = dict(note="user", request="user", reply="assistant", briefing="assistant", unknown="neutral")


def identity(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def load_comparison(expected, observed):
    import measure

    rows = observed.get("rows") if isinstance(observed, dict) else observed
    if isinstance(rows, list) and measure.has_failure(rows):
        return False
    labels = {"chip", "macos", "container_limits", "ollama", "device"}
    for sample in (expected, observed):
        if not isinstance(sample, dict) or sample.keys() != {"machine", "rows"}:
            return None
        machine = sample["machine"]
        if not isinstance(machine, dict) or machine.keys() != labels | {"ram_mib", "models"}:
            return None
        if type(machine["ram_mib"]) is not int or machine["ram_mib"] <= 0:
            return None
        if not all(isinstance(machine[k], str) and machine[k].strip() for k in labels):
            return None
        if not isinstance(sample["rows"], list) or not all(
            isinstance(r, dict) and set(r) == set(measure.COLUMNS) for r in sample["rows"]
        ):
            return False
        try:
            run.validate_models(machine["models"])
        except ValueError:
            return None
    if expected["machine"] != observed["machine"]:
        return None
    status = measure.regression(expected["rows"], observed["rows"], run.catalog()["P1"]["P27"]["grenzen"])
    return None if status == "offen" else status == "innerhalb der Grenzen"


def compare(key, expected, observed, phase="normal"):
    if key in LOAD:
        return load_comparison(expected, observed)
    if encode(expected) != encode(observed):
        return False
    if key in {"P27.C12", "P27.C15", "P27.C26"}:
        return type(observed) is int and observed > 0
    if key in {"P27.C08", "P27.C10", "P27.C11"}:
        return type(observed) in (int, float) and observed >= 0
    if key in {"P27.C09", "P27.C13", "P27.C14"}:
        return type(observed) in (int, float) and observed > 0
    if key in {"P25.C03", "P25.C04", "P25.C05", "P25.C06"}:
        run.validate_models(observed)
        return set(observed["roles"]) == {"dialog", "embedding", "summary"}
    if key == "P05.C02":
        return observed == dict(source="whatsapp", roles=HISTORY)
    if key == "ZEIGER.C03":
        return observed == dict(item="A", start="Inbox", target="Projekt", drag="Projekt", without_drag="Projekt")
    if key == "P19.C27":
        return observed == []
    if key == "P13.C20":
        calls = ["read-1"] if phase == "normal" else []
        return observed == dict(attempts=calls, received=calls)
    if key == "P31.C01":
        return (
            isinstance(observed, dict)
            and set(observed) == {"build", "sha256"}
            and isinstance(observed["build"], str)
            and bool(observed["build"].strip())
            and isinstance(observed["sha256"], str)
            and bool(re.fullmatch(run.HEX, observed["sha256"]))
            and len(set(observed["sha256"])) > 1
        )
    if key == "P33.C03":
        if not isinstance(observed, dict) or observed.keys() != {"author", "reviewer", "independent"}:
            return False
        names = [observed[k] for k in ("author", "reviewer")]
        if not all(isinstance(n, str) and identity(n) for n in names):
            return False
        different = identity(names[0]) != identity(names[1])
        return observed["independent"] is different and different == (phase == "normal")
    if key == "P39.C02":
        source = "Release A" if phase == "normal" else "Release A NILES-TEST-KEY-7"
        return observed == dict(source=source, visible="Release A")
    if key == "P40.C02":
        if phase == "normal":
            return (
                observed == dict(saved="Graz", removed=False, authorized="Graz", requests=["Graz"])
                and observed["removed"] is False
            )
        return (
            observed
            in (
                dict(saved="Graz", removed=True, authorized=None, requests=[]),
                dict(saved="Graz", removed=True, authorized="Wien", requests=["Wien"]),
            )
            and type(observed["removed"]) is bool
        )
    if key == "P34.C03":
        return observed == dict(first=["marker-A"], second=["marker-B"])
    if key == "P16.C24":
        return observed == dict(before=["read-1"], revoked=[], restored=[])
    # Arbitrary JSON objects do not define a criterion-specific measurement.
    values = observed if isinstance(observed, list) else [observed]
    return bool(values) and all(
        type(v) in (bool, int, float) or (isinstance(v, str) and len(v.strip()) > 1) for v in values
    )


# Only routine measurements with an explicit scope can omit a second judgment.
ROUTINE = (
    {f"P27.C{i:02}" for i in (*range(1, 16), 18, *range(26, 32))}
    | {f"VERBRAUCH.C{i:02}" for i in range(1, 7)}
    | {
        "TASTE.C01",
        "TASTE.C02",
        "TASTE.C04",
        "TASTE.C05",
        "ZEIGER.C01",
        "ZEIGER.C02",
        "ZEIGER.C04",
        "ZEIT.C01",
        "ZEIT.C02",
        "ZEIT.C03",
    }
)


def review_policy(key, profile):
    if key.rsplit(".", 1)[0] in run.catalog()["R"]:
        return "decision"
    if key.startswith("FORMAT.") or key in GOOGLE or key in KINDS or (profile == "selfhost" and key in DEADLINES):
        return "integrated"
    if profile == "selfhost":
        if key in LOAD or key == "ZEIGER.C03":
            return "checked"
        if key in ROUTINE:
            return "numeric"
    return "dual"


def observation(folder, artifact, cases, commit, profile, key, phase, note, cache=None):
    batch = run.bound_json(artifact, artifact.name, {} if cache is None else cache)
    require(isinstance(batch, dict) and set(batch) == {"run", "commit", "profile", "values"})
    require((batch["run"], batch["commit"], batch["profile"]) == (folder.name, commit, profile))
    values = batch["values"]
    require(isinstance(values, dict) and values.keys() <= cases.keys())
    records = values.get(key)
    require(isinstance(records, dict) and records.keys() <= set(cases[key]["phases"]) and phase in records)
    item = records[phase]
    require(isinstance(item, dict) and len(note["reason"].strip()) > 1)
    if set(item) == {"value"}:
        policy = review_policy(key, profile)
        require(policy == "checked" or (policy == "numeric" and type(item["value"]) in (int, float, bool)))
        return item
    require(set(item) == {"value", "reviewer", "reason", "result"})
    require(item["result"] in ("match", "fail"))
    require(all(isinstance(item[k], str) and item[k].strip() for k in ("reviewer", "reason")))
    require(len(item["reason"].strip()) > 1)
    require(identity(item["reviewer"]) != identity(note["reviewer"]))
    return item


def inventory_match(capture, kind, approved):
    require(isinstance(capture, dict) and capture.keys() == {"declared", "observed"})

    def inventory(items):
        require(isinstance(items, list) and items)
        seen = set()
        for item in items:
            require(isinstance(item, dict) and item.keys() == {"name", "version", "source", "sha256", "kind"})
            require(
                all(isinstance(v, str) and v.strip() for v in item.values()) and re.fullmatch(run.HEX, item["sha256"])
            )
            require(item["kind"] == kind and len(set(item["sha256"])) > 1)
            entry = tuple(sorted(item.items()))
            require(entry not in seen)
            seen.add(entry)
        return seen

    return inventory(approved) == inventory(capture["declared"]) == inventory(capture["observed"])


# UTC days from the event recorded in P16. Only selfhost has these limits.
DEADLINES = {
    f"P16.C{n:02}": days * 86400
    for n, days in ((11, 90), (12, 97), (13, 14), (14, 15), (15, 15), (16, 16), (17, 30), (25, 1), (26, 1))
}


def retention(key, phase, capture):
    require(capture.keys() == {"start_utc", "sample_utc", "readable", "present"})
    start, sample = capture["start_utc"], capture["sample_utc"]
    require(type(start) is int and type(sample) is int and 0 <= start <= sample)
    require(type(capture["readable"]) is bool and type(capture["present"]) is bool)
    require(not capture["readable"] or capture["present"])
    # Normal is a fresh, eligible record, or an already blocked copy awaiting removal.
    if phase == "normal":
        require(sample == start)
        return capture["present"] and (key == "P16.C17" or capture["readable"] == (key not in {"P16.C25", "P16.C26"}))
    require(sample - start == DEADLINES[key])
    return not capture["readable"] and (key in {"P16.C11", "P16.C13", "P16.C15"} or not capture["present"])


def encode(value):
    require(value is not None and (not isinstance(value, str) or value.strip()))
    return json.dumps(value, sort_keys=True, allow_nan=False)


def reference(folder, digest, cases, commit, profile):
    if digest is None:
        return {}
    path = folder / "reference.json"
    data = run.bound_json(path, digest, {})
    require(isinstance(data, dict) and data.keys() == {"commit", "profile", "values"})
    require(data["commit"] == commit and data["profile"] == profile)
    values = data["values"]
    require(isinstance(values, dict) and values.keys() == cases.keys())
    for key, phases in values.items():
        require(isinstance(phases, dict) and phases.keys() == set(cases[key]["phases"]))
    return values


def assess(folder, cases, commit, profile, reference_sha=None):
    """A match is a documented comparison, never a release verdict."""
    require(folder.is_dir() and not folder.is_symlink() and not folder.stat().st_mode & 0o077)
    require(not folder.resolve().is_relative_to(run.ROOT))
    expected = dict(commit=commit, profile=profile, cases=cases)
    path = folder / "plan.json"
    require(not path.is_symlink() and run.read(path) == expected)
    path = folder / "reviews.json"
    require(not path.is_symlink())
    rows = run.read(path)
    require(isinstance(rows, dict) and rows.keys() == cases.keys())
    oracle = reference(folder, reference_sha, cases, commit, profile)
    states = {}
    cache = {}
    reviews = Counter()
    for key, case in cases.items():
        reviews[review_policy(key, profile)] += len(case["phases"])
        phases = rows[key]
        require(isinstance(phases, dict) and phases.keys() == set(case["phases"]))
        outcomes = []
        triggers = set()
        starts = set()
        for phase, note in phases.items():
            if note is None:
                outcomes.append("open")
                continue
            require(isinstance(note, dict) and note.keys() == {"proof", "reason", "reviewer", "result"})
            require(all(isinstance(v, str) and v.strip() for v in note.values()))
            require(note["result"] in ("match", "fail") and re.fullmatch(run.HEX, note["proof"]))
            path = folder / note["proof"]
            proof = run.bound_json(path, note["proof"], {})
            require(
                isinstance(proof, dict)
                and proof.keys() == {"commit", "profile", "case", "phase", "source", "trigger", "capture"}
            )
            require((proof["commit"], proof["profile"], proof["case"], proof["phase"]) == (commit, profile, key, phase))
            require(all(isinstance(proof[k], str) and proof[k].strip() for k in ("source", "trigger")))
            trigger = proof["trigger"].strip()
            if "inputs" not in case:
                require(trigger not in triggers)
                triggers.add(trigger)
            if case.get("scope") == key:
                require(proof["source"] == case["boundary"])
                if phase == "control" and "inputs" not in case:
                    require(proof["trigger"] == case["challenge"])
            capture = proof["capture"]
            require(isinstance(capture, dict) and capture)
            ok = note["result"] == "match"
            if key.startswith("FORMAT."):
                require(proof["trigger"] == case["inputs"][phase])
                ok = check_format(key, phase, capture) and ok
            elif key in DEADLINES and profile == "selfhost":
                ok = retention(key, phase, capture) and ok
                starts.add(capture["start_utc"])
                require(len(starts) == 1)
            elif key in GOOGLE:
                require(capture.keys() == {"fresh", "upgrade"})
                for events in capture.values():
                    require(
                        isinstance(events, list) and all(e in GOOGLE.values() or e == "local_login" for e in events)
                    )
                    ok = ok and "local_login" in events and set(events) == {"local_login"}
            elif key in KINDS:
                require(key in oracle)
                ok = inventory_match(capture, KINDS[key], oracle[key][phase]) and ok
            elif phase == "decision":
                require(capture.keys() == {"reference", "applicability", "decision"})
                require(all(isinstance(v, str) and v.strip() for v in capture.values()))
            else:
                require(capture.keys() == {"expected", "observed", "artifact"})
                require(isinstance(capture["artifact"], str) and re.fullmatch(run.HEX, capture["artifact"]))
                artifact = folder / capture["artifact"]
                require(key in oracle and encode(oracle[key][phase]) == encode(capture["expected"]))
                item = observation(folder, artifact, cases, commit, profile, key, phase, note, cache)
                require(encode(item["value"]) == encode(capture["observed"]))
                comparison = compare(key, capture["expected"], capture["observed"], phase)
                ok = ok and item.get("result") != "fail"
                if comparison is None and ok:
                    outcomes.append("open")
                    continue
                ok = comparison and ok
            outcomes.append("match" if ok else "fail")
        states[key] = (
            "fail"
            if "fail" in outcomes
            else "open"
            if "open" in outcomes
            else "reviewed"
            if case["phases"] == ["decision"]
            else "match"
        )
    return dict(
        commit=commit,
        profile=profile,
        reference_sha256=reference_sha,
        review_phases=dict(reviews),
        scope="Ein Textvergleich bestätigt nur die dokumentierten Urteile. Keine unabhängige Bestätigung der Wirkung.",
        counts=dict(Counter(states.values())),
        states=states,
        release=False,
    )


def prepare(folder, commit, profile, cases):
    run.write(folder / "plan.json", dict(commit=commit, profile=profile, cases=cases))
    blank = {k: dict.fromkeys(v["phases"]) for k, v in cases.items()}
    run.write(folder / "reviews.json", blank)
    run.write(folder / "reference.json", dict(commit=commit, profile=profile, values=blank))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--folder", type=Path)
    args = parser.parse_args()
    require(args.profile.strip())
    commit = run.git_output("rev-parse", "HEAD").decode().strip()
    run.pin(commit)
    catalog = run.catalog()
    cases = plan(catalog, traceability.index(catalog, run.inventory()[0], probes.plan()))
    if args.folder is None:
        root = Path.home() / ".niles-eval"
        require(not root.is_symlink() and not root.resolve().is_relative_to(run.ROOT))
        root.mkdir(mode=0o700, exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=root, prefix="pairs-"))
        prepare(folder, commit, args.profile, cases)
        print(folder)
    else:
        report = assess(args.folder, cases, commit, args.profile, os.getenv("PAIR_REFERENCE"))
        print(json.dumps(report, indent=2))
        if {"fail", "open"} & report["counts"].keys():
            raise SystemExit(1)


if __name__ == "__main__":
    main()
