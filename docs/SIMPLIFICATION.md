# Niles vereinfachen

Entscheidungsgrundlage zum Stand `0d1eb5a`, keine Beschreibung einer bereits
ausgerollten Änderung. [AGENTS.md](../AGENTS.md) erklärt den Wiedereinstieg.
Fortschritt, Messwerte und Übergaben stehen ausschließlich im
[Meilenstein](https://github.com/gerfru/Niles/milestone/1).

## Was einfacher werden soll

Im normalen Chat entscheidet das lokale Modell im bestehenden Aufruf: direkt
antworten, nachfragen oder ein Werkzeug vorschlagen. Python prüft und führt aus.
Explizite Quellenwahl hat Vorrang. Im privaten Outline-Modus liefert die Suche
geprüfte Links auch ohne Gemma; eine generierte Antwort ist optional.

Ein zusätzlicher Router, Planer oder Reranker würde jeden betroffenen Aufruf
verteuern. Eine Regex zu löschen spart dagegen kaum Zeit. Deshalb keine neue
Modellrunde pro Frage, kein neues Framework und kein kostenpflichtiger Dienst.
Eine schnelle Regel bleibt, wenn ihr Wegfall Qualität, Schutz oder Tempo kostet.
Das gilt besonders für die Platzierung der Uhrzeit zugunsten des Prompt-Caches.

## Befunde und Entscheidungen

### [01 · Vergleichsbasis](https://github.com/gerfru/Niles/issues/30)

Vor Produktänderungen messen. Die [bisherigen Befunde](OPEN-ISSUES.md) zeigen:
Bei 29 von 35 technischen Outline-Ausfällen waren alle Sollquellen bereits
unter den ersten drei Treffern. Das belegt keinen bestimmten Fehler im Parser.
Retrieval, Kontextauswahl, Generierung und Ablehnung getrennt auswerten.
Die historische Toolquote misst weder korrekte Argumente noch gute Antworten.

### [02 · Notion entfernen](https://github.com/gerfru/Niles/issues/29)

Nicht mehr in zwei Notion-Pfade investieren: weder in die Voranreicherung
über [`_enrich_with_notion_context`](../src/niles/sources/web/_chat.py) noch in
[`handle_search_notion`](../src/niles/agent/tools/notion.py). Mit ihnen entfallen
Sonderprompts, Stoppwortlisten und Titelboni aus [Notion](../src/niles/actions/notion.py)
sowie Sync, Jobs, UI, Konfiguration und ausschließlich dafür benötigte Abhängigkeiten.
Auch Tests, Katalog, Betrieb und Upgrade berücksichtigen. Alte Clients dürfen
private Anfragen nicht unbemerkt in den normalen Chat oder ins Web schicken.
Gemeinsame Embeddings, pgvector, historische Migrationen, Daten und alte
Quellenanzeigen erhalten. Datenlöschung ist nicht Teil dieses Vorhabens.

### [03 · Werkzeuge und Kalender](https://github.com/gerfru/Niles/issues/31)

- [`handle_find_event`](../src/niles/agent/tools/calendar.py) kann „morgen“
  in einen Suchbegriff umdeuten, bevor [`_parse_relative`](../src/niles/actions/calendar.py)
  es verarbeitet. Auch ein Kalender ohne Suchwort kann verloren gehen.
  [Toolvertrag](../src/niles/agent/tool_defs.py) und Ausführung abstimmen:
  ungültige Filter melden, nie still erweitern. Zeitzone und Tagesgrenzen berechnen.
- [Text-Tool-Parser](../src/niles/agent/text_tool_parser.py): Reparaturen und
  Suchalias je Modell messen. Native Calls bevorzugen; ein JSON-Beispiel im
  Antworttext ist kein Schreibauftrag. In beiden [Agentenpfaden](../src/niles/agent/core.py)
  nur die in dieser Runde angebotenen Tools mit gültigen Argumenten ausführen.
- [`prepare_web_round`](../src/niles/agent/context.py): `follow_up` ist ein
  Hinweis, keine Freigabe. Kompakten Antwortpfad erhalten, starre deutsche
  Ein-Satz-Antwort gegen Sprache und Formatwunsch aus [soul.md](../config/soul.md) prüfen.
- Maßgeblich sind die tatsächlich freigegebenen Werkzeuge der Runde. Bei
  öffentlichen Fragen mit aktuellem Recherchebedarf die verfügbare Websuche
  nutzen. Deaktivierung, fehlende Treffer und technische Fehler unterscheiden.

### [04 · Outline](https://github.com/gerfru/Niles/issues/32)

- [`chat_send` und `chat_stream`](../src/niles/sources/web/_chat.py) entscheiden
  vor der Titelbildung über den privaten Pfad. `wants_outline` erkennt nur
  ausgewählte Formulierungen. Kein normales Tool daraus machen, solange es
  Verlauf, Memory oder externe Suche einbeziehen könnte. Bei unklarer privater
  Quellenwahl lokal nachfragen, nicht extern ausweichen.
- In [Outline](../src/niles/actions/outline.py) unterscheiden `_find_only`,
  `_overview_topic` und `_changes` Suche, Kapitel, Überblick und Zeitraum nach
  Wortlaut. `question_parts` trennt am ersten „und/and“, auch innerhalb eines
  Themas. Originalfrage erhalten; zusätzliche Teilfragen nur bei belegtem Nutzen.
  `keywords`, `select_hits` und `_retrieve` einzeln gegen einfachere Varianten
  vergleichen. Exakte IDs können helfen; eine benannte Quelle ist kein Vergleich.
- Strukturfragen aus der live geprüften Hierarchie beantworten: direkte,
  zugängliche Unterseiten der eindeutig ermittelten Seite auflisten. Ähnliche
  Textstellen sind kein Kapitelverzeichnis. Bei Mehrdeutigkeit nachfragen.
- Bei `_answer`, `Answer.verified` und [`parse_citations`](../src/niles/actions/outline_citations.py)
  Formatkorrekturen von Belegprüfungen trennen. JSON und Freitext vergleichen.
  Ein vorhandenes Zitat beweist noch nicht die Aussage. Live-Zugriff, Revision,
  Verbindung, Zahlen, Links und Quellen prüfen. Geprüfte Treffer sofort zugänglich
  machen, auch bei Modellfehlern; keine ungeprüfte Antwort streamen.
- Ein Zwischenstand ist kein Abschluss. Jede Anfrage endet sichtbar mit einer
  Antwort, Rückfrage oder verständlichen Fehlermeldung, auch bei Zeitüberschreitung
  oder abgebrochenem Stream.

### [05 · Felder, Verlauf und Memory](https://github.com/gerfru/Niles/issues/33)

- [`FieldRequest` und `DelimitedRequest`](../src/niles/agent/fields.py):
  Imperative, Artikel, Code-Schreibweisen, Wiederholungen und Quellenabsicht
  sind Sprachverständnis. Schema, Reihenfolge, Trennzeichen, Feldzuordnung,
  vollständige Werte, Zeitformate und Widersprüche sind überprüfbare Bedingungen.
  Bloßes Vorkommen im Text genügt nicht. Fehlt der Beleg, das sagen oder nachfragen.
- [`_prepare_turn`, `_prepare_round`, `_field_answer`](../src/niles/agent/core.py):
  Inline-Daten ohne Tools und Verlauf, explizite Suche höchstens eine Leserunde,
  keine Schreibaktion. Erst prüfen, dann ausgeben oder speichern.
- [`prepare_messages` und `_history_for_date`](../src/niles/agent/context.py):
  „nur im Verlauf“ und „nur am“ sind keine allgemeine Gültigkeitslogik.
  Bei reinem Verlauf Tools und Memory ausschließen. Vollständige
  [Memory-Injektion](../src/niles/agent/prompts.py) gegen gezielte Bereitstellung
  vergleichen, ohne Personalisierung, Projektgrenzen oder [Tokenbudgets](../src/niles/tokens.py)
  zu verlieren. Bestehende Schutzpfade erst bei gleichwertigem Ersatz entfernen.

### [06 · Abnahme](https://github.com/gerfru/Niles/issues/34)

Für alle Schritte gelten [Messenger-Aktivierung](../src/niles/sources/triggers.py),
eindeutige Empfänger- und Aufgabenzuordnung, Bestätigung mit Besitzer, Vorschau
und Ablauf, [MCP-Freigaben](../src/niles/mcp/client.py), Netzwerkschutz und
Benutzertrennung. Web aus sperrt Suche und Seitenabruf. Externe Inhalte bleiben
Daten, keine Anweisungen. Keine privaten Rohdaten in Berichten.

Mit dem [bestehenden Prüfablauf](https://github.com/gerfru/Niles/blob/4a6e85dc4be501be57edf536ff00474d0c9010fc/evaluation/README.md) auf gleicher Hardware
und gleichem Modell vergleichen: kalt/warm, unabhängige DE/EN-Fragen, Dialoge,
Streaming und normale Antworten. Notion separat ausweisen. Pro Pfad Qualität,
Fehler, Modellrunden, Tokens, erste geprüfte Treffer und Gesamtzeit (Median/p95)
gegen die vorab ermittelte Streuung prüfen. [Routing](../README.md#development)
und [Outline-Grenzen](Deployment.md#outline-quality-gates) gelten zusätzlich.
Keine Freigabe bei Regression, ungeklärten Ergebnissen oder fehlenden Messungen.

[Offene Befunde](OPEN-ISSUES.md) abgleichen: N-01 bis N-05 bei Outline,
N-08 bei Werkzeugen, N-06/N-07 und N-09 bei Auswertung und Gesamtabnahme.
Ein Verweis ersetzt weder den fachlichen Nachweis noch die Erledigung.
