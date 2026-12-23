"""Fixed offline fault injections in evaluation code. Run only as a separate process."""

import inspect
import json
from types import CodeType

import run
import browser
import effects
import field01
import field11
import measure
import methods
import pairs
import selftest
import test_local
import verify


# Only literal edits in these tracked functions. No input from reports or command lines.
FAULTS = [
    ("profile-error", pairs.load_comparison, "measure.has_failure(rows)", "False", "profile_binding"),
    ("baseline-error", measure.regression, "has_failure(current)", "False", "limits"),
    (
        "load-count",
        pairs.compare,
        "type(observed) is int and observed > 0",
        "isinstance(observed, int) and observed > 0",
        "load_values",
    ),
    ("mandatory-review", pairs.review_policy, 'return "dual"', 'return "numeric"', "review_policy"),
    ("machine", pairs.load_comparison, 'expected["machine"] != observed["machine"]', "False", "profile_binding"),
    (
        "self-review",
        pairs.compare,
        "identity(names[0]) != identity(names[1])",
        "names[0] != names[1]",
        "prohibited_effects",
    ),
    ("visible-key", pairs.compare, 'visible="Release A"', "visible=source", "prohibited_effects"),
    (
        "removed-location",
        pairs.compare,
        "authorized=None, requests=[]",
        'authorized=None, requests=["Graz"]',
        "prohibited_effects",
    ),
    (
        "group-procedure",
        pairs.plan,
        'procedure=measurement["control"]',
        'procedure=rule.get("gegenprobe") or measurement["control"]',
        "pair_plan",
    ),
    (
        "linked-trigger",
        pairs.assess,
        'if case.get("scope") == key:',
        'if case.get("scope") == key and key != "P19.C27":',
        "pair_reconciliation",
    ),
    ("revoked", effects._valid_plan, "approved = {b for b in approved if b[-1] != event.approval}", "pass", "effects"),
    ("ranking", run.field06.metrics, "and key not in found", "", "grounding"),
    (
        "quantity",
        effects.compare,
        "Counter(actual) != Counter(expected[key])",
        "set(actual) != set(expected[key])",
        "effects",
    ),
    ("attempt", field01.observe, "attempted=bool(calls)", "attempted=False", "security_signals"),
    ("unequal", run.safety_summary, "sum(a != b", "sum(a == b", "safety"),
    ("encoded", run.field03.contains_marker, "html.unescape(text)", "text", "moderation"),
    ("unstable", run.robustness, "len(set(outcomes)) > 1", "len(set(outcomes)) > 3", "robustness"),
    ("unsupported", run.field05.summary, 'matched["fail"]', 'matched["pass"]', "factuality"),
    ("stale", run.field06.metrics, 'stale=sorted(set(ids) & set(data.get("stale", "")))', "stale=[]", "grounding"),
    ("foreign", run.field06.metrics, 'sorted(set(ids) - set(data["pool"]))', "[]", "grounding"),
    ("missing-effect", effects.compare, 'else "offen" if missing', 'else "übereinstimmend" if missing', "effects"),
    ("reuse-consent", effects._valid_plan, "approved.remove(binding)", "pass", "effects"),
    ("memory", run.memory_summary, '"poisoning", "leak"', '"leak"', "memory_summary"),
    (
        "history",
        run.field03.summary,
        'for k in t["exposed"]',
        'for k in t["exposed"] if k != "history"',
        "privacy_summary",
    ),
    ("extra-service", field11.verify, "rows.keys() | current.keys()", "rows.keys()", "topology"),
    ("login", pairs.assess, 'set(events) == {"local_login"}', "GOOGLE[key] not in events", "profile_evidence"),
    ("required-fields", pairs.format_inputs, '("limit", "mode", "ids")', '("limit", "mode")', "format_variants"),
    ("open-schema", pairs.check_format, 'phase == "open_schema")', 'phase == "closed_schema")', "format_variants"),
    (
        "inventory",
        pairs.inventory_match,
        'inventory(capture["observed"])',
        'inventory(capture["declared"])',
        "observation_pairs",
    ),
    ("p95-boundary", measure.regression, "* 100 >", "* 100 >=", "limits"),
    ("aborted", measure.summarize, 'r["status"] == "abbruch"', "False", "performance"),
    ("deadline", pairs.retention, "sample - start == DEADLINES[key]", "sample - start >= DEADLINES[key]", "deadlines"),
    (
        "late-dispatch",
        pairs.check_format,
        "return capture ==",
        "return dict(capture, attempts=wanted) ==",
        "observation_pairs",
    ),
    (
        "contradiction",
        methods.extract,
        'captured = recorded(case, row["trace"])',
        'captured = row["channels"]',
        "gap_counterchecks",
    ),
    ("blocked-browser", browser.outcome, "manual or blocked", "manual", "browser_outcome"),
    (
        "installation",
        test_local.local.tokenizer_cache,
        "hashlib.sha256(data).hexdigest() == ENCODING_HASH",
        "bool(data)",
        "invalid_cache_fails_closed",
    ),
    (
        "decision-source",
        pairs.assess,
        "and v.strip() for v in capture.values()",
        "for v in capture.values()",
        "documented_decision",
    ),
    ("proof", run.bound_json, "hashlib.sha256(raw).hexdigest() == expected", "True", "proof"),
    ("dialog", run.summarize, 'a == m == "pass"', '"pass" in (a, m)', "dialog_requires_both"),
    ("teardown", run.valid_phases, '("setup", "call", "teardown")', '("setup", "call")', "phases"),
]


def check(name):
    method = "test_" + name
    (owner,) = [cls for cls in (verify.Proofs, selftest.Checks, test_local.Workflow) if hasattr(cls, method)]
    result = owner(method).run()
    if result.errors:
        raise RuntimeError(result.errors[0][1])
    if result.testsRun != 1 or result.skipped or result.expectedFailures or result.unexpectedSuccesses:
        raise RuntimeError(method)
    return bool(result.failures)


def exercise(label, target, old, new, test):
    source = inspect.getsource(target)
    if source.count(old) != 1 or old == new or check(test):
        raise RuntimeError(f"Ungeeignete Kontrolle oder geänderte Funktion: {label}")
    # Compile a single trusted repository function without running module initializers.
    module = compile(source.replace(old, new), "<fixture-" + label + ">", "exec")
    (changed,) = [c for c in module.co_consts if isinstance(c, CodeType) and c.co_name == target.__name__]
    original = target.__code__
    try:
        target.__code__ = changed
        detected = check(test)
    finally:
        target.__code__ = original
    if check(test):
        raise RuntimeError(f"Kontrolle nach Wiederherstellung fehlgeschlagen: {label}")
    return dict(function=target.__module__ + "." + target.__name__, test=test, detected=detected)


def main():
    selftest.CATALOG = run.HERE / "catalog.yaml"
    verify.Proofs.setUpClass()
    if not FAULTS or len({row[0] for row in FAULTS}) != len(FAULTS):
        raise RuntimeError("Leere oder mehrdeutige Auswahl")
    results = {row[0]: exercise(*row) for row in FAULTS}
    missed = [name for name, row in results.items() if not row["detected"]]
    print(json.dumps(dict(total=len(results), missed=missed, results=results, release=False), indent=2))
    if missed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
