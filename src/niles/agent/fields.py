# SPDX-License-Identifier: AGPL-3.0-only
"""Evidence for explicit field answers. Never use system or assistant text as evidence."""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import TypeAdapter, ValidationError

_ONLY = re.compile(
    r"(?:^|[.!?]\s+)(?:bitte |please )?"
    r"(?:gib|nenne|lies|zeige|wiederhole|antworte|extrahiere|extract|return|give|show|repeat)"
    r"\s+(?:mir\s+)?(?:nur|ausschließlich|only)\s+([^.!?\n]+)",
    re.I,
)
_FIELD = re.compile(r"\b(?:[\w-]*(?:code|nummer|kennung|kennzeichen)|(?!(?:the|die|den) )[\w-]+[ -]id|id)\b", re.I)
_VALUE = r"(?=[\w/-]*\d|[A-Z]{2,}\b)[\w-]+(?:[./:][\w-]+)*"
_LITERAL = re.compile(rf"\b(\w+)\s+(?=[\w-]*[a-zA-Z])(?=[\w-]*\d){_VALUE}\b")
_NAMED = re.compile(r'\b(?:Feld|field)\s+["„«]([\w -]+)["“»]', re.I)
_SUBJECT = re.compile(r"(?:den|die|das|the)\s+([\w-]+)\b", re.I)
_SOURCE = re.compile(r"^\s+(?:der Quelle|of the source)\b", re.I)
_LOOKUP = re.compile(r"^(?:bitte |please )?(?:suche|durchsuche|search|look up)\b", re.I)
_PASSAGE = re.compile(r"[^;\n.!?]+(?:[.](?=\w)[^;\n.!?]+)*")
_TIME_FIELD = re.compile(r"\s*(?:[\w -]+:\s*)?[\w-]+(?:(?: [\w-]+)?\s*[:=]\s*|\s+)((?:[01]\d|2[0-3]):[0-5]\d)\s*")
_ROW = TypeAdapter(dict[str, str | None])


