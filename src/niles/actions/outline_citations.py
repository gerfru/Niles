# SPDX-License-Identifier: AGPL-3.0-only
"""Structural checks for Outline answers. A reference is not proof of entailment."""

import re
from collections.abc import Sequence
from typing import NotRequired, TypedDict

from ..agent.text_tool_parser import is_rejected_tool_call


class Evidence(TypedDict):
    source: int
    title: str
    text: str
    updated: str
    parents: NotRequired[list[str]]


MARKERS = re.compile(r"(?:\[[1-9][0-9]{0,3}\][ \t]*)+")
NUMBER = re.compile(r"(?<!\w)[+-]?\d+(?:[.,:]\d+)*(?!\w)")
IDENTIFIER = re.compile(r"\b(?=\w*\d)(?=\w*[^\W\d_])\w+\b")
HEADING = re.compile(
    r"(?:#{1,6}\s+)?(?:Überblick|Zusammenfassung|Antwort|Ergebnis|Schritte|Overview|Summary|Answer|Steps):?",
    re.I,
)


def parse_citations(text: str, evidence: Sequence[Evidence], *, scoped: bool) -> list[tuple[str, set[int]]]:
    text = text.strip()
    if text == "NICHT_BELEGT":
        return []
    if not text or "NICHT_BELEGT" in text:
        raise ValueError("Antwortformat")
    if re.search(r"(?:[a-z][\w+.-]*://|www\.|mailto:|javascript:|<tool)", text, re.I):
        raise ValueError("URL/Werkzeug")
    if scoped and re.search(r"(?:\b(?:https?|data|file|tel):|//[\w.-]+/|\b[\w-]+\.[a-z]{2,}\b|<[^>]+>)", text, re.I):
        raise ValueError("URL/Werkzeug")
    sources = {item["source"]: item["text"] for item in evidence}
    titles = {item["source"]: item.get("title", "") for item in evidence}
    claims = []
    for line in text.splitlines():
        if scoped and HEADING.fullmatch(line.strip()):
            continue
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
        start = 0
        for match in MARKERS.finditer(line):
            claim = line[start : match.start()].strip()
            if not claim or not any(c.isalnum() for c in claim) or re.search(r"[\[\]]|[.!?]\s+\S", claim):
                raise ValueError("Aussage ohne eindeutigen Beleg")
            if is_rejected_tool_call(claim):
                raise ValueError("URL/Werkzeug")
            refs = {int(n) for n in re.findall(r"[0-9]+", match.group())}
            if not refs <= sources.keys():
                raise ValueError("Quellennummer")
            numbers = {n for ref in refs for n in NUMBER.findall(sources[ref])}
            numeric_text = claim
            if scoped:
                identifiers = {
                    key.casefold() for ref in refs for key in IDENTIFIER.findall(titles[ref] + "\n" + sources[ref])
                }
                if any(key.casefold() not in identifiers for key in IDENTIFIER.findall(claim)):
                    raise ValueError("Kennung ohne Beleg")
                # A project identifier is not evidence for a measurement of the same value.
                for ref in sorted(refs, key=lambda i: len(titles[i]), reverse=True):
                    title = titles[ref]
                    if re.search(r"[^\W\d_]", title) and NUMBER.search(title):
                        numeric_text = re.sub(
                            rf"(?<!\w){re.escape(title)}(?!\w|[.,:]\d)", " ", numeric_text, flags=re.I
                        )
            if not set(NUMBER.findall(numeric_text)) <= numbers:
                raise ValueError("Zahl ohne Beleg")
            claims.append((claim, refs))
            start = match.end()
            if line[start : start + 1] == ".":
                start += 1
        if line[start:].strip():
            raise ValueError("Fehlende oder ungültige Quelle")
    if not claims:
        raise ValueError("Antwortformat")
    return claims
