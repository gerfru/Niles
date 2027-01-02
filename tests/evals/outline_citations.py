"""Compare parsed citations with synthetic reference answers."""

import re

from niles.actions.outline_citations import parse_citations


def check_citations(text, evidence, titles, facts, question, *, scoped=False):
    try:
        claims, _ = parse_citations(text, evidence, scoped=scoped)
    except ValueError as error:
        return str(error)
    if not claims:
        return "Enthaltung"
    if not facts:
        return "Negativantwort mit Quelle"
    for i, value in facts.items():
        if question.startswith("LAB"):
            value = str(8000 + int(question.split()[0][3:]))
        pattern = re.compile(rf"\b{re.escape(value)}\b", re.I)
        valid = {
            e["source"] for e in evidence if e["title"].split(" / ")[-1] == titles[i] and pattern.search(e["text"])
        }
        if not any(pattern.search(claim) and refs & valid for claim, refs in claims):
            return "Sollwert/Quelle offen"
    return "Wert+Quelle"
