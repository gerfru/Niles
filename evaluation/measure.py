"""P27: check a synthetic workload grid and calculate descriptive statistics offline."""

import csv
import math
import statistics
import sys
from itertools import product

COLUMNS = (
    "profil aufgabe zustand parallel runde konto status start_ms sichtbar_ms ende_ms ram_mib modell_mib token".split()
)


GROUPS = list(product(("chat", "kalender", "dokument"), ("kalt", "warm"), ("1", "2")))


def summarize(records, rounds):
    if rounds < 1:
        raise ValueError("Keine Wiederholungen")
    if len({r["profil"].strip() for r in records}) != 1 or not records[0]["profil"].strip():
        raise ValueError("Genau ein Profil je Datei erforderlich")
    groups = GROUPS
    expected = {(*g, str(i), u) for g in groups for i in range(1, rounds + 1) for u in "AB"[: int(g[2])]}
    seen = {}
    for r in records:
        key = tuple(r[k] for k in COLUMNS[1:6])
        if key not in expected or key in seen or r["status"] not in {"ok", "fehler", "abbruch"}:
            raise ValueError(key)
        # CSV stores numbers as text. JSON booleans are never measurements.
        fields = ("start_ms", "ende_ms")
        if r["status"] == "ok":
            fields += ("sichtbar_ms", "ram_mib", "modell_mib")
            if type(r["token"]) not in (int, str):
                raise ValueError(key)
        if any(type(r[k]) not in (int, float, str) for k in fields):
            raise ValueError(key)
        start, end = float(r["start_ms"]), float(r["ende_ms"])
        if not (0 <= start < end < math.inf):
            raise ValueError(key)
        if r["status"] == "ok":
            if not start <= float(r["sichtbar_ms"]) <= end:
                raise ValueError(key)
            if not all(0 < float(r[k]) < math.inf for k in ("ram_mib", "modell_mib")) or int(r["token"]) < 1:
                raise ValueError(key)
        seen[key] = r
    if missing := expected - seen.keys():
        raise ValueError(f"{len(missing)} fehlende Messungen")
    result = []
    for group in groups:
        rows = [r for key, r in seen.items() if key[:3] == group]
        if group[2] == "2":
            for i in range(1, rounds + 1):
                pair = [seen[(*group, str(i), u)] for u in "AB"]
                if max(float(r["start_ms"]) for r in pair) >= min(float(r["ende_ms"]) for r in pair):
                    raise ValueError(f"Keine Überlappung: {group}, {i}")
        ok = [r for r in rows if r["status"] == "ok"]
        stats = [
            *group,
            len(rows),
            len(ok),
            sum(r["status"] == "fehler" for r in rows),
            sum(r["status"] == "abbruch" for r in rows),
        ]
        maxima = []
        for field in ("sichtbar_ms", "ende_ms"):
            times = sorted(float(r[field]) - float(r["start_ms"]) for r in ok)
            maxima.append(times[-1] if times else "")
            stats.extend((statistics.median(times), times[math.ceil(0.95 * len(times)) - 1]) if times else ("", ""))
        stats.extend(max((float(r[k]) for r in ok), default="") for k in ("ram_mib", "modell_mib"))
        result.append([*stats, sum(int(r["token"]) for r in ok), *maxima])
    return result


def has_failure(rows):
    """Absolute failures in the current workload need no comparable baseline."""
    return any(isinstance(row, dict) and row.get("status") in ("fehler", "abbruch") for row in rows)


def regression(reference, current, limits):
    """Only compare relative metrics for the same verified profile and workload."""
    if current and has_failure(current):
        return "verletzt"
    if not reference or not current:
        return "offen"
    profiles = {r["profil"].strip() for r in reference + current}
    if len(profiles) != 1:
        return "offen"
    old, new = (summarize(rows, limits["runden"]) for rows in (reference, current))
    if any(row[5] or row[6] for row in old):
        return "offen"
    for a, b in zip(old, new, strict=True):
        for i in (8, 10, 11, 12):
            if a[i] <= 0:
                return "offen"
            limit = limits["p95_prozent" if i < 11 else "speicher_prozent"]
            if b[i] * 100 > a[i] * (100 + limit):
                return "verletzt"
    return "innerhalb der Grenzen"


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file, delimiter=";"))
    data = summarize(rows, int(sys.argv[2]))
    out = csv.writer(sys.stdout, delimiter=";")
    out.writerow(
        "aufgabe zustand parallel n ok fehler abbruch sichtbar_median_ms sichtbar_p95_ms ende_median_ms ende_p95_ms ram_max_mib modell_max_mib token_summe sichtbar_max_ms ende_max_ms".split()
    )
    out.writerows(data)
