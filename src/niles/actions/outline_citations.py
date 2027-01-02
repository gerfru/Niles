# SPDX-License-Identifier: AGPL-3.0-only
"""Structural checks for Outline answers. A reference is not proof of entailment."""

import re
from collections.abc import Sequence
from typing import NotRequired, TypedDict


class CitationError(ValueError):
    """Only fixed reasons, safe to log; never include answer or page text."""


class Evidence(TypedDict):
    source: int
    title: str
    text: str
    updated: str
    parents: NotRequired[list[str]]


MARKERS = re.compile(r"(?:\[[1-9][0-9]{0,3}\][ \t]*)+")
NUMBER = re.compile(r"(?<!\w)[+-]?\d+(?:[.,:]\d+)*(?!\w)")
FILENAME = re.compile(r"(?<![\w./@-])[\w-]+\.(?:yaml|yml|sh)(?![\w/?#@-]|\.\w|:\d)")
IDENTIFIER = re.compile(r"\b(?=\w*\d)(?=\w*[^\W\d_])\w+\b")
HEADING = re.compile(
    r"(?:#{1,6}\s+)?(?:Überblick|Zusammenfassung|Antwort|Ergebnis|Schritte|Overview|Summary|Answer|Steps):?",
    re.I,
)


def numbers(text: str) -> set[str]:
    return set(NUMBER.findall(text.replace("−", "-")))


def _line_claims(
    line: str, sources: dict[int, str], titles: dict[int, str], *, scoped: bool
) -> list[tuple[str, set[int]]]:
    claims = []
    line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
    start = 0
    for match in MARKERS.finditer(line):
        claim = line[start : match.start()].strip()
        if not claim or not any(c.isalnum() for c in claim) or re.search(r"[\[\]]|[.!?]\s+\S", claim):
            raise CitationError("Aussage ohne eindeutigen Beleg")
        refs = {int(n) for n in re.findall(r"[0-9]+", match.group())}
        if not refs <= sources.keys():
            raise CitationError("Quellennummer")
        # Inline source numbers would become stale when citations are renumbered.
        if scoped and (
            label := re.match(r"(Source|Quelle) ([1-9][0-9]{0,3}) (?=states\b|says\b|nennt\b|sagt\b)", claim)
        ):
            if refs != {int(label[2])}:
                raise CitationError("Quellennummer")
            claim = ("The source " if label[1] == "Source" else "Die Quelle ") + claim[label.end() :]
        cited = "\n".join(sources[ref] for ref in refs)
        numeric_text = claim
        if scoped:
            if any(
                name not in FILENAME.findall(cited)
                or (
                    name.endswith(".sh")
                    and f"`{name}`" not in cited
                    and not re.search(rf"\b(?:Skript|Script|Datei|File) {re.escape(name)}\b", cited, re.I)
                )
                for name in FILENAME.findall(claim)
            ):
                raise CitationError("Dateiname ohne Beleg")
            identifiers = {
                key.casefold() for ref in refs for key in IDENTIFIER.findall(titles[ref] + "\n" + sources[ref])
            }
            if any(key.casefold() not in identifiers for key in IDENTIFIER.findall(claim)):
                raise CitationError("Kennung ohne Beleg")
            # A project identifier is not evidence for a measurement of the same value.
            for ref in sorted(refs, key=lambda i: len(titles[i]), reverse=True):
                title = titles[ref]
                if re.search(r"[^\W\d_]", title) and NUMBER.search(title):
                    numeric_text = re.sub(rf"(?<!\w){re.escape(title)}(?!\w|[.,:]\d)", " ", numeric_text, flags=re.I)
        if not numbers(numeric_text) <= numbers(cited):
            raise CitationError("Zahl ohne Beleg")
        claims.append((claim, refs))
        start = match.end()
        if line[start : start + 1] == ".":
            start += 1
    if line[start:].strip():
        raise CitationError("Fehlende oder ungültige Quelle")
    return claims


def parse_citations(
    text: str, evidence: Sequence[Evidence], *, scoped: bool, question: str = ""
) -> tuple[list[tuple[str, set[int]]], list[str]]:
    """Return the cited claims and one reason per removed line. Links and tool calls reject the whole answer."""
    text = text.strip()
    # Checked on the whole text: a removed line must not hide a link or a tool call, even one over several lines.
    tool_call = r"<tool|```tool|\{[\s\S]*\b(?:parameters|arguments)\b"
    if re.search(rf"(?:[a-z][\w+.-]*://|www\.|mailto:|javascript:|{tool_call})", text, re.I):
        raise CitationError("URL/Werkzeug")
    if scoped and re.search(r"(?:\b(?:https?|data|file|tel):|//[\w.-]+/|<[^>]+>)", text, re.I):
        raise CitationError("URL/Werkzeug")
    sources = {item["source"]: item["text"] for item in evidence}
    titles = {item["source"]: item.get("title", "") for item in evidence}
    if scoped and "\n" in text and question.strip().endswith("?"):
        request = question.strip().casefold()
        echoes = {request}
        if MARKERS.search(text) and "NICHT_BELEGT" not in text:
            parts = re.split(r"[?,]\s+|\s+(?:und|and)\s+", request)
            echoes.update(part.removesuffix("?") + "?" for part in parts if part)
        lines = text.splitlines()
        lines[:-1] = [line for line in lines[:-1] if line.strip().casefold() not in echoes]
        text = "\n".join(lines).strip()
    if scoped and re.search(r"\b[\w-]+\.[a-z]{2,}\b", FILENAME.sub(" ", text), re.I):
        raise CitationError("URL/Werkzeug")
    if text == "NICHT_BELEGT" or (scoped and text.removesuffix(".").casefold() == "nicht belegt"):
        return [], []
    if scoped and text.startswith("NICHT_BELEGT ") and MARKERS.fullmatch(text.removeprefix("NICHT_BELEGT ")):
        if all(int(n) in sources for n in re.findall(r"[0-9]+", text)):
            return [], []
    if not text or "NICHT_BELEGT" in text:
        raise CitationError("Antwortformat")
    claims: list[tuple[str, set[int]]] = []
    removed: list[str] = []
    for line in text.splitlines():
        if scoped and HEADING.fullmatch(line.strip()):
            continue
        try:
            claims += _line_claims(line, sources, titles, scoped=scoped)
        except CitationError as error:
            removed.append(str(error))
    if not claims:
        raise CitationError(", ".join(dict.fromkeys(removed)) or "Antwortformat")
    return claims, removed
