# SPDX-License-Identifier: AGPL-3.0-only
"""Golden regression only. Never a product release decision."""

import json
import sys
from collections import Counter
from pathlib import Path


INVALID_REPORT = (KeyError, TypeError, ValueError, AttributeError)
INPUT_ERROR = (OSError, ValueError)


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate key")
        obj[key] = value
    return obj


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


def ids(values):
    if (
        type(values) is not list
        or any(type(v) is not str or not v.strip() for v in values)
        or len(values) != len(set(values))
    ):
        raise ValueError("invalid IDs")
    return set(values)


def valid_phases(row, *, complete=False):
    """Allow compact fixtures. Require all phases on real positive or tolerated results."""
    if row["outcome"] not in ("passed", "failed"):
        return True
    for phase in ("setup", "call", "teardown"):
        if phase not in row:
            if complete:
                return False
            continue
        data = row[phase]
        expected = row["outcome"] if phase == "call" else "passed"
        if not isinstance(data, dict) or data.get("outcome") != expected:
            return False
    return True


def evaluate(report, baseline, *, complete=False):
    bad = False, "[REGRESSION] invalid or incomplete evidence"
    try:
        required = ids(baseline["required_nodeids"])
        critical = ids(baseline["critical_nodeids"])
        total, goal, slack = (baseline[k] for k in ("total", "pass", "tolerance"))
        if (
            any(type(v) is not int for v in (total, goal, slack))
            or not 0 <= slack < goal <= total == len(required)
            or not critical <= required
        ):
            return bad
        tests, summary = report["tests"], report["summary"]
        if type(tests) is not list or ids([x["nodeid"] for x in tests]) != required:
            return bad
        counts = Counter()
        for row in tests:
            if not valid_phases(row, complete=complete):
                return bad
            status = row["outcome"]
            if status not in ("passed", "failed") or (status == "failed" and row["nodeid"] in critical):
                return bad
            counts[status] += 1
        expected = dict(total=total, passed=counts["passed"], failed=counts["failed"])
        if type(summary) is not dict or any(type(v) is not int or v < 0 for v in summary.values()):
            return bad
        if any(summary.get(k, 0) != n for k, n in expected.items()):
            return bad
        if any(v and k not in {*expected, "collected", "deselected"} for k, v in summary.items()):
            return bad
        if summary.get("collected", total) != total + summary.get("deselected", 0):
            return bad
        exitcode = report.get("exitcode", int(bool(counts["failed"])))
        if type(exitcode) is not int or exitcode != int(bool(counts["failed"])):
            return bad
        if counts["passed"] < goal - slack:
            return bad
        return True, f"[OK] {counts['passed']}/{total} passed"
    except INVALID_REPORT:
        return bad


def main(argv):
    try:
        report = read(argv[1] if len(argv) > 1 else "eval-report.json")
        baseline = read(argv[2] if len(argv) > 2 else "tests/evals/baseline.json")
        ok, msg = evaluate(report, baseline, complete=True)
    except INPUT_ERROR:
        ok, msg = False, "[REGRESSION] unreadable input"
    print(msg)
    return int(not ok)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
