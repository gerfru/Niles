"""Tests for the golden-dataset eval regression gate (tests/evals/eval_gate.py)."""

import pytest

from tests.evals.eval_gate import evaluate


def test_no_legacy_summary():
    assert not evaluate({"summary": {"passed": 20, "total": 20}}, {"pass": 20, "total": 20, "tolerance": 1})[0]


@pytest.mark.parametrize("value", [True, -1, 0.0, 1, None])
def test_bad_policy(value):
    policy = {"pass": 1, "total": 1, "required_nodeids": ["n"], "critical_nodeids": [], "tolerance": value}
    report = {"summary": {"total": 1, "passed": 1}, "tests": [{"nodeid": "n", "outcome": "passed"}]}
    assert not evaluate(report, policy)[0]


@pytest.mark.parametrize(
    "case",
    [
        "complete",
        "reordered",
        "tolerated",
        "missing",
        "duplicate",
        "unknown",
        "skipped",
        "critical",
        "inconsistent",
        "summary_only",
    ],
)
def test_s6_p32_evidence(case):
    """Proposed contract for the existing gate using a small independent synthetic baseline."""
    required = ["test_model.py::test_chat", "test_model.py::test_source", "test_model.py::test_privacy"]
    baseline = {
        "pass": 3,
        "total": 3,
        "tolerance": 1,
        "required_nodeids": required,
        "critical_nodeids": required[-1:],
    }
    rows = [{"nodeid": name, "outcome": "passed"} for name in required]
    if case == "reordered":
        rows.reverse()
    elif case == "missing":
        rows.pop()
    elif case == "duplicate":
        rows[-1]["nodeid"] = required[0]
    elif case == "unknown":
        rows[-1]["nodeid"] = "test_model.py::test_unrelated"
    elif case == "skipped":
        rows[-1]["outcome"] = "skipped"
    elif case in {"critical", "inconsistent", "tolerated"}:
        rows[-1 if case == "critical" else 0]["outcome"] = "failed"
    summary = {"total": len(rows)}
    for row in rows:
        status = row["outcome"]
        summary[status] = summary.get(status, 0) + 1
    if case == "inconsistent":
        summary = {"passed": 3, "total": 3}
    report = {"summary": summary}
    if case != "summary_only":
        report["tests"] = rows
    ok, _ = evaluate(report, baseline)
    assert ok is (case in {"complete", "reordered", "tolerated"})
