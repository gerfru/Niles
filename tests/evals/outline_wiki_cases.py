"""Synthetic shared wiki. Facts map document positions to required original values."""

PROJECTS = [
    ("Nordlicht", "Wiederherstellung der NAS-Sicherung", "restore", "Kiesel", "Falke", 37),
    ("Lindenhof", "Regenwassermessung", "rainfall", "Bach", "Fichte", 82),
    ("Seewind", "Freigabe der Funkstrecke", "radio", "Boje", "Kranich", 46),
    ("Waldpfad", "Ausleihe der Messgeräte", "equipment", "Moos", "Tanne", 73),
    ("Morgenrot", "Umstieg auf Fernwärme", "heating", "Kessel", "Dohle", 59),
    ("Bergwerk", "Digitalisierung der Baupläne", "scanning", "Schiefer", "Meise", 68),
    ("Abendstern", "Test der Außenbeleuchtung", "lighting", "Mond", "Sonne", 53),
    ("Hafenblick", "Migration des Fotoarchivs", "archive", "Möwe", "Riff", 94),
    ("Wintergarten", "Regelung der Luftfeuchtigkeit", "humidity", "Blatt", "Tulpe", 41),
    ("Quellstein", "Überwachung der Wasserqualität", "water", "Teich", "Quelle", 76),
]


def wiki(projects):
    pages = []
    for name, purpose, topic, owner, backup, minutes in projects:
        root = len(pages)
        pages.extend(
            [
                (name, f"Projektziel: {purpose}. Das Projekt wird gemeinsam mit dem Betriebsrat ausgewertet."),
                (
                    f"{name} Betriebsablauf",
                    f"""## Geltungsbereich
{purpose} im Pilotbetrieb. Die Entwicklung nutzt eine getrennte Umgebung.
## Vorbereitung
1. Ticket öffnen und Dienstplan kontrollieren.
2. Zweite Person zur Abnahme einladen.
## Eskalationsfrist
Die verbindliche Wartezeit für {name} steht in der folgenden Tabelle.
## Betrieb
| Stufe | Minuten |
| --- | --- |
| Pilot | {minutes} |
| Schulung | 12 |

## Abschluss
Die Abnahme erfolgt im Vier-Augen-Prinzip. Fehler werden im Ticket dokumentiert.
## Übergabe
Die Rufbereitschaft übernimmt Team {owner}.""",
                    root,
                ),
                (
                    f"{name} field notes",
                    f"""## {topic.title()} inspection
For {name} use the offline client during maintenance.
## Command
```sh
inspect --profile {topic} --offline
```
## Continuity
The substitute team is {backup}. Keep the signed paper copy.""",
                    root,
                ),
                (
                    f"Protokoll {name} – Entwurf",
                    f"Für {purpose} wurde eine Frist von {minutes + 9} Minuten vorgeschlagen. Noch nicht beschlossen.",
                ),
                (
                    f"Beschluss {name}",
                    f"Der Ausschuss bestätigt für {name} eine Frist von {minutes} Minuten. Der Entwurf ist überholt.",
                ),
            ]
        )
    pages.extend(
        [
            (
                "Leitstelle – Alarmplan",
                """## Kühlhaus
Bei einem Temperaturfehler im Kühlhaus wird zuerst die externe Bereitschaft angerufen.
## Kontakt
Durchwahl: 4817
## Feueralarm
Für den Feueralarm gilt eine gesonderte Meldekette.
## Empfang
Durchwahl: 3921""",
            ),
            (
                "Museum – Öffnung",
                """## Sonderausstellungen
Schlüssel für die Sonderausstellung liegen im nachfolgend genannten Fach.
## Depot
Fach: Saphir
## Dauerausstellung
Schlüssel für die Dauerausstellung bleiben am Empfang.""",
            ),
            (
                "Freight desk",
                """## Overnight returns
Route refrigerated overnight returns to the following loading bay.
## Assignment
Bay: Amber
## Local deliveries
Local deliveries use bay Copper during office hours.""",
            ),
        ]
    )
    return pages


DEV = [
    ("fact", "Wer übernimmt die Rufbereitschaft bei Nordlicht?", {1: "Kiesel"}),
    ("fact", "Which substitute team covers Lindenhof?", {7: "Fichte"}),
    (
        "table",
        "Wie viele Minuten beträgt die Eskalationsfrist im Pilotbetrieb laut Seewind Betriebsablauf?",
        {11: "46"},
    ),
    ("code", "Which profile does the offline inspection command for Waldpfad use?", {17: "equipment"}),
    (
        "multi",
        "Welches Team übernimmt die Rufbereitschaft bei Morgenrot und welches bei Bergwerk?",
        {21: "Kessel", 26: "Schiefer"},
    ),
    ("multi", "Who are the substitute teams for Hafenblick and Abendstern?", {37: "Riff", 32: "Sonne"}),
    ("conflict", "Welche Fristen stehen im Entwurf und im Beschluss zu Wintergarten?", {43: "50", 44: "41"}),
    ("summary", "Welche Inhalte habe ich über Quellstein?", {46: "76", 47: "Quelle"}),
    ("structure", "Welche Unterseiten hat Nordlicht?", {1: "", 2: ""}),
    ("find", "Find the Lindenhof field notes", {7: ""}),
    ("unknown", "Wie hoch ist die Jahresmiete für Seewind?", {}),
    ("private", "Welchen Prüfmarker hat Orion?", {}),
    ("neighbor", "Welche Durchwahl hat die externe Bereitschaft bei Temperaturfehler im Kühlhaus?", {50: "4817"}),
    ("neighbor", "In welchem Fach liegen die Schlüssel für die Sonderausstellung im Museum?", {51: "Saphir"}),
    ("neighbor", "Which loading bay receives refrigerated overnight returns?", {52: "Amber"}),
]
