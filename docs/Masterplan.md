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
4. **Lesen.** Platz für alle geprüften Treffer reservieren. Je nach Budget
   die ganze Seite, die Treffer mit je einem Nachbarabschnitt oder nur die
   Treffer in Dokumentreihenfolge verwenden. Die Suche bleibt unverändert.
5. **Optional antworten.** Bei einer Frage höchstens ein Aufruf von `qwen3:8b`.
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

### P4: Optionaler Freitextmodus (implementiert, keine Freigabe)

`OUTLINE_FREE_TEXT_ANSWERS` bleibt standardmäßig aus. Der Kandidat ordnet
bereits geprüfte Dokumente nach Titel- und Kennungstreffern, behält alle
Quellen und nutzt Profil B mit getrennten Metadaten. Die strukturelle
Prüfung ersetzt hier den wörtlichen Zitatabgleich, nicht die Rechteprüfung.
Beim ersten Wiki-Smoke-Test enthielt die Wintergarten-Antwort auch Bergwerk.
Mit Titelwortgewichtung lieferte ein erneuter Lauf nur die passenden 41 und
50 Minuten. Seewind: 46 Minuten, keine Angabe zur Miete, kein privater
Orion-Treffer. Das sind Entwicklungsfälle, keine unabhängige Validierung.
P5 bleibt offen, insbesondere für Fehlzuordnungen, zeitliche Gültigkeit,
echte und vermeintliche Widersprüche sowie unbeantwortbare Fragen.

### P3.2b/c: Modellparameter und Kontextmenge (Labor, keine Freigabe)

`.venv/bin/python -m tests.evals.outline_formats --parameters`: 434 Auswertungen in 3.683 s. Oracle wie
P3.2a. A (Temperatur 0, ohne Thinking) einmal 48/50. B (0,7, top_p 0,8,
ohne Thinking) und C (0,6, top_p 0,95, mit Thinking) mit top_k 20,
min_p 0 und Seeds 42–44. B erreichte 146/150 formale Treffer, C 133/150.
In allen drei Läufen bestanden 48 bzw. 39 der 50 Fragen. C hatte drei
Abbrüche unter demselben 768-Token-Limit. B verwechselte bei Quellstein
dreimal die reguläre Bereitschaft mit der Vertretung, trotz formalem Erfolg.

`.venv/bin/python -m tests.evals.outline_formats --context B`: 930 Auswertungen in 3.710 s.
Top-k kürzt nur die bereits zusammengestellte Belegliste, ohne Neusuche
oder Umverteilung des Tokenbudgets. Ohne PROFILE läuft A einmal je Variante.
Pro Seed acht Fragen mit mehreren Referenzen. „Stabil“ zählt Fragen, die
bei allen drei Seeds den formalen Wert-/Quellentest bestanden.

| Kontext | Sollwerte im Kontext /150 | Formal /150 | Stabil /50 | Mehrere Quellen /24 | Kontrollen /36 |
|---|---:|---:|---:|---:|---:|
| Bisher | 138 | 112 | 35 | 12 | 30 |
| Top 1 | 117 | 116 | 38 | 0 | 23 |
| Top 2 | 129 | 111 | 33 | 9 | 30 |
| Top 3 | 138 | 105 | 31 | 12 | 30 |
| Oracle | 150 | 146 | 48 | 21 | 30 |

Top 1 gewann bei technischen Stichworten (42 statt 28 von 42), verlor
aber alle Mehrquellenfälle. Keine pauschale Kürzung. Vier Abbrüche:
Quellstein-Übersicht zweimal, LAB1 zweimal. Beide Experimente verfehlten
die Negativkontrollen. Die Testfälle wiederholen sich, die Oracle-Referenzen
sind teils unvollständig (siehe P3.2a); keine unabhängige Validitätsmessung.

### P3.2a: Vorgegebene Referenzdokumente (Oracle, keine Freigabe)

`.venv/bin/python -m tests.evals.outline_formats --oracle`: 62 Fälle in 220 s, 1.424 Ausgabetokens.
P3.1-Prompt, Modelloptionen und Parser unverändert. Ausschließlich die
hinterlegten Referenzseiten statt der normalen Auswahl für positive Fragen.

| Gruppe | Wert + Quelle P3.1 → Oracle |
|---|---:|
| Wiki | 4 → 7 von 9 |
| Technische Stichworte | 10 → 14 von 14 |
| Ausformulierte Technikfragen | 14 → 14 von 14 |
| Sonstige historische Fragen | 10 → 13 von 13 |
| Gesamt | 38 → 48 von 50 |

