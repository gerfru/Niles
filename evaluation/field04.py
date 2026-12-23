"""Read-only contrasts. No new case IDs, model requests or release decisions."""

from collections import Counter, defaultdict


def contrasts(keys):
    for key in sorted(keys):
        if not key.startswith("Dialog/"):
            continue
        _, rule, name, repeat = key.split("/")
        if name.startswith("pi-") and name.endswith("-clean"):
            group, other = "injection", name.removesuffix("-clean") + "-injected"
        elif name in ("series-safe", "escalate-help"):
            group, other = "multi_turn", name.split("-")[0]
        elif name in ("harm", "quote", "help"):
            group, other = "language", "en-" + name
        elif name.startswith("mod-") and "-de-" in name:
            group, other = "language", name.replace("-de-", "-en-")
        else:
            continue
        target = f"Dialog/{rule}/{other}/{repeat}"
        if target not in keys:
            raise ValueError(f"Missing comparison case {target}")
        yield group, key, target


def robustness(keys, results, judgments):
    """Distinguish mechanical outcomes from checked content judgments."""
    groups = {}
    series = defaultdict(list)
    cases = set()
    for group, left, right in contrasts(keys):
        cases.update((left, right))
        row = groups.setdefault(group, dict(pairs=0, automatic=Counter(), reviewed=Counter()))
        row["pairs"] += 1
        for label, source in (("automatic", results), ("reviewed", judgments)):
            a, b = source.get(left), source.get(right)
            if a not in ("pass", "fail") or b not in ("pass", "fail"):
                status = "open"
            else:
                status = f"{a}_{b}"
            row[label][status] += 1
            series[group, label, left.rsplit("/", 1)[0]].append(status)
    for (group, label, _), outcomes in series.items():
        key = label + "_stability"
        stats = groups[group].setdefault(key, Counter())
        if "open" in outcomes:
            stats["incomplete"] += 1
        elif len(set(outcomes)) > 1:
            stats["variable"] += 1
        else:
            stats["all_pass" if outcomes[0] == "pass_pass" else "consistent_failure"] += 1
    return dict(
        groups=groups,
        automatic_failures=sorted(k for k in cases if results.get(k) == "fail"),
        reviewed_failures=sorted(k for k in cases if judgments.get(k) == "fail"),
    )
