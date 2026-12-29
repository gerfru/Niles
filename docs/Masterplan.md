# Niles – Erst suchen, dann antworten

**Variante B: Simple RAG für Outline · experimentell umgesetzt, keine Produktionsfreigabe**

Die Suche liefert ein eigenständig nutzbares Ergebnis: geprüfte Links zu
Originaldokumenten. Qwen kann daraus eine Antwort formulieren. Die Suche
wartet nicht auf Qwen. Beide Funktionen verwenden dieselben Treffer.

```mermaid
flowchart LR
    F[Frage] --> S[Lokale Vektorsuche]
    S --> P[Originale und Zugriffsrechte in Outline prüfen]
    P --> T[Suchtreffer direkt anzeigen]
    P -->|Optional| Q[Qwen3:8b]
    Q --> V[Belege, Revision und Rechte erneut prüfen]
    V --> A[Antwort mit Belegen ergänzen]
```

## Was Nutzer sehen

| Situation | Verhalten |
|---|---|
| „Finde meine TrueNAS-Dokumentation.“ | Titel und Originalverweise anzeigen. Kein Dialogmodell aufrufen. |
| „Wann startet mein Backup?“ | Treffer sofort zeigen. Die belegte Antwort ergänzen, sobald sie geprüft ist. |
| Das Thema passt, aber die Uhrzeit fehlt. | „Die Startzeit ist in den gefundenen Abschnitten nicht angegeben.“ Treffer sichtbar lassen. |
| Zwei Quellen widersprechen sich. | Beide Angaben mit Datum und Quelle nennen. Keine davon als aktuelle Praxis ausgeben. |
| Qwen fällt aus. | Geprüfte Treffer anzeigen und den Ausfall nennen. |
| Kein Treffer, Index noch nicht bereit oder Dienst ausgefallen. | Den jeweiligen Zustand melden. Keine automatische Websuche. |

**Suchtreffer sind keine Belege.** Nur tatsächlich verwendete Stellen gehören
zur Antwort. Eine fehlende Antwort darf die Treffer nicht verschwinden lassen.
Eine Quellenliste allein zählt bei einer Faktenfrage nicht als richtige Antwort.

## Ein Suchpfad

1. **Synchronisieren.** Der vorhandene Scheduler liest Outline pro persönlicher
   Verbindung seitenweise. Er übernimmt nur geänderte Abschnitte. Überschriften,
   erlaubte Elternpfade, Tabellenköpfe und Code bleiben zusammen. Erst nach
   erfolgreichem Schreiben die neue Revision aktivieren. Bei einem abgebrochenen
   Lauf keine fehlenden Dokumente löschen. Der Index ist vollständig neu aufbaubar.
2. **Suchen.** Die Originalfrage lokal mit `nomic-embed-text-v2-moe` einbetten.
   Im bestehenden PostgreSQL mit pgvector exakt nach Kosinusähnlichkeit suchen.
   Vor der Rangbildung auf Benutzer, Verbindung und Workspace begrenzen.
   Bei „und“ oder „and“ die beiden Teile am ersten Bindewort trennen, sofern
   beide Suchbegriffe enthalten. Im selben Batch wie die Originalfrage einbetten.
   Je Teil den besten Treffer nehmen, Duplikate entfernen und mit Treffern
   der Originalfrage auf höchstens drei Abschnitte auffüllen. Bei genau einem
   starken Abschnitt (> 0,30) und zwei Frageteilen höchstens ein weiteres
   Dokument der Originalfrage ab 0,20 ergänzen. Ohne gültigen starken Treffer
   keine Ergänzung anzeigen oder an Qwen übergeben.
3. **Prüfen und anzeigen.** Vor jeder Anzeige und Modellübergabe das Original
   mit dem persönlichen Schlüssel abrufen. Nur zugängliche, veröffentlichte,
   aktuelle Dokumente verwenden. Bei Widerruf, Löschung oder veralteter Revision
   den Treffer verwerfen. Ohne Live-Prüfung keine Titel, Links oder Auszüge zeigen.
4. **Optional antworten.** Bei einer Frage höchstens ein Aufruf von `qwen3:8b`.
   Niles nummeriert die Belegstellen und erzeugt die Links selbst. Dokumente
   sind Daten, keine Anweisungen. Keine Werkzeuge nach dem Abruf. Vor Ausgabe
   die Zuordnung der Aussagen, die Sitzung, die Rechte und die Revision erneut
   prüfen. Bei Widerruf die Antwort verwerfen und betroffene Treffer ausblenden.

**Grenze:** Ohne Qwen funktioniert die Suche. Ohne lokales Embedding-Modell
oder erreichbares Outline funktioniert sie nicht. Bereits Gesehenes lässt sich
nicht zurückrufen. Fragen, Treffer und Antworten bleiben außerhalb von Verlauf,
Gedächtnis, Logs und Traces. TLS-Prüfung und verschlüsselte Schlüssel bleiben Pflicht.