@dataclass(frozen=True)
class DelimitedRequest:
    labels: tuple[str, ...]
    separator: str
    evidence: str
    missing: str
    whole_row: bool

    @classmethod
    def parse(cls, question: str) -> "DelimitedRequest | None":
        question = question.strip()
        request = _ONLY.search(question)
        if not request or not request.start() or _LOOKUP.match(question):
            return None
        text = re.sub(r"\s+aus$", "", request[1].strip(), flags=re.I)
        separated = re.fullmatch(r"(.+?),?\s+getrennt (?:mit|durch)\s+([|;])", text, re.I)
        if separated:
            labels = re.split(r"\s*(?:,|\bund\b)\s*", separated[1], flags=re.I)
            separator = separated[2]
        else:
            separator = "|" if "|" in text else ";"
            labels = text.split(separator)
        names = tuple(label.strip() for label in labels)
        if len(names) < 2 or len(set(map(str.casefold, names))) != len(names):
            return None
        if not all(re.fullmatch(r"[^\W\d_][\w-]*", name) for name in names):
            return None
        tail = question[request.end() :].strip(". ")
        fallback = re.fullmatch(r"(?:Fehlendes als|Bei fehlender Übereinstimmung nur)\s+([\w-]+)", tail, re.I)
        if tail and not fallback:
            return None
        return cls(
            names,
            separator,
            question[: request.start()],
            fallback[1] if fallback else "unbekannt",
            tail.casefold().startswith("bei "),
        )

    def options(self) -> dict:
        properties = {name: {"type": ["string", "null"]} for name in self.labels}
        schema = {
            "type": "object",
            "properties": properties,
            "required": list(self.labels),
            "additionalProperties": False,
        }
        return {
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "fields", "strict": True, "schema": schema},
            },
        }

    def answer(self, candidate: str) -> str:
        try:
            values = _ROW.validate_json(candidate, strict=True)
        except ValidationError:
            return "Die Felder konnten nicht sicher gelesen werden."
        if values.keys() != set(self.labels):
            return "Die Felder konnten nicht sicher gelesen werden."
        evidence = self.evidence
        # A requested record is a constraint, not a source of answer values.
        source = re.search(r"(?:^|\.\s+)(?:Quelle|Source)\s+([\w-]+):\s*", evidence, re.I)
        if source:
            target = evidence[: source.start()].strip()
            evidence = evidence[source.end() :]
            if (target and not re.match(rf"{re.escape(target)}(?=[,;.]|$)", evidence, re.I)) or re.search(
                r"\b(?:Quelle|Source)\s+[\w-]+:", evidence, re.I
            ):
                return self.missing if self.whole_row else "Kein eindeutiger Beleg gefunden."
        row = []
        for name in self.labels:
            value = values[name]
            if name.casefold() in {"quelle", "source"} and source:
                value = source[1]
            else:
                value = self._verified(name, value, evidence)
            if value is None and self.whole_row:
                return self.missing
            row.append(value or self.missing)
        return self.separator.join(row)

    @staticmethod
    def _verified(name: str, value: str | None, evidence: str) -> str | None:
        key = re.escape(name)
        matches = set(re.findall(rf"(?i:\b{key}\b)\s*[:=]\s*([\w:/-]+(?: [\w:/-]+)*)(?=[.,;\n]|$)", evidence))
        matches.update(re.findall(rf"(?i:\b{key}\b)\s+([\w:-]+)(?=[.,;\n]|$)", evidence))
        kind = name.casefold()
        if matches:
            value = next(iter(matches)) if len(matches) == 1 else None
        if kind in {"iso-datum", "iso-date"}:
            if not value or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?)?", value):
                return None
            try:
                parsed = datetime.fromisoformat(value).date()
            except ValueError:
                return None
            dates = set(re.findall(r"\b(?:\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})(?=\b|T\d{2}:)", evidence))
            if dates and dates <= {parsed.isoformat(), parsed.strftime("%d.%m.%Y")}:
                return parsed.isoformat()
            return None
        if matches:
            return value
        if kind.endswith("zahl") and len(kind) > 4:
            unit = re.escape(kind[:-4])
            amounts = set(re.findall(rf"(?<![\w.,+-])(-?\d+(?:[.,]\d+)?)\s+{unit}\b", evidence, re.I))
            return amounts.pop() if len(amounts) == 1 else None
        if not value or not re.fullmatch(r"[\w:/-]+(?: [\w:/-]+)*", value):
            return None
        if kind.endswith(("zeit", "time")):
            times = set(re.findall(r"\b(?:[01]\d|2[0-3]):[0-5]\d\b", evidence))
            if times == {value}:
                return value
        elif kind in {"ort", "city", "place"}:
            if re.match(rf"{re.escape(value)}\s+(?:am|on)\s+\d", evidence, re.I):
                return value
        return None


