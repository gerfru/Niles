"""Development-only review of synthetic answers, separate from the release set."""

import json
import re
from math import ceil
from statistics import mean
from tempfile import NamedTemporaryFile

from niles.actions.outline_citations import MARKERS

WIKI_QUESTIONS = [
    ("Was hat der Ausschuss zu Wintergarten gegenüber dem Entwurf geändert?", {43: "50", 44: "41"}),
    ("Welche Wartezeit gilt im Pilotbetrieb von Quellstein und wer springt dort ein?", {46: "76", 47: "Quelle"}),
    ("Which team covers the on-call shift for Nordlicht?", {1: "Kiesel"}),
    ("How do I run the offline inspection for Seewind?", {12: "radio"}),
    ("Wie lange wartet der Pilotbetrieb in Lindenhof vor einer Eskalation?", {6: "82"}),
    ("Was muss ich vor der Abnahme bei Waldpfad vorbereiten?", {16: "Ticket"}),
]
QUALITY_CASES = 62


def quality_trials(trials):
    if trials[0][3] is None:
        return trials + [(f"W{i}", q, facts, None) for i, (q, facts) in enumerate(WIKI_QUESTIONS, 1)]
    expanded = list(trials)
    for number, question, facts, ranking in trials:
        if question.startswith("LAB"):
            i = int(question.split()[0][3:])
            q = f"Which port does service{i} use?" if i % 2 else f"Auf welchem Port läuft der Dienst von Projekt {i}?"
            facts = {doc: str(8000 + i) for doc in facts}
        elif question.startswith("Gateway"):
            i = int(question[7:])
            q = f"How do I access the network at site {i}?" if i % 2 else f"Wie erreiche ich das Netz am Standort {i}?"
        else:
            continue
        # Hold retrieval constant to isolate the effect of wording.
        expanded.append((f"N{number}", q, facts, ranking))
    return expanded


def review_case(number, question, facts, ranking, titles, hits, evidence, result, status, elapsed):
    if not facts:
        group = "Kontrolle"
    elif ranking is None:
        group = "Wiki"
    elif question.startswith(("LAB", "Gateway")):
        group = "Technik kurz"
        if question.startswith("LAB"):
            facts = {doc: str(8000 + int(question.split()[0][3:])) for doc in facts}
    elif isinstance(number, str):
        group = "Technik Frage"
    else:
        group = "Sonstige"
    text = result["message"]["content"] if result else ""
    sent = [e["title"].split(" / ")[-1] for e in evidence]
    refs = [int(n) for m in MARKERS.finditer(text) for n in re.findall(r"[0-9]+", m.group())]
    return {
        "id": ("wiki-" if ranking is None else "vector-") + str(number),
        "group": group,
        "question": question,
        "expected": {titles[i]: value for i, value in facts.items()},
        "evidence": evidence,
        "answer": text,
        "status": status,
        "recall": len(facts.keys() & set(hits)) / len(facts) if facts else None,
        "context": all(
            any(
                title == titles[i] and re.search(rf"\b{re.escape(value)}\b", e["text"], re.I)
                for title, e in zip(sent, evidence, strict=True)
            )
            for i, value in facts.items()
        )
        if facts
        else None,
        "refs": len(refs),
        "valid": sum(n in {e["source"] for e in evidence} for n in refs),
        "tokens": result["eval_count"] if result else 0,
        "seconds": round(elapsed, 3),
    }


def report(rows, *, oracle=False, limited=False):
    assert len({r["id"] for r in rows}) == len(rows) == QUALITY_CASES
    if oracle:
        for row in rows:
            row["recall"] = None
    with NamedTemporaryFile("w", prefix="outline-synthetic-", suffix=".jsonl", delete=False, encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("Lokale synthetische Prüfdaten (nach Sichtung löschen):", file.name)
    for name in sorted({r["group"] for r in rows}):
        group = [r for r in rows if r["group"] == name]
        n = len(group)
        durations = sorted(r["seconds"] for r in group)
        answered = sum(r["answer"].strip() not in {"", "NICHT_BELEGT"} for r in group)
        print(
            name,
            f"n={n}",
            f"Freitext statt formaler Enthaltung {answered}/{n}",
            f"Verweise gültig {sum(r['valid'] for r in group)}/{sum(r['refs'] for r in group)}",
            f"Tokens Ø {mean(r['tokens'] for r in group):.1f}",
            f"p95 {durations[ceil(n * 0.95) - 1]:.2f}s",
        )
        if name != "Kontrolle":
            print(
                "Oracle,"
                if oracle
                else "Kontext,"
                if limited
                else f"Dokument-Recall {mean(r['recall'] for r in group):.3f},",
                f"Sollwerte im Kontext {sum(r['context'] for r in group)}/{n}, "
                f"Wert+Quelle {sum(r['status'].endswith('→ Wert+Quelle') for r in group)}/{n}",
            )