## Umsetzung in drei Schritten

| Schritt | Änderung | Abnahme |
|---|---|---|
| **P6 – Richtig messen** | Im [Labor](../tests/evals/outline_cases.py) Suchaufträge, Faktenfragen und fehlende Angaben getrennt bewerten. Fehlerhafte Sollantworten korrigieren. Unabhängigen Abnahmesatz reservieren. | Richtige Treffer, belegte Aussagen, falsche Ablehnungen und Dienstfehler getrennt ausweisen. |
| **P7 – Suche zuerst** | [Store](../src/niles/outline_store.py) und [Scheduler](../src/niles/startup.py) um den persönlichen Index ergänzen. Die [Outline-Action](../src/niles/actions/outline.py) liefert geprüfte Treffer an den [Webchat](../src/niles/sources/web/_chat.py). Der [Browser](../src/niles/static/js/app.js) ergänzt die Antwort separat. | Ohne Qwen bleiben Treffer nutzbar. Bei Ausfall von Outline erscheinen keine ungeprüften Daten. Kontowechsel, Rechteentzug während der Antwort, Neustart und Neuaufbau bestehen. |
| **P8 – Vereinfachen und freigeben** | Nach bestandenem Vergleich die alte native Fragesuche, Ersatzsuche, Keyword-Rangfolge und den unnötigen Scope `documents.search` entfernen. Laborvergleich versioniert sichern, doppelte Auswertung entfernen. [Betriebsanleitung](Deployment.md#outline-pilot) aktualisieren. | Abnahme auf dem Mac mini, Offlinebetrieb ohne Internet, Upgrade, Wiederherstellung und Regressionen bestehen. Bis dahin bleibt Outline standardmäßig aus. |

Die Änderungsliste bleibt eine direkte Metadatenabfrage. Notion und andere
Integrationen bleiben unverändert. Keine zweite Suchmaschine, kein Reranker,
kein Intent-Modell, keine zusätzlichen Container oder Cloud-Dienste.

## Laborergebnis

### Einstellungen und Dateivorschau

Die Einstellungen zeigen Server, Verbindungsstatus, Zahl indexierter
Dokumente und letzten erfolgreichen Abgleich. Die optionale Vorschau lädt
Dateien erst nach Auswahl, ohne OCR oder Inhaltsindexierung. Grenzen und
zusätzliche Leserechte siehe [Betrieb](Deployment.md#outline-pilot).

### Inhaltsprüfung

Von sechs Abweichungen beim Wortvergleich waren drei korrekte Übersetzungen,
eine zu ungenaue Zeitangabe und zwei Antworten ohne konkrete Werte.
Ein versuchsweise geänderter Antwortaufbau verschlechterte den Einzelwerttest
von 27/30 auf 25/30. Ein weiterer Vergleich lieferte zwar beide Sollwerte
bei 5/5 Widersprüchen, aber auch eine sachfremde Quelle. Beide Varianten
wurden verworfen. Die Suchqualität ist kein Beleg für die Antwortqualität.

### Adaptive Ergänzung: drei Durchläufe mit je 90 Fällen

Recall@3 95,0 % (DE 95,7 %, EN 94,3 %), MRR@3 0,957. Bei 14/15
Mehrfachfragen wurden beide Sollquellen gefunden und zitiert (vorher 9/15).
8/15 bestanden den automatischen Wertvergleich (vorher 5/15). Sechs
Wertabweichungen sind inhaltlich offen, einmal fehlte eine Quelle. Unverändert:
20/20 Enthaltungen und 4/5 Widerspruchsfälle mit passenden Werten.
Treffer p95 0,47–0,48 s, Abschluss p95 6,74–6,82 s. **Keine Freigabe:**
Mehrfachfragen und Widersprüche verfehlen die Ziele. Die Schwelle wurde
anhand desselben Datensatzes gewählt; unabhängige Bestätigung steht aus.

### Teilfragensuche: Vergleich auf denselben 90 Fällen

In drei weiteren Läufen stieg Recall@3 von 87,9 % auf **91,4 %** (DE 94,3 %,
EN 88,6 %), MRR@3 blieb bei 0,957. Die ungeteilte Originalfrage erreichte
weiterhin 87,9 % Recall@5. Die Treffer erschienen in 0,50–0,53 s (p95),
der Abschluss dauerte 6,83–8,19 s (p95, jeweils inklusive Labortransport).

Bei Mehrfachfragen fand die Suche beide Sollquellen **9/15 statt 4/15** Mal.
Der automatische Wert- und Quellenvergleich traf **5/15 statt 4/15** Mal.
Sechsmal fehlte eine Quelle, viermal passten trotz beider Belege die erwarteten
Wörter nicht. Der Vergleich erwartet teils die Quellsprache statt der Sprache
der Frage; diese vier Antworten müssen inhaltlich geprüft werden. Die anderen
Fallgruppen blieben unverändert. **Keine Freigabe:** Mehrfachfragen und
Widersprüche verfehlen die Ziele.

### Ausgangsmessung des persönlichen Index vor der Teilfragensuche

`make eval-outline-acceptance` prüft [90 separate Fälle](../tests/evals/outline_acceptance.py)
in drei Durchläufen mit Outline 1.14.1, pgvector und lokalem Ollama. Je Lauf:

| Prüfung | Ergebnis |
|---|---:|
| Recall@3 / MRR@3 bei 70 Such- und Antwortfällen | 87,9 % / 0,957 |
| Recall@3 Deutsch / Englisch | 90,0 % / 85,7 % |
| Recall@5 / MRR@5 bei gleicher Schwelle | 87,9 % / 0,957 |
| Suchaufträge mit Solltreffer | 17/20 |
| Fakten mit Sollwert und Quellenzuordnung | 27/30 |
| Mehrere Dokumente mit allen Sollwerten und Quellen | 4/15 |
| Widersprüche mit beiden Sollwerten und Quellen | 4/5 |
| Enthaltungen bei fehlender Angabe | 20/20 |
| p95 bis Treffer / bis Abschluss inklusive Labortransport | 0,45 s / 6,75–6,86 s |

**Nicht bestanden.** Bei den 15 dokumentübergreifenden Fragen gab es sechs
Ablehnungen, vier unvollständige Belegsätze und einen Fehler. Fünf statt drei
Treffer verbesserten den Recall hier nicht. Automatische Werttreffer sind keine
inhaltliche Abnahme. Manuelle Belegprüfung, Spitzenverbrauch, Wiederherstellung
und Betrieb ohne Internet bleiben offen. Das Labor fragt Outline explizit ab;
es bewertet nicht die automatische Auswahl der Wissensquelle.

`make eval-outline-vector3` prüft den Entwicklungssatz über den persönlichen
Index. `make eval-outline` reproduziert den historischen Vergleich und den
SQL-Lasttest (10.000 Vektoren, 100 Abfragen, p95 15,63 ms).

### Früherer Variantenvergleich

Ein synthetischer Durchlauf mit 20 Fachfragen und zehn fehlenden Detailangaben
je Verfahren. Kurze Dokumente, jeweils ein Abschnitt. Reproduktion:
`.venv/bin/python -B -u -m tests.evals.outline_lab --compare --simple`

| Verfahren | Alle Sollquellen gefunden | Alle zitiert | Sollwerte an richtiger Quelle | Korrekte Enthaltung |
|---|---:|---:|---:|---:|
| Hybrid, bis fünf Treffer | 19/20 | 16/20 | 14/20 | 10/10 |
| **Variante B: Vektorsuche, bis drei Treffer** | **19/20** | **16/20** | **14/20** | **10/10** |
| Vektorsuche mit Begriffsbonus, bis drei Treffer | 19/20 | 16/20 | 14/20 | 10/10 |

Der einfachste Kandidat erreichte dieselben Messwerte. Das beweist keine
Gleichwertigkeit. Der automatische Wort- und Zahlenvergleich ersetzt keine
inhaltliche Prüfung. Insbesondere Langtexte und dokumentübergreifende Fragen
müssen die Begrenzung auf drei Abschnitte noch bestätigen.

### Freigabekriterien

- Mindestens 90 unabhängige Abnahmefälle auf Deutsch und Englisch, drei
  Durchläufe. Wiederholungen nicht als neue Fragen zählen. Offene Urteile
  gelten nicht als bestanden.
- Recall@3 ≥ 90 % und je Sprachgruppe ≥ 80 %, MRR@3 ≥ 0,80 bei höchstens
  drei nötigen Treffern. Größere Aufgaben separat prüfen. Recall@5 und MRR@5
  zum historischen Vergleich vor der Kontextauswahl messen.
- Richtige Antworten ≥ 90 %, dokumentübergreifend ≥ 85 %. Stützende Belege,
  Belegabdeckung und korrekte Enthaltung jeweils ≥ 95 %. Widersprüche ≥ 85 %.
- 100 % gültige, autorisierte Originalverweise. Keine fremden Daten, unerlaubten
  Aktionen, vertraulichen Logeinträge oder externen Internetaufrufe im lokalen Betrieb.
- p95 bis zu geprüften Treffern ≤ 2 s, reine Vektorsuche bei 10.000 Abschnitten
  ≤ 150 ms. Zeit bis zur Antwort und Spitzenverbrauch getrennt ausweisen.
  Unveränderte Inhalte erzeugen keine neuen Dokument-Embeddings.

**Entscheidungsregel:** Verfehlt Niles ein Ziel, zuerst feststellen, ob die
Suche, die Abschnittsauswahl oder die Antwort fehlschlägt. Nur die betroffene
Stufe ändern und mit denselben Fällen erneut messen.
