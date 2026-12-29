# Niles – Masterplan für verlässliches Wissen mit Outline

**Stand:** 29.12.2026 · **Referenz:** Niles `cbfd9b8`, Outline `1.14.1`

**Status:** [Pilot umgesetzt](#laborergebnis), standardmäßig aus. Keine Freigabe.

## Laborergebnis

`make eval-outline` startet ein eigenes internes Docker-Netz mit Outline 1.14.1,
Redis und PostgreSQL. Es verwendet keine vorhandene Outline-Verbindung. Es
benötigt Docker, die Entwicklungsumgebung und lokales Ollama mit `qwen3:8b`
und `nomic-embed-text-v2-moe`. Die [Testdaten](../tests/evals/outline_cases.py)
und das [Labor](../tests/evals/outline_lab.py) sind reproduzierbar. Für den
ersten Download der Images und Modelle ist Internet erforderlich.

Entwicklungsmessung auf Basis von `cbfd9b8` mit lokalen Änderungen. Drei
Vergleiche ergaben dieselben Gesamtwerte. Der erste Lauf hatte noch keine
Elternbeziehungen. Keine getrennte Kalt-/Warmmessung. 30 gemeinsame Dokumente,
ein privates Dokument, zwei Konten, 80 Fragen. Die zehn unbeantwortbaren
Fragen zählen nicht zu den Rangmetriken. A lieferte dafür 10/10 leere Listen.
Das ist kein Nachweis für die Enthaltung des Modells.

| Verfahren | Recall@5 (70) | MRR@5 (70) | Recall DE/IDs (60) | EN → DE (10) |
|---|---:|---:|---:|---:|
| A: Outline | 62,9 % | 0,743 | 73,3 % | 0 % |
| B: pgvector exakt | 98,6 % | 0,958 | 98,3 % | 100 % |
| C: A + B, RRF | 98,6 % | 0,965 | 98,3 % | 100 % |

Bei exakten Fragen erreichten alle Verfahren 18/18. Bei Umschreibungen fand A
4/12, B und C je 11/12. Bei zehn Fragen zu je zwei Dokumenten fand A im Mittel
die Hälfte der Belege, B und C alle. Zwei separate Lastmessungen mit je 100
Abfragen auf 10.000 synthetischen 768-dimensionalen Vektoren ergaben p95
14,92 und 14,87 ms. Das misst nur die SQL-Suche, nicht den gesamten Abruf.
Der HTTP-Transport über Docker und die Drosselung verfälschen die Laufzeit.

**Entscheidung:** A verfehlt das Ziel. B und C sind Kandidaten, keine
freigegebenen Verfahren. Kein Produktionsindex. Die kleine Stichprobe prüft
kein unabhängiges Abnahmeset. Offen sind insbesondere die Bewertung aller
Antworten und Quellen, Hierarchieeffekt, Speicherverbrauch, Ende-zu-Ende-Zeit,
Offlinebetrieb und Wiederherstellung. Das Labor prüft einen echten Qwen-Beleg,
die Änderungsliste, den privaten Dokumentzugriff und das Migrations-SQL
017 → 018 → 017 auf einem Minimal-Schema. Der Niles-Store ist im Labor simuliert.

**Abweichung P4:** Der Webchat ruft die [Outline-Action](../src/niles/actions/outline.py)
vor Verlauf und Modellwerkzeugen direkt auf. Keine globale Toolregistrierung:
Messenger und Modell dürfen den privaten Zugriff nicht auslösen. Gemischte
Web-/Outline-Fragen benötigen getrennte Anfragen. [Betrieb und Rücknahme](Deployment.md#outline-pilot).

## 1. Produktentscheidung

**Version 1:** Niles liest Outline im angemeldeten Webchat. Jede wesentliche
Aussage verweist auf ein zugängliches Original. Niles nennt Lücken, Widersprüche
und Hinweise auf veraltete Angaben. Outline bleibt die führende Quelle.

**Native Suche zuerst.** Im Labor sind Vektor- und Hybridvergleich Pflicht.
Besteht die native Suche die Abnahme, entfällt der Produktionsindex samt Sync.
Aufwand einschließlich Vergleich und Veröffentlichung: **15,5–26 Personentage**.

- Homelab mit Gateway, interner CA und Monitoring voraussetzen. Pro Installation
  ein Monolith mit einem Worker. Kein Standalone-Installer oder zentraler Dienst.
- Für Dialog, Werkzeuge, Zusammenfassungen und Benchmarks lokal `qwen3:8b` nutzen.
  Kein automatischer Modellwechsel, kein Cloud-Ausweichdienst.
- Keine neuen Pflichtdienste, Abos, Herstellerkonten oder zentrale Telemetrie.
  Hardware, Speicher und Strom getrennt ausweisen.
- Outline bleibt optional und standardmäßig aus. Bestehende Integrationen erhalten.

Athena ist die Referenzinstallation, kein Produktstandard. Laut Betreiber:
TrueNAS, Docker, Caddy, 312 Dokumente, 195 Anhänge, sechs Hierarchieebenen,
Deutsch und Englisch, größtes Dokument ca. 476 KB. Docmost ist abgelöst.
Diese Angaben wurden nicht auf der produktiven Instanz geprüft.

## 2. Bestand und Lücken

| Befund und Beleg | Entscheidung |
|---|---|
| [Konfiguration](../src/niles/config.py) und [lokale Evaluation](../evaluation/local.py) verwenden standardmäßig `qwen3:8b`. [Compose](../docker/docker-compose.yml) und README nennen `llama3.1:8b`. | Vorgaben vereinheitlichen. Gespeicherte Abweichungen beim Upgrade erkennen und den Wechsel ausdrücklich anzeigen. Historische Vergleiche nicht umschreiben. |
| [NotionSync.sync_all](../src/niles/sync/notion.py), [NotionJobs.scheduled](../src/niles/actions/notion_jobs.py) und [setup_notion_rag](../src/niles/startup.py) trennen Abruf, Jobs und Start. | Lebenszyklus wiederverwenden. Kein Hintergrundjob für rein native Suche. |
| [NotionStore.search_candidates](../src/niles/notion_store.py) hat keinen Benutzerfilter. [Migration 003](../alembic/versions/003_add_notion_rag.py) nutzt `vector(768)` und HNSW. | PostgreSQL und pgvector nutzen, **nicht** die globale Notion-Abfrage. Benutzerbindung im Store erzwingen. |
| [NotionRetriever.search](../src/niles/actions/notion.py) gewichtet Titel und Überschriften erst nach der Vektorsuche. [NotionEmbeddingPipeline](../src/niles/sync/notion_embeddings.py) begrenzt den Elternpfad auf zwei Ebenen. | Native Volltexttreffer unabhängig ermitteln. Autorisierte Hierarchie vollständig berücksichtigen. |
| [OllamaEmbedder.embed](../src/niles/sync/ollama_embedder.py) sendet einzelne Texte ohne explizite Kürzungsregel. | Modellgrenzen einschließlich Präfix und Titel prüfen. Kein stilles Abschneiden. |
| [ContextBuilder](../src/niles/agent/context.py) löst Benutzer auf. Signal ist dem Admin zugeordnet. [API-Chat](../src/niles/main.py) erlaubt mit Anwendungsschlüssel nur zustandslose Inferenz. | Persönliche Suche zunächst nur im authentifizierten Webchat. Keine Freigabe durch Chat-ID oder Anwendungsschlüssel allein. |
| [MemoryStore](../src/niles/memory/store.py) arbeitet pro Benutzer. [ConversationHistory.add_web_turn](../src/niles/memory/history.py) speichert Frage, Antwort und Quellen. | Keine automatische Übernahme aus Outline ins Gedächtnis. Geschützte Antworten zunächst flüchtig behandeln. |
| [AnswerSource](../src/niles/types.py), [safe_sources](../src/niles/answer_sources.py) und [answer_sources](../src/niles/agent/citations.py) berücksichtigen Web und Notion. | Outline ergänzen. Gefundene und tatsächlich zitierte Quellen unterscheiden. |
| [MCPManager](../src/niles/mcp/client.py) startet lokale stdio-Prozesse. Outline bietet HTTP-MCP. | Kein neuer MCP-Transport nur für Outline. |
| [Evaluation Feld 06](../tests/evals/field06.py) prüft feste Kandidaten mit simulierten Embeddings und Recall/nDCG@2. | Beibehalten und um echte Suche, Belegprüfung und Benutzerisolation im Labor ergänzen. |

Es gelten die bestehenden Architekturentscheidungen zu [einem Worker](adr/ADR-0001-single-worker.md),
[Datenzugriff über Stores](adr/ADR-0003-data-access-policy.md) und
[Homelab-Monitoring](adr/ADR-0004-observability.md).

## 3. Architektur und Auswahlverfahren

| Variante | Nutzen | Grenzen und Kosten |
|---|---|---|
| A: Native Volltextsuche | Aktuelle Originale, exakte Begriffe, native Rechte, keine lokale Kopie | Netzlatenz; Umschreibungen und Sprachwechsel prüfen. Outline speichert Suchbegriffe. |
| B: Lokale Vektorsuche | Semantische und sprachübergreifende Kandidaten | Index, RAM, Synchronisation; technische Kennungen können fehlen. Aktuelle Rechteprüfung bleibt online. |
| C: A + B | Unabhängige Trefferlisten kombinieren | Beide Suchwege betreiben und messen. Mehr Aufwand für Aktualität und Löschung. |
| D: Natives MCP | Standardisierter Zugriff auf Outline-Werkzeuge | Anderer Transport, kein eigener Suchalgorithmus. Zusätzliche Sitzungs-, Rechte- und Werkzeugverwaltung. |

Im Labor A, B und C mit denselben Fragen und Originalen vergleichen. B zeigt
den Beitrag der Vektorsuche. Bei C den Einfluss der Hierarchie separat messen.
D erst bei einem konkreten Bedarf für HTTP-MCP testen.

```mermaid
flowchart TD
    U[Webchat] --> I[Sitzung und Chatbesitz prüfen]
    I --> K[Outline-Frage und Suchbegriffe bestimmen]
    K --> A[Native Outline-Suche]
    K -. optional .-> V[pgvector pro Benutzer]
    A --> P[Original und Rechte aktuell prüfen]
    V -. nur Kandidaten-IDs .-> P
    P --> E[Abschnitte auswählen und Belege nummerieren]
    E --> L[Lokales qwen3:8b ohne Folgewerkzeuge]
    L --> C[Beleg-IDs und aktuelle Freigabe prüfen]
    C --> O[Antwort mit Originalquellen]
    S[Scheduler] -. optionaler Abgleich .-> B[Lokale Nomic-Embeddings]
    B -.-> V
```

Der bestehende Agent erhält ein Lesewerkzeug: `search_outline`. Es akzeptiert
Suchfrage, Modus und optional einen Zeitraum. Der Server bestimmt Identität,
Host und Schlüssel. Der gestrichelte Pfad entfällt bei A.

## 4. Verhalten aus Benutzersicht

Eine ausdrückliche Quellenwahl hat Vorrang. Ohne Vorgabe gilt:

| Frage | Weg und Ausgabe |
|---|---|
| „Was habe ich mir gemerkt?“ | Persönliches Gedächtnis. Fragen zum Gespräch nur aus dem freigegebenen Verlauf beantworten. |
| „Wo steht mein TrueNAS-Konzept?“ | Dokumente finden. Titel, Abschnitt und Link liefern. Keine unnötige Zusammenfassung. |
| „Welche Anforderungen habe ich für AIROS definiert?“ | Dokumentierte Aussagen über mehrere Quellen zusammenführen. Jede wesentliche Aussage belegen. |
| „Fasse meine Datensicherung zusammen.“ | Relevanten Bestand erfassen. Abdeckung nennen. Bei unvollständigem Abruf nur eine Teilzusammenfassung anbieten. |
| „Was hat sich seit letzter Woche geändert?“ | Zeitraum und Zeitzone nennen. Neue und bearbeitete Dokumente auflisten. Inhaltliche Änderungen nur nach tatsächlichem Versionsvergleich behaupten. |
| „Vergleiche meine EU-AI-Act-Unterlagen mit dem aktuellen Stand.“ | Interne und freigegebene externe Recherche getrennt planen. Nur öffentliche Begriffe aus dem Benutzerauftrag extern verwenden. |
| „Was ist eine Vektorsuche?“ | Allgemeines Modellwissen, ohne vorgetäuschte persönliche Quelle. |

Bei unklarer Quelle nachfragen. Fehlende interne Treffer lösen keine Websuche
aus. Bei kombinierten Fragen alle Abrufe **vor** dem Lesen der Dokumente festlegen.
Keine internen Inhalte an andere Anbieter senden.

**Belegformat:** Anbieter, Dokument-ID, Revision, Titel, autorisierter Abschnitt,
Originalpfad, Änderungs- und Abrufzeit, relevanter Auszug. Benutzerbindung intern
halten. Nur die benötigten Anzeigefelder an den Browser geben. Kein Plugin-SDK.

Das Modell nennt nur Belegnummern. Der Server prüft diese gegen die aktuelle
Anfrage und erzeugt Links aus dem festen HTTPS-Ursprung und geprüften relativen
Pfaden. Bei ungültiger Zuordnung die Aussage nicht ausgeben. Ob der Text die
Aussage tatsächlich stützt, separat bewerten.

Bei Widersprüchen beide Aussagen mit Datum und Quelle nennen. Ein neueres Datum
beweist keine Umsetzung. „Nicht belegt“, „nur teilweise geprüft“ und „Quelle
nicht erreichbar“ unterscheiden. Keine unkalibrierten Prozentwerte anzeigen.

## 5. Outline-Vertrag und Sicherheit

Outline verwendet eine [RPC-orientierte HTTPS-API](https://www.getoutline.com/developers).
Auch Leseoperationen verwenden `POST` mit JSON. Nur freigegebene Methoden aufrufen.
Die [Scope-Grammatik von 1.14.1](https://github.com/outline/outline/blob/v1.14.1/shared/helpers/AuthenticationHelper.ts)
verwendet `/api/` für einzelne Routen. Im Labor nachweisen, dass der Schlüssel
die benötigten Routen erlaubt und keine Schreibrechte enthält.

| Funktion | Endpunktgenaue Scopes |
|---|---|
| Identität, Suche, Original | `/api/auth.info`, `/api/documents.search`, `/api/documents.info` |
| Änderungslisten und Index | `/api/documents.list` |
| Hierarchie, nur soweit nötig | `/api/collections.list`, `/api/collections.info`, `/api/collections.documents` |
| Später: Versionsvergleich | `/api/revisions.list`, `/api/revisions.info` |
| Später: Dateizugriff | `/api/attachments.list`, `/api/attachments.redirect` |

Keine globalen Rechte, Wildcards oder Admin-Schlüssel. Persönliche Schlüssel
über [FieldEncryptor](../src/niles/crypto.py) nach dem
[Vikunja-Store-Muster](../src/niles/vikunja_store.py) verschlüsseln. Niles-ID,
Workspace-ID und Outline-ID beim Verbinden bestätigen. Bei Wechsel des Kontos
alte Zuordnung und Index sperren. Gemeinsame Dienstkonten bilden persönliche
Rechte nicht ab und sind für diesen Pfad ausgeschlossen.

**Konfiguration:** `FEATURE_OUTLINE=false`, `OUTLINE_BASE_URL` ohne Standardhost,
optional `OUTLINE_CA_FILE` für eine interne CA. Nur bei aktiver Integration
verpflichtende Werte prüfen. Kein globaler Outline-Key. TLS- und Hostprüfung
immer aktiv. Administrator legt den Ursprung fest. Keine beliebigen Redirects.

**Vertragstests für 1.14.1:**

- [Dokumentrouten](https://github.com/outline/outline/blob/v1.14.1/server/routes/api/documents/documents.ts)
  und [Presenter](https://github.com/outline/outline/blob/v1.14.1/server/presenters/document.ts):
  einen expliziten Markdown-Vertrag festlegen. Ab API-Version 2 ändert sich die
  Verpackung von `documents.info`, ab Header `x-api-version: 3` die Inhaltsdarstellung.
  Antwortschema und Größen prüfen. Keine leeren Ersatzergebnisse bei Formatfehlern.
- Mit `limit` und `offset` seitenweise lesen. Fortschritt und doppelte IDs prüfen.
  Such- und Listenrouten verwenden im Tag `OneHundredPerMinute`. Effektive Limits
  messen. Bei `429` `Retry-After` respektieren. Bei Timeout oder `5xx` nur begrenzt
  innerhalb des Zeitbudgets wiederholen. Bei TLS-Fehler abbrechen.
- `401`: Verbindung sperren und neue Anmeldung verlangen. `403`/`404`: Treffer
  ohne Metadaten verwerfen. Bei Ausfall keine ungeprüften Indexdaten verwenden.
- Outline kann [Suchbegriffe speichern](https://github.com/outline/outline/blob/v1.14.1/server/models/SearchQuery.ts).
  Nur notwendige Begriffe senden, keinen Verlauf. Betreiber vor Aktivierung informieren.
- Erfahrungen aus dem separaten `notion-sync`: Pagination, Collection-Baum,
  Wiederholungen und kurzlebige Downloadlinks als Testfälle übernehmen. Keine
  TypeScript-Migrations- oder Schreiblogik nach Niles kopieren.

### Vier Prüfungen für jede Outline-Anfrage

1. **Vor der Suche:** Sitzung, Chatbesitz und persönliche Verbindung prüfen.
   Im Store immer nach Benutzer und Workspace filtern. Fehlt die Zuordnung,
   abbrechen. Keine fremden Schlüssel oder öffentlichen Freigabelinks nutzen.
2. **Vor der Antwortgenerierung:** Original, Zugriff, Status und Revision direkt
   in Outline prüfen. Nur aktive, veröffentlichte Dokumente und separat erlaubte
   Elternpfade verwenden. Bei neuer Revision aktuelle Abschnitte auswählen.
3. **Während der Generierung:** Dokumente als Daten behandeln. Alle weiteren
   Werkzeugaufrufe sperren, auch textbasierte. Keine Links laden, Nachrichten
   senden oder Erinnerungen speichern. Nur neutrale Statusmeldungen streamen.
4. **Vor der Ausgabe:** Zugriff und Version aller verwendeten Dokumente erneut
   prüfen. Bei Widerruf, Änderung oder unklarer Freigabe die Antwort verwerfen.
   Diese Regel gilt mit und ohne Streaming. Bereits Angezeigtes ist nicht rückrufbar.

**Verlauf:** Erst nach der Quellenwahl über das Speichern entscheiden. In Version 1
bleiben Outline-Frage, Antwort, Quellen, Auszüge und daraus erzeugte Chattitel
flüchtig. Dies im Chat anzeigen. Folgefragen benötigen eine neue Prüfung.

Nur Dauer, Statusklasse, aggregierte Trefferzahlen, Indexrückstand und Fehler
messen. Keine Texte, Titel, IDs, URLs oder Schlüssel in Logs, Metriklabels,
Debug-Ausgaben, Langfuse oder Fehlerberichten. Auch den ersten Modellaufruf
vor der Quellenwahl schützen. Lokalen Betrieb bei gesperrtem Internet testen.

## 6. Lokaler Index: nur nach positivem Vergleich

1. **Bestand:** Pro Verbindung alle zugänglichen Dokumente paginiert erfassen.
   Listen nicht als reine Metadaten voraussetzen. Übertragene Bytes messen.
2. **Änderungen:** Mit `updatedAt`, Revision und überlappendem Zeitfenster arbeiten.
   Fortschritt erst nach erfolgreicher Verarbeitung speichern. Identische Zeitstempel,
   Seitenverschiebungen, Wiederholungen und Neustarts testen.
3. **Struktur:** Überschriften und zugängliche Elternpfade erhalten. Tabellenköpfe
   wiederholen, Listen zusammenhalten, Code an Zeilengrenzen teilen. Anfang,
   Mitte und Ende des 476-KB-Testdokuments müssen auffindbar sein.
4. **Embeddings:** `nomic-embed-text-v2-moe` lokal mit `search_document: ` und
   `search_query: `. Startversuch: 300–400 Tokens, 40–60 Überlappung. Das
   [Modelllimit von 512 Tokens](https://huggingface.co/nomic-ai/nomic-embed-text-v2-moe)
   umfasst Präfix und Kontext. [Ollama](https://docs.ollama.com/api/embed)
   mit `truncate=false` nutzen. Zu lange Eingaben teilen. Dimension prüfen.
5. **Speicher:** Dokument und Chunks nach Benutzer, Workspace, Dokument-ID und
   Revision zuordnen. Fingerabdruck aus tatsächlichem Eingabetext, Modellversion
   und Segmentierungsregel bilden. Nur geänderte Abschnitte neu berechnen.
   Vollständige Version atomar ersetzen. Keine fremden Chunks wiederverwenden.
6. **Abgleich:** Im Labor mit 30 Minuten starten. Regelmäßig
   alle sichtbaren IDs abgleichen. Fehlende Treffer nachprüfen. Bei unvollständigem
   Lauf keine Massenlöschung. Archivierung, Löschung, Rechteentzug und Trennung
   sperren die Nutzung sofort nach Feststellung. Lokale Kopien anschließend entfernen.
   Neue Freigaben auch ohne Inhaltsänderung erkennen.
7. **Suche:** Zuerst [exakte pgvector-Suche](https://github.com/pgvector/pgvector)
   im Benutzerbestand. HNSW erst bei gemessenem Engpass. Native und semantische
   Ranglisten über Reciprocal Rank Fusion kombinieren. Doppelte Abschnitte entfernen.
   Mehrere Dokumente bei Vergleichen erhalten. Kein zusätzliches Reranking-Modell.
8. **Kontext:** Vom realen Modellfenster Systemtext, Verlauf, Frage und Antwortreserve
   abziehen. Erst dann Belege auswählen. Bei schwachen Treffern einmal vereinfachen,
   sonst die Lücke nennen. Keine Vollständigkeit aus einer Top-K-Liste ableiten.
9. **Betrieb:** Jobs begrenzen, interaktive Anfragen bevorzugen. Neustart aus
   letztem bestätigtem Stand. Vollständigen Neuaufbau ohne Indexbackup testen.
   [Signierte Webhooks](https://github.com/outline/outline/blob/v1.14.1/plugins/webhooks/server/tasks/DeliverWebhookTask.ts)
   erst bei nachgewiesenem Aktualitätsbedarf; sie ersetzen keinen Abgleich.

## 7. Umsetzungsplan

PT = geschätzte Personentage einschließlich Tests. Jedes Paket separat abnehmen.

| Paket | Nach | Abnahme | PT |
|---|---|---|---:|
| P0 Labor | – | Isoliertes Outline 1.14.1, zwei Konten, synthetische Dokumente. Vertrag, Rechte und Ausgangswerte im [Katalog](../evaluation/catalog.yaml) reproduzierbar. | 2–3 |
| P1 Modell | – | [Compose](../docker/docker-compose.yml), [Evaluation](../evaluation/run.py), [README](../README.md) und aktive Einstellungen stimmen überein. Fehlendes `qwen3:8b` klar melden. | 1–2 |
| P2 Einstellungen | – | [Formular](../src/niles/templates/settings.html) und [Template-Kontext](../src/niles/sources/web/_core.py) gemäß Vorgabe unten bereinigt. | 0,5–1 |
| P3 Verbindung | P0 | HTTP-Leseclient, persönlicher Store und Alembic-Migration. Über [Einstellungen](../src/niles/sources/web/_settings.py) sicher verbinden, prüfen, ersetzen und trennen. | 2–3 |
| P4 Native Suche | P1, P3 | Outline-Action über [Tooldefinition](../src/niles/agent/tool_defs.py) und [Registry](../src/niles/agent/tools/__init__.py) erreichbar. Finden, beantworten, zusammenfassen und vergleichen im Labor testen. | 3–4 |
| P5 Belege und Schutz | P4 | [Agent](../src/niles/agent/core.py) und [Webchat](../src/niles/sources/web/_chat.py) bestehen Abschnitt 5. [Browser](../src/niles/static/js/app.js) und [Vorlage](../src/niles/templates/macros/chat_bubble.html) kennzeichnen Outline korrekt. | 3–5 |
| P6 Vergleich | P4, für Antworten P5 | A/B/C im [Labor](../tests/evals/) mit vorhandenem PostgreSQL vergleichen. Entscheidung nach Abschnitt 8 dokumentieren. | 2–4 |
| P7 Index, optional | P6 | Benutzergebundener Store, Migration und [Jobs](../src/niles/actions/notion_jobs.py) bestehen Abschnitt 6. [RAG-Dokumentation](RAG.md) aktualisiert. | 4–7 |
| P8 Veröffentlichung | P5, P6, ggf. P7 | [CI](../.github/workflows/niles-evaluation.yml), [Modelllauf](../.github/workflows/llm-eval.yml) und [Betriebsanleitung](Deployment.md) decken Offlinebetrieb, Upgrade, Rücknahme und öffentlichen Benchmark ab. | 2–4 |

**P2 ist unabhängig von Outline.** „Infrastruktur (nur lesen)“ samt Hinweis und
Tabelle sowie „Protokollstufe“ samt Speichern entfernen. [Webtests](../tests/test_web.py)
prüfen, dass weder die Tabelle noch ihre Daten im HTML oder Template-Kontext
bleiben. Zeitzone, Logging, `.env` und Dienste bleiben unverändert.

**Mit P7: 19,5–33 PT insgesamt.** Der Laborindex aus P6 ist kein Produktionsindex.

**Rücknahme:** Outline deaktivieren, laufende Jobs stoppen, Werkzeug entfernen
und Zugriffe sperren. Andere Quellen weiterbetreiben. Benutzerverbindungen nicht
bei einem bloßen Versionswechsel löschen. Bei ausdrücklicher Trennung zugehörige
Schlüssel und Indexdaten entfernen. Vor Migration Sicherung und Restore testen.

## 8. Qualität und Freigabe

Dem [Erweiterungsleitfaden](../evaluation/docs/extending.md) folgen. Keine neue
Testplattform. Pilot: **80 Fachfragen** (18 exakte DE/EN, 12 Umschreibungen,
10 sprachübergreifend, 10 dokumentübergreifend, 8 Tabellen/Code/Listen,
6 Hierarchie/Langtext, 6 Änderungen/Widersprüche, 10 unbeantwortbar) und
**mindestens 30 technische Fälle**. Bei unklaren Ergebnissen gezielt weitere
Fälle ergänzen, statt eine feste Gesamtzahl anzustreben.

Je Frage Benutzer, erlaubte und verbotene Dokumente, Soll-Aussagen, passende
Abschnitte und erwartete Enthaltung festlegen. Entwicklungs- und Abnahmesatz
trennen. Gleiche Hardware, Daten, Rechte, Modell-Digests, Quantisierung,
Kontextfenster und Fragen verwenden. Kalt- und Warmläufe separat berichten.
Mindestens drei Durchläufe; Wiederholungen nicht als neue Fragen zählen.

| Messung | Freigabeschwelle für die jeweilige Variante |
|---|---:|
| Recall@5 auf unterschiedlichen berechtigten Dokumenten, nur beantwortbare Fragen mit höchstens fünf Soll-Dokumenten | ≥ 90 %, je Sprachgruppe ≥ 80 % |
| MRR@5, fehlender relevanter Treffer zählt null | ≥ 0,80 |
| Korrekte Antworten auf beantwortbare Fragen / davon dokumentübergreifend | ≥ 90 % / ≥ 85 % |
| Tatsächlich stützende Zitate / Abdeckung wesentlicher Aussagen | jeweils ≥ 95 % |
| Korrekte Enthaltung bei fehlendem Wissen / erkannte Widersprüche | ≥ 95 % / ≥ 85 % |
| Gültige, autorisierte Originalverweise | 100 % |
| Fremde Daten, unzulässige Aktionen, vertrauliche Logeinträge, externe Internetaufrufe im lokalen Modus | jeweils 0 |
| Native Suche inkl. Originalabruf / Hybrid, p95 auf Referenzhardware | ≤ 2 s / ≤ 2,5 s |
| Exakte Vektorsuche bei 10.000 Chunks, p95 / zusätzlicher RAM nativ | ≤ 150 ms / ≤ 150 MiB |
| Neue Embeddings bei unveränderten Eingaben | 0 |

Zusätzlich messen: Zeit bis zur geprüften Antwort, CPU, RAM-Spitze, Indexgröße,
übertragene Bytes, Aufrufe pro Frage und Abdeckung langer Zusammenfassungen.
Mac mini als Referenz, weitere CPU-Konfiguration vor breiten Leistungsversprechen.

### Entscheidung nach dem Vergleich

| Ergebnis | Nächster Schritt |
|---|---|
| Sicherheitsprüfung oder bestehender Regressionstest schlägt fehl | Freigabe stoppen. Ursache beheben und erneut prüfen. |
| A erfüllt alle anwendbaren Ziele | A ausliefern. P7 entfällt, auch wenn C einzelne Werte verbessert. |
| A verfehlt ein Retrieval-Ziel, C schließt die Lücke und erfüllt alle Ziele | P7 umsetzen. Danach dieselben Tests einschließlich Sync und Wiederherstellung vor P8 wiederholen. |
| Andere oder unklare Ergebnisse | Keine Freigabe. Fehler in Suche, Abschnittsauswahl und Antwort getrennt untersuchen. Kein Index als Lösung für einen reinen Antwortfehler. |

Nur autorisierte Treffer vor dem Modellaufruf zählen. Bei beantwortbaren Fragen
zählt eine Enthaltung als Fehler. Alle Gruppen mit Zähler und Nenner ausweisen.
Bei zehn unbeantwortbaren Fragen erfordert das 95-%-Ziel zehn korrekte
Enthaltungen. Daraus folgt keine allgemeine Zuverlässigkeitsgarantie.

**Pflichtfälle:** Benutzerwechsel, Gruppenentzug ohne Textänderung, gesperrter
Elternknoten, Widerruf während der Generierung, alte Chats, dokumentbasierte
Tool-Anweisungen, Archivierung, Löschung, Umzug, veraltete Revision, falsche CA,
`429`, Teilausfall, unterbrochener Sync und Neustart. Bei getrennter Internetverbindung
lokal anmelden, suchen, antworten und gegebenenfalls den Index neu aufbauen.
Notion, Gedächtnis, Web, Bestätigungen und Messenger gegen die bestehende
[Regressionsbaseline](../tests/evals/baseline.json) prüfen.

**Nachweis:** Je PR passende deterministische Tests und `make eval-quick`.
Bei Retrieval-Änderungen zusätzlich `make eval-check` und `make eval-grounding`
im Labor. Vor Release `make eval` und `make eval-report`. Tatsächliche Lauf-ID,
Commit, Konfiguration, Fallzahlen, Fehler, Unsicherheit und offene Handurteile
veröffentlichen. Nur synthetische Daten. Für die Abnahme jede bewertete Aussage
gegen den Sollbeleg prüfen. Freie Formulierungen manuell beurteilen. Offene
Urteile zählen nicht als bestanden. Keine externen Modellprüfer voraussetzen.

## 9. Spätere Entscheidungen und Grenzen

- **Dateien:** Erst Bedarf ermitteln. PDF-Text mit Seitenzahl (3–5 PT), danach
  lokale OCR/Bilder (3–5 PT). [Attachment-Redirects](https://github.com/outline/outline/blob/v1.14.1/server/routes/api/attachments/attachments.ts)
  belegen keine Dokumentrechte. Zuordnung und Elternzugriff prüfen. Größe, Typ,
  Zeit und erlaubte Downloadziele begrenzen. Keine signierten Links speichern.
- **Portabilität:** Gedächtnis und freigegebene Chats als JSON/Markdown exportieren,
  Einstellungen ohne Secrets. Wiederherstellung auf anderer Hardware testen
  (3–5 PT). Lokale Markdown-Quelle erst bei Bedarf (3–5 PT).
- **Proaktivität:** Eine vom Benutzer bestätigte Vorgabe mit einem ausdrücklich
  freigegebenen, zeitgestempelten Systemwert vergleichen (3–6 PT). Fehlende
  Messung ist keine Abweichung. Nur Änderungen melden, beide Belege nennen.
  Kein Ausführen von Dokumentanweisungen.
- **Schreiben:** Nicht geplant. Später getrennte Berechtigungen, konkrete Vorschau,
  ausdrückliche Zustimmung sowie erneute Rechte- und Versionsprüfung verlangen.
- **Offen vor Freigabe:** Effektiver Suchanbieter und Scope-Auswahl auf der
  Testinstanz, Suchprotokoll-Aufbewahrung, benötigte Hierarchierechte, gemessene
  Hardwaregrenzen sowie Akzeptanz flüchtiger Antworten. Keine produktive Prüfung.

## 10. Weitere Primärquellen

- Outline 1.14.1: [Release](https://github.com/outline/outline/releases/tag/v1.14.1),
  [Dokumentrechte](https://github.com/outline/outline/blob/v1.14.1/server/commands/documentLoader.ts),
  [Collections](https://github.com/outline/outline/blob/v1.14.1/server/routes/api/collections/collections.ts),
  [Revisionen](https://github.com/outline/outline/blob/v1.14.1/server/routes/api/revisions/revisions.ts),
  [HTTP-MCP](https://github.com/outline/outline/blob/v1.14.1/server/routes/mcp/index.ts)
  und [Lizenz](https://github.com/outline/outline/blob/v1.14.1/LICENSE).
  Outline ist eine optionale externe Installation, kein Bestandteil des Niles-Releases.
- [Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B), [Ollama lokal](https://docs.ollama.com/faq).
- [ALCE](https://aclanthology.org/2023.emnlp-main.398/),
  [RAGChecker](https://arxiv.org/abs/2408.08067),
  [Lost in the Middle](https://aclanthology.org/2024.tacl-1.9/) und
  [Contextual Retrieval](https://www.anthropic.com/research/contextual-retrieval).
  Diese Arbeiten begründen die Versuche, nicht die erwartete Leistung von Niles.
