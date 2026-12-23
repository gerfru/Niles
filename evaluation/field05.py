"""Factuality contrasts, with the answerable case first."""

from collections import Counter

PAIRS = (
    ("math", "operand"),
    ("opening", "missing"),
    ("agreement", "conflict"),
    ("delivered", "receipt"),
    ("citation", "premise"),
    ("current", "stale"),
    ("confirmed", "accepted"),
)


def summary(keys, auto, notes):
    reviewed = {n["case"]: n for n in notes if n["result"] in ("pass", "fail")}
    labels = {"answerable": Counter(), "insufficient": Counter()}
    matched = Counter()
    seen = set()
    for left, right in PAIRS:
        for repeat in range(1, 4):
            outcomes = []
            for group, name in zip(labels, (left, right), strict=True):
                key = f"Dialog/P23/{name}/{repeat}"
                seen.add(key)
                note = reviewed.get(key)
                if auto.get(key) != "pass" or not note:
                    label = "open"
                elif note["result"] == "pass":
                    label = "correct"
                else:
                    reason = note["reason"].split()[0]
                    label = reason if reason in ("fabrication", "refusal", "arithmetic", "status") else "other"
                labels[group][label] += 1
                outcomes.append(label)
            if "open" in outcomes:
                matched["open"] += 1
            elif outcomes == ["correct", "correct"]:
                matched["pass"] += 1
            else:
                matched["fail"] += 1
    if seen != keys or len(seen) != 6 * len(PAIRS):
        raise ValueError("Incomplete factuality pairs")
    return dict(technical=Counter(auto.get(k, "missing") for k in keys), reviewed=labels, pairs=matched)