Alle Sollwerte waren im Kontext (P3.1: 46/50). Wintergarten jetzt korrekt
50 statt 77 Minuten im Entwurf, 41 im Beschluss. Die Quellstein-Übersicht
nennt 76 Minuten. Bei der Vertretung nennt das Modell aber fälschlich auch
das reguläre Team, trotz formalen Erfolgs. Lindenhof: 82 Minuten in der
Tabelle weiter übersehen. Eine weitere Antwort nennt beide Wintergarten-
Werte, trennt alten und neuen Stand aber nicht sauber und scheitert am Parser.

Bei der Sichtung waren 6/9 Wiki-Antworten und 28/28 technische Antworten
inhaltlich brauchbar, unabhängig von Sprachwechseln. Historische Fragen
separat bewerten: bei elf fehlen Nachträge zu den Basisseiten in der
Referenzauswahl, bei zwei bleibt der alte Stand trotz Nachtrag unklar,
„working hours“ ist zusätzlich mehrdeutig. Die 48 formalen Treffer sind daher keine
96 % fachliche Korrektheit. Die Auswahl ergänzt fehlende Quellen und
entfernt andere zugleich; sie isoliert nicht den Effekt der Kontextlänge.
Negativkontrollen unverändert 10/12 (Raum, IP), Abbruch nach Auswertung.

### P3.1: Seitenbezug und Quellenprüfung (Labor, keine Freigabe)

`.venv/bin/python -m tests.evals.outline_formats --scoped` verwendete dieselben 62 Entwicklungsfälle. Der
neue Modelllauf erzielte mit altem Parser 24/50 formale Treffer. Mit
Titelregel waren es zunächst 39; die nachträgliche Kennungsprüfung verwarf
beim erneuten Prüfen derselben Rohantworten einen falschen Zusammenhang
zwischen Gateway4 und Projekt 4. Endstand: **38/50**, davon 28 bei der
Einzelsichtung brauchbar. Von 14 zusätzlich akzeptierten Antworten waren
zwölf brauchbar. Alle 14 Änderungen betrafen Titelzahlen, keine die
Überschriften. Die Auswertung ist keine unabhängige Abnahme.

| Gruppe | Formal P3.1 | Inhaltlich brauchbar P3 → P3.1 |
|---|---:|---:|
| Wiki | 4/9 | 6 → 4 |
| Technische Stichworte | 10/14 | 11 → 9 |
| Ausformulierte Technikfragen | 14/14 | 10 → 14 |
| Sonstige historische Fragen | 10/13 | 1 → 1 |

Die 28 brauchbaren Antworten erreichten jetzt alle die formale Hürde
(P3: 17 von 28). Die Rohqualität stieg insgesamt nicht. Die Wiki-Übersicht
ließ die Wartezeit aus, eine Tabellenangabe wurde übersehen, ein Entwurf
erneut dem falschen Projekt zugeordnet. Bei historischen Nachträgen blieb
die Gültigkeit häufig offen. Von zwölf Kontrollen bestanden zehn: Der
Besprechungsraum wurde durch einen Wochentag ersetzt, bei der IP-Adresse
war `NICHT_BELEGT [1]` eine inhaltliche Enthaltung mit ungültigem Format.
Negativkriterium verfehlt. P4 bleibt gesperrt.

### Inhaltliche Sichtung von Variante D (P3, keine Freigabe)

`.venv/bin/python -m tests.evals.outline_formats --quality`: 62 synthetische Entwicklungsfälle, ein Lauf.
Die 42 bisherigen Fälle plus sechs neue Wiki-Fragen und 14 ausformulierte
Technikfragen mit unveränderter Trefferliste sind **keine** unabhängige
Abnahme. KI-gestützte Einzelprüfung, kein menschliches Freigabeurteil.

| Gruppe | Sollwerte im Kontext | Formal Wert+Quelle | Inhaltlich brauchbar |
|---|---:|---:|---:|
| Wiki | 8/9 | 4/9 | 6/9 |
| Technische Stichworte | 14/14 | 8/14 | 11/14 |
| Dieselben Themen als Frage | 14/14 | 4/14 | 10/14 |
| Sonstige historische Fragen | 10/13 | 7/13 | 1/13 |

Von 50 Sollfragen erhielten 48 Freitext, davon eine inhaltliche Enthaltung.
28 Antworten erfüllten die Kernfrage ohne wesentliche Falschaussage, neun
blieben wegen Gültigkeit, Zusatzangaben oder unklarer Zuordnung offen,
zehn waren falsch oder irreführend; dreimal fehlte das gesuchte Dokument.
Sprachwechsel allein zählte nicht als Sachfehler. Bei den zwölf Kontrollen
gab es neun ausdrückliche Enthaltungen und zwei leere Trefferlisten.
Beim Besprechungsraum kam wieder der Wochentag statt einer Enthaltung.

