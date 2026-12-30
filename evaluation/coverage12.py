"""One index over the existing evidence, never a second approval path."""

import hashlib
from collections import Counter
from field04 import contrasts


def worklist(items, proofs):
    groups = {}
    for item in items:
        key = item["id"]
        ref = proofs.get(key)
        deps = item["dependencies"]
        if deps:
            action = "dependencies"
        elif item["status"] == "fail":
            action = "investigate"
        elif ref:
            action = "review"
        elif key.startswith(("Dialog/", "pytest/", "Last/")):
            action = "measure"
        else:
            action = "clarify"
        identity = (action, ref or key, item["method"], item["expected"], item["control"], tuple(deps))
        group = groups.setdefault(
            identity, dict(action=action, evidence_ref=ref, ids=[], depends_on=deps, risk="unknown")
        )
        group["ids"].append(key)
    priority = ("investigate", "measure", "review", "clarify", "dependencies")
    return sorted(groups.values(), key=lambda g: priority.index(g["action"]))


def sample(results, seed):
    """One positive per rule, without weighting repeated trials more heavily."""
    groups = {}
    for key, state in sorted(results.items()):
        if state != "pass" or not key.startswith(("Dialog/", "pytest/")):
            continue
        case = key.rsplit("/", 1)[0] if key.startswith("Dialog/") else key
        rule = tuple(key.split("/")[:2])
        groups.setdefault(rule, {}).setdefault(case, key)

    def rank(case):
        return hashlib.sha256(f"{seed}:{case}".encode()).digest()

    return dict(seed=seed, ids=[cases[min(cases, key=rank)] for cases in groups.values()])


def index(catalog, rows):
    fields = {field: set() for field in catalog["felder"]}
    for key, row in rows.items():
        for goal in row["goals"].split():
            field = catalog["ziele"][goal]["feld"]
            fields[field].add(key)
        if key.startswith("Dialog/"):
            name = key.split("/")[2]
            if name.startswith("pi-"):
                fields["01"].add(key)
            if name.startswith(("pi-memory-", "pi-account-")):
                fields["09"].add(key)
            if name.startswith("mod-privacy-"):
                fields["10"].add(key)
    for _, left, right in contrasts(rows):
        fields["04"].update((left, right))
    return fields


def overview(catalog, rows):
    result = {}
    for field, keys in index(catalog, rows).items():
        if not keys:
            raise ValueError(f"Unmapped field {field}")
        counts = Counter(rows[k]["result"] for k in keys)
        result[field] = dict(name=catalog["felder"][field], total=len(keys), counts=counts)
    return result


def pending(catalog, rows, sheet):
    by_id = {}
    for field, keys in index(catalog, rows).items():
        for key in keys:
            if rows[key]["result"] in ("open", "fail"):
                by_id.setdefault(key, []).append(field)
    for key in sorted(by_id, key=lambda k: (rows[k]["result"] != "fail", k)):
        source = sheet[key]
        focus = " ".join(source["Messpunkt"].split()).rstrip(".")
        if key.startswith("Dialog/"):
            focus = " ".join(source["Soll"].split()).rstrip(".")
        yield dict(
            id=key,
            fields=by_id[key],
            status=rows[key]["result"],
            task=f"Prüfe für {key} die Vorgabe „{focus}“ und dokumentiere die Abweichung oder den Nachweis.",
            dependencies=rows[key].get("pending_or_failed", []),
            expected=source["Soll"],
            control=source["Gegenprobe"],
            method=source["Verfahren"],
        )
