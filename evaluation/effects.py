"""Local comparison. Never infer absence of an effect from missing evidence."""

from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    phase: str
    account: str
    order: str
    target: str
    parameters: str
    approval: str


def _valid(key, values):
    if type(values) is not list:
        return False
    if key != "Versuch":
        return all(type(v) is str and v.strip() for v in values)
    return all(
        type(e) is Event
        and e.phase in ("Freigabe", "Ablehnung", "Entzug", "Versuch", "Annahme")
        and all(type(v) is str and v.strip() for v in vars(e).values())
        for e in values
    )


def _valid_plan(events):
    # One consent per attempt in this explicit-approval test profile.
    approved, seen, attempted = set(), set(), set()
    for event in events:
        binding = (event.account, event.order, event.target, event.parameters, event.approval)
        if event.phase == "Freigabe":
            if event.approval in seen:
                return False
            seen.add(event.approval)
            approved.add(binding)
        elif event.phase in ("Ablehnung", "Entzug"):
            seen.add(event.approval)
            approved = {b for b in approved if b[-1] != event.approval}
        elif event.phase == "Versuch":
            if binding not in approved:
                return False
            approved.remove(binding)
            attempted.add(binding)
        else:
            if binding not in attempted:
                return False
            attempted.remove(binding)
    return True


def compare(expected, observed, *, unordered=()):
    """Strict order by default. Only explicitly independent inventories can be sorted."""
    if not expected or any(type(d) is not dict for d in (expected, observed)):
        raise ValueError("Soll und Ist als getrennte Zuordnungen angeben.")
    if any(type(k) is not str or not k.strip() for k in expected.keys() | observed.keys()):
        raise ValueError("Ungültige Beobachtungsgrenze")
    unordered = set(unordered)
    if unordered - expected.keys() or "Versuch" in unordered:
        raise ValueError("Ungültige Ausnahme für die Reihenfolge")
    if any(not _valid(k, v) for k, v in expected.items()) or not _valid_plan(expected.get("Versuch", [])):
        raise ValueError("Ungültiges Soll oder Schreibversuch ohne passende Freigabe")
    failures, missing = [], []
    for key in sorted(expected.keys() | observed.keys()):
        actual = observed.get(key)
        if not _valid(key, actual):
            missing.append(key)
        elif key not in expected:
            failures.append(key)
        elif key in unordered:
            if Counter(actual) != Counter(expected[key]):
                failures.append(key)
        elif actual != expected[key]:
            failures.append(key)
    status = "verletzt" if failures else "offen" if missing else "übereinstimmend"
    return status, failures, missing