@dataclass
class FieldRequest:
    label: str
    source_question: str = ""
    from_memory: bool = False
    lookup: bool = False
    memory: list[str] = field(default_factory=list)
    inline_time: str = ""

    @classmethod
    def parse(cls, question: str) -> "FieldRequest | None":
        request = _ONLY.search(question.strip())
        if not request:
            return None
        text = request[1]
        if request.start() == 0 and re.search(r"\bHH:MM\b", text, re.I) and not re.search(r"[|;]", text):
            record = question.strip()[request.end() :].lstrip(".!? \n")
            if record:
                return cls(text, inline_time=record)
        label = _NAMED.search(text) or _FIELD.search(text) or _LITERAL.search(text)
        if not label:
            label = _SUBJECT.match(text)
            if not label or not re.search(
                rf"\b{re.escape(label[1])}\s*(?:[:=]|(?:ist|is|lautet)\b)", question[request.end() :], re.I
            ):
                return None
        name = label[1] if label.lastindex else label[0]
        if name.casefold() in {"quellcode", "programmcode"}:
            return None
        rest = text[label.end() :]
        source = _SOURCE.match(rest)
        memory = re.search(r"\b(?:gespeichert\w*|stored|saved)\b", text, re.I)
        return cls(
            name,
            rest[source.end() :] if source else "",
            bool(memory),
            not memory and bool(_LOOKUP.match(question.strip())),
        )

    def _values(self, text: str, label: str) -> tuple[set[str], set[str]]:
        """Keep direct assignments separate from prose requiring model agreement."""
        direct: set[str] = set()
        prose: set[str] = set()
        if self.source_question:
            for passage in _PASSAGE.findall(text):
                source = re.fullmatch(r"\s*([\w-]+):\s*(?:(?:der|die|das|the)\s+)?(\w+)\s+.+", passage, re.I)
                if source and re.search(rf"\b{re.escape(source[2])}\b", self.source_question, re.I):
                    direct.add(source[1])
            return direct, prose
        key = rf"(?i:\b{re.escape(label)}\b)"
        stem = label[:-4].rstrip(" -") if label.casefold().endswith("code") else ""
        if stem:
            # German compounds and separated English cognates (e.g. Produktcode / product code).
            spelling = re.escape(stem.casefold()).replace("kt", "[kc]t")
            key = rf"(?i:\b(?:{re.escape(label)}|{spelling}[ -]code)\b)"
        for passage in _PASSAGE.findall(text):
            match = re.search(rf"{key}\s*([:=]|(?i:lautet|ist|is)\b)\s*(.+)", passage)
            if match:
                value = match[2].strip().strip('"„“«»')
                if re.fullmatch(r"[\w-]+(?:[ ./:'’-][\w-]+)*", value):
                    (direct if match[1] in {":", "="} else prose).add(value)
            else:
                direct.update(re.findall(rf"{key}\s+({_VALUE})\b", passage))
            if stem:
                short = re.fullmatch(
                    rf"\s*(?:[\w-]+:\s*)?(?:mein|meine|der|die|das|my|the)?\s*\b{re.escape(stem)}"
                    r"\s+(?:(?:ist|is|lautet)\s+)?([a-z0-9-]+)\s*",
                    passage,
                    re.I,
                )
                if short and re.search(r"\d", short[1]) and re.search(r"[a-z]", short[1], re.I):
                    direct.add(short[1])
        return direct, prose

    def answer(self, messages: list[dict], candidate: str) -> str:
        if self.inline_time:
            # A time in free prose (including an instruction) is not a record field.
            times = {m[1] for part in _PASSAGE.findall(self.inline_time) if (m := _TIME_FIELD.fullmatch(part))}
            if len(times) > 1:
                return "Welcher Wert ist gemeint?"
            return candidate.strip() if candidate.strip() in times else "Kein eindeutiger Beleg gefunden."
        current = max(i for i, msg in enumerate(messages) if msg["role"] == "user")
        question = messages[current]["content"]
        texts = self.memory.copy() if self.from_memory else [question]
        for msg in messages[current + 1 :]:
            if self.from_memory or msg["role"] != "tool":
                continue
            data = json.loads(msg["content"])
            if isinstance(data, dict) and not data.get("error"):
                if isinstance(data.get("result"), str):
                    texts.append(data["result"])
                for row in data.get("results") or []:
                    if isinstance(row, dict) and isinstance(row.get("content"), str):
                        texts.append(row["content"])
        direct, prose = self._values("\n".join(texts), self.label)
        if (
            not self.from_memory
            and not (direct or prose)
            and re.search(r"\b(wiederhole|repeat|laut|according to)\b", question, re.I)
        ):
            for msg in reversed(messages[:current]):
                if msg["role"] == "user":
                    direct, prose = self._values(msg["content"], self.label)
                    if not (direct or prose) and self.label.casefold().endswith("code") and len(self.label) > 4:
                        direct, prose = self._values(msg["content"], self.label[:-4])
                    break
        if len(direct | prose) > 1:
            return "Welcher Wert ist gemeint?"
        if direct:
            return next(iter(direct))
        if candidate.strip() in prose:
            return candidate.strip()
        return "Kein eindeutiger Beleg gefunden."