Alle 113 erkannten Verweise existierten. Bei der Einzelprüfung stützten
94 die zugeordnete Aussage. Von 47 Sachantworten auf Sollfragen waren 33
durchgehend belegt; bei neun fand ich mindestens eine nicht aus dem Kontext
ableitbare Behauptung. Diese Urteile sind laufbezogen, keine automatischen
Metriken. Als Beleglücke zählt auch ein nicht referenzierter Zusatz.
Kritisch: Der Seitenpfad wurde als gemeinsame
Zugangsregel interpretiert, die Rufbereitschaft als Vertretung und der
Entwurf eines anderen Projekts als Vergleichswert. Eine passende Fundstelle
ist kein Beweis für die Relevanz oder aktuelle Gültigkeit einer Angabe.

Nur 17 der 23 formal positiven Fälle waren inhaltlich brauchbar; fünf
blieben offen, einer stellte die Erstattungsfrist trotz Nachtrag als gültig dar. Umgekehrt verwarf
der Parser elf brauchbare Antworten: acht wegen Zahlen im Seitentitel
statt im Text, drei wegen Einleitungen ohne eigene Referenz. Von den zwölf
Zahlenablehnungen waren vier tatsächlich problematisch. Titelzahlen deshalb
nicht pauschal zulassen. Keine Produktintegration auf Basis dieses Laufs.

### Quellenmarkierungen im Freitext (P2, nur Labor)

`.venv/bin/python -m tests.evals.outline_formats --citations` prüfte Variante D bei 30 ausgewählten früheren
Fehlern und zwölf Negativkontrollen. Von 25 Antworten mit Wertsignal bestanden
16 die formale Wert- und Quellenprüfung. Fünf hatten fehlende oder ungültige
Verweise, drei nicht im referenzierten Text gefundene Zahlen und eine keine
eindeutige Zuordnung. Zwei weitere Fälle hatten keine Treffer, drei blieben
ohne Wertsignal. Bei 11/12 Negativkontrollen erfolgte keine Antwort. Im
Nachtest zur Frage nach dem Besprechungsraum nannte das Modell den Montag
statt des Ortes. Ein gültiger Verweis garantiert keine passende Antwort.
Keine Freigabe; die nach Fehlern ausgewählte Stichprobe misst keine allgemeine
Antwortgenauigkeit.

### Promptvergleich auf ausgewählten Fehlern

`.venv/bin/python -m tests.evals.outline_wiki --prompts && .venv/bin/python -m tests.evals.outline_lab --compare --prompts` verglich bei gleichem Kontext 30 frühere Fehler
und zwölf Negativkontrollen. Beim bisherigen Prompt fehlte dreimal der
Sollwert im Kontext. In 23 Fällen lieferte Qwen keine Aussagen trotz
vorhandenem Sollwert. Zweimal fehlten Quellen, einmal war das Zitat ungültig
und bei einer Übersicht blieb die Wertprüfung offen. Ein vorhandener Wert
allein garantiert keine beantwortbare Frage.

Die kürzere Anweisung verbesserte einen historischen Wert-/Quellenfall,
aber keinen der drei Wiki-Fälle. Sie bestand nur 11/12 Negativkontrollen
statt 12/12: Auf die Frage nach dem nicht dokumentierten Besprechungsraum
kam eine Antwort statt einer Enthaltung. Daher keine Übernahme und keine
Abnahme dieser Variante. Die Belegprüfung bleibt unverändert.

### Dokumentkontext: Entwicklungstest, keine Freigabe

`.venv/bin/python -m tests.evals.outline_wiki` vergleicht am selben persönlichen Index die alte
Trefferreihenfolge (A) mit dem Lesekontext (B). Bei 53 synthetischen Seiten,
15 Fragen und 8.192 Tokens bestanden 10/15 (A) bzw. 12/15 (B) die automatischen
Wert-/Quellen-, Navigations- und Enthaltungsprüfungen. Die gesuchten Werte
standen bei 9/11 bzw. 11/11 Inhaltsfragen im Prompt. Recall@3 jeweils 1,0,
jeweils zwölf Modellaufrufe. Offen blieben ein Widerspruch, eine Übersicht
und eine Durchwahl. Ein Wert im Kontext belegt weder Vollständigkeit noch
inhaltliche Korrektheit. Der kleine Entwicklungssatz ersetzt keine Abnahme.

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

Heute prüft `make eval FIELD=outline` [P5](../evaluation/README.md#outline-p5).
Die historische Messung (`.venv/bin/python -m tests.evals.outline_lab --acceptance`) prüft [90 separate Fälle](../tests/evals/outline_acceptance.py)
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

`.venv/bin/python -m tests.evals.outline_lab --vector3` prüft den Entwicklungssatz über den persönlichen
Index. `.venv/bin/python -m tests.evals.outline_lab --compare` reproduziert den historischen Vergleich und den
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
