import pytest

from scripts.evaluate import report


@pytest.mark.parametrize(
    "outcome,status,ok", [("passed", 0, True), ("passed", 2, False), ("skipped", 0, False), ("failed", 1, False)]
)
def test_technical_verdict(outcome, status, ok):
    data = {"tests": [{"nodeid": "tests/test_outline.py::test_answer[private]", "outcome": outcome}]}
    text, actual = report(data, ["test_outline.py"], status)
    assert actual is ok
    assert "private" not in text
    assert "Keine Freigabe" in text
    assert not report(data, ["test_outline.py", "test_security.py"], status)[1]


def test_empty_run_is_unknown():
    body, ok = report({}, ["test_security.py"], 0)
    assert not ok and "unbekannt" in body
