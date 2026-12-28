# SPDX-License-Identifier: AGPL-3.0-only
"""Display-only fields shared by calendar and contact fragments."""

import logging
import re
from collections import Counter
from urllib.parse import urlsplit

from pydantic import ValidationError

from niles.sync.ical_parser import ICS_PARTIAL, IcsReport

logger = logging.getLogger(__name__)

_ICS_HELP = {
    "Detached occurrence": "Als Einzeltermin importiert. Die Hauptserie fehlt. Prüfe, ob die ganze Serie im Ursprungskalender freigegeben ist.",
    "Missing recurrence master": "Hauptserie fehlt. Prüfe die Serie und ihre Ausnahmen im Ursprungskalender.",
    "Invalid calendar event": "Startzeit fehlt oder ist nicht lesbar. Prüfe Startdatum und Zeitzone.",
    "Invalid calendar end date": "Endzeit nicht lesbar. Prüfe Enddatum und Zeitzone.",
    "Missing calendar UID": "Termin-ID fehlt. Lass den Anbieter den ICS-Export prüfen.",
    "Duplicate calendar UID": "Mehrere Termine haben dieselbe ID. Lass den Anbieter den ICS-Export prüfen.",
    "Calendar recurrence exceeds the occurrence limit": "Mehr als 500 Wiederholungen im Abgleichzeitraum. Grenze die Serie ein.",
    "Unsupported recurrence exception": "Serienausnahme nicht unterstützt. Prüfe die geänderte Wiederholung.",
    "Unsupported calendar recurrence dates": "Zusätzliche Seriendaten werden nicht unterstützt. Lege sie bei Bedarf als Einzeltermine an.",
}


def source_host(url: str) -> str:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not host or any(c in host for c in "\\% "):
        return ""
    return host


def source_name(name: str, fallback: str) -> str:
    # Older default names could include userinfo or query parameters.
    if not name.strip() or any(part in name for part in ("//", "@", "?", "#")):
        return fallback
    return name.strip()


def display_sources(rows: list[dict]) -> list[dict]:
    sources = []
    for row in rows:
        host = source_host(row.get("url", ""))
        kind = row.get("source_type", "carddav")
        name = source_name(row["name"], host or ("Kontakte" if kind == "carddav" else "Kalender"))
        raw = row.get("last_error") or ""
        error = "Abgleich fehlgeschlagen. Bitte Verbindung prüfen." if raw else None
        report = None
        code, _, payload = raw.partition(":")
        partial = kind == "ics" and code == ICS_PARTIAL
        contact_help = []
        if kind == "carddav" and raw:
            match = re.fullmatch(
                r"CardDAV: (\d{1,9}) von (\d{1,9}) Kontakten synchronisiert\.(?: Ohne Namen: (\d{1,9})\.)?", raw
            )
            if match and int(match[1]) < int(match[2]):
                imported, total = int(match[1]), int(match[2])
                unnamed = int(match[3] or 0)
                partial = imported > 0
                error = f"{imported} von {total} Kontakten synchronisiert."
                if unnamed:
                    contact_help.append(
                        f"Ohne Namen: {unnamed}. Ergänze im Adressbuch einen Namen oder eine Organisation."
                    )
                if total - imported > unnamed:
                    contact_help.append("Prüfe, ob sich die Kontaktkarten beim Anbieter öffnen lassen.")
            else:
                contact_help.append("Prüfe die CardDAV-Adresse, den Benutzernamen und das App-Passwort beim Anbieter.")
        elif partial:
            error = "Teilweise synchronisiert. Keine Termine gelöscht."
            if payload:
                try:
                    report = IcsReport.model_validate_json(payload)
                except ValidationError:
                    logger.warning("Invalid ICS sync report for source %d", row["id"])
        sources.append(
            {
                "id": row["id"],
                "name": name,
                "host": host if host != name.casefold() else "",
                "source_type": kind,
                "writable": row.get("writable", False),
                "last_synced": row.get("last_synced"),
                "last_error": error,
                "partial": partial,
                "contact_help": contact_help,
                "report": report,
                "issues": [
                    (
                        issue,
                        _ICS_HELP.get(issue.reason, "Serienregel nicht lesbar. Prüfe die Wiederholung im Kalender."),
                    )
                    for issue in report.details
                ]
                if report
                else [],
            }
        )
    counts = Counter(src["name"].casefold() for src in sources)
    for src in sources:
        if counts[src["name"].casefold()] > 1:
            src["name"] = f"{src['name']} · #{src['id']}"
    return sources


def source_error(exc: ValueError) -> str:
    message = str(exc)
    if message in {
        "Nur HTTPS-URLs sind erlaubt",
        "Interne Adressen sind nicht erlaubt",
        "URL ist zu lang (max 2048 Zeichen)",
        "Name ist zu lang (max 200 Zeichen)",
        "Diese Quelle existiert bereits.",
    }:
        return message
    return "Quelle konnte nicht hinzugefügt werden. Bitte Adresse und Einstellungen prüfen."
