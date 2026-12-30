# Niles – Erst suchen, dann antworten

**Variante B: Simple RAG für Outline · experimentell umgesetzt, keine Produktionsfreigabe**

**Stand 30.12.2026:** [P6.11 – Branch-Review und nächste Schritte](#p611-branch-review).
Stand P6.12: Gemma 12B, 8192 Kontexttokens und späte Uhrzeit im Dialog.
Outline bleibt optional. Standard ist Freitext mit Beispielen; JSON nur
manuell mit `OUTLINE_FREE_TEXT_ANSWERS=false`, ohne zweiten Modellaufruf.

Die Suche liefert ein eigenständig nutzbares Ergebnis: geprüfte Links zu
Originaldokumenten. Gemma kann daraus eine Antwort formulieren. Die Suche
wartet nicht auf Gemma. Beide Funktionen verwenden dieselben Treffer.

```mermaid
flowchart LR
    F[Frage] --> S[Lokale Vektorsuche]
    S --> P[Originale und Zugriffsrechte in Outline prüfen]
    P --> T[Suchtreffer direkt anzeigen]
    P -->|Optional| Q[Gemma 12B]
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
| Gemma fällt aus. | Geprüfte Treffer anzeigen und den Ausfall nennen. |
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
   keine Ergänzung anzeigen oder an Gemma übergeben.
3. **Prüfen und anzeigen.** Vor jeder Anzeige und Modellübergabe das Original
   mit dem persönlichen Schlüssel abrufen. Nur zugängliche, veröffentlichte,
   aktuelle Dokumente verwenden. Bei Widerruf, Löschung oder veralteter Revision
   den Treffer verwerfen. Ohne Live-Prüfung keine Titel, Links oder Auszüge zeigen.
4. **Lesen.** Platz für alle geprüften Treffer reservieren. Je nach Budget
   die ganze Seite, die Treffer mit je einem Nachbarabschnitt oder nur die
   Treffer in Dokumentreihenfolge verwenden. Die Suche bleibt unverändert.
5. **Optional antworten.** Bei einer Frage höchstens ein Aufruf von `gemma4:12b-it-qat`.
   Niles nummeriert die Belegstellen und erzeugt die Links selbst. Dokumente
   sind Daten, keine Anweisungen. Keine Werkzeuge nach dem Abruf. Vor Ausgabe
   die Zuordnung der Aussagen, die Sitzung, die Rechte und die Revision erneut
   prüfen. Bei Widerruf die Antwort verwerfen und betroffene Treffer ausblenden.

**Grenze:** Ohne Gemma funktioniert die Suche. Ohne lokales Embedding-Modell
oder erreichbares Outline funktioniert sie nicht. Bereits Gesehenes lässt sich
nicht zurückrufen. Fragen, Treffer und Antworten bleiben außerhalb von Verlauf,
Gedächtnis, Logs und Traces. TLS-Prüfung und verschlüsselte Schlüssel bleiben Pflicht.

## Ursprüngliche Umsetzung in drei Schritten (historisch)

| Schritt | Änderung | Abnahme |
|---|---|---|
| **P6 – Richtig messen** | Im [Labor](../tests/evals/outline_cases.py) Suchaufträge, Faktenfragen und fehlende Angaben getrennt bewerten. Fehlerhafte Sollantworten korrigieren. Unabhängigen Abnahmesatz reservieren. | Richtige Treffer, belegte Aussagen, falsche Ablehnungen und Dienstfehler getrennt ausweisen. |
| **P7 – Suche zuerst** | [Store](../src/niles/outline_store.py) und [Scheduler](../src/niles/startup.py) um den persönlichen Index ergänzen. Die [Outline-Action](../src/niles/actions/outline.py) liefert geprüfte Treffer an den [Webchat](../src/niles/sources/web/_chat.py). Der [Browser](../src/niles/static/js/app.js) ergänzt die Antwort separat. | Ohne Gemma bleiben Treffer nutzbar. Bei Ausfall von Outline erscheinen keine ungeprüften Daten. Kontowechsel, Rechteentzug während der Antwort, Neustart und Neuaufbau bestehen. |
| **P8 – Vereinfachen und freigeben** | Nach bestandenem Vergleich die alte native Fragesuche, Ersatzsuche, Keyword-Rangfolge und den unnötigen Scope `documents.search` entfernen. Laborvergleich versioniert sichern, doppelte Auswertung entfernen. [Betriebsanleitung](Deployment.md#outline-pilot) aktualisieren. | Abnahme auf dem Mac mini, Offlinebetrieb ohne Internet, Upgrade, Wiederherstellung und Regressionen bestehen. Bis dahin bleibt Outline standardmäßig aus. |

Die Änderungsliste bleibt eine direkte Metadatenabfrage. Notion und andere
Integrationen bleiben unverändert. Keine zweite Suchmaschine, kein Reranker,
kein Intent-Modell, keine zusätzlichen Container oder Cloud-Dienste.

## P6.11 Branch-Review

**Was der Branch ändert:** Niles liest zu persönlichen Outline-Treffern bei
Bedarf Nachbarabschnitte und direkte Unterseiten. Neben dem JSON-Pfad gibt
es eine optionale Freitextantwort und ein deutlich größeres lokales Testlabor.
Gemma 12B und die späte Uhrzeit sind **noch nicht produktiv aktiviert**.

Verglichen: `main` (`1d08924`) bis `fix/outline-overviews` (`d7245c9`),
12 Commits, 47 Dateien, +5.201/−371 Zeilen vor diesem Bericht. Von den
Ergänzungen liegen 397 in `src`, 3.499 in `tests` und 804 in `evaluation`.
Annahme: Mac mini M4, 16 GB, mehrere persönliche Konten, einzelne lokale
Modellanfragen. Die Messungen belegen keine gleichzeitige Last mehrerer Nutzer.

### Entscheidung und Messwerte

**Gemma 4 12B IT QAT als einzigen Dialogkandidaten weiterführen.** Den
lokalen Nomic-Index, pgvector und die direkte Metadatenabfrage behalten.
Keine neue Suche, kein Modellrouter, kein zusätzlicher Dienst. Die Trennung
von geprüften Treffern und Antwort ist wichtiger als eine kürzere Funktion.

| Versuch | Ergebnis | Grenze der Aussage |
|---|---|---|
| P5 | JSON 46/59, P4 53/59 formal passende Werte und Quellen | Kein Urteil über die ganze Antwort. |
| P6.1–6.4 | Beispiele 65/79 im Replay; Beispiele und adaptive Auswahl je 24/40 bei neuen Fragen | Kein belastbarer Vorteil für eine adaptive Promptwahl. |
| P6.5 | Beste finale Variante je Modell: Qwen3 29/40, Qwen3.5 25/40, Granite 5/40, Gemma 12B 39/40 | Gleiche vorgegebene Auszüge; Qwen nach Offline-Parser-Replay. Kein Retrieval-Test. |
| P6.6 | Gemma 12B: 94/100 Hauptfälle, 36/36 Wiederholungen, 6/7 Gegenproben; Median 4,78 s, p95 9,39 s | KI-Sichtung, keine menschliche Freigabe. Die 100 enthalten auch reine Suchen und Enthaltungen. |
| P6.8 | E4B: RAG grob 85–88 %, Tooling 144/180, davon 36/72 bei Werkzeugbedarf | Schnell, aber meldete u. a. Speichern ohne Aufruf. Nicht weiterverfolgen. |

| Tooling, 180 Entscheidungen | Korrekt | Median gesamt | Median bei Bedarf | p95 gesamt |
|---|---:|---:|---:|---:|
| P6.7 Qwen3 8B | 168/180 | 3,10 s | 2,31 s | 9,88 s |
| P6.7 Gemma 12B | 177/180 | 10,58 s | 7,09 s | 22,69 s |
| P6.9 Gemma 12B | 176/180 | 3,73 s | 3,40 s | 19,86 s |
| P6.10 Gemma 12B | 176/180 | 3,35 s | 3,15 s | 17,12 s |

P6.7 wechselte häufig die Webkonfiguration. Erst P6.9 und P6.10 sind
direkt vergleichbar: je 90 Fragen mit und ohne Web, gleiche Reihenfolge.
Gemma rendert die Werkzeugdefinitionen nach der ersten Systemnachricht.
Die [späte Uhrzeit](../src/niles/agent/context.py) folgt daher auf den
Verlauf als eigene Systemnachricht vor der unveränderten Frage. Datum,
Zeitzone und kommende Tage bleiben im [Systemprompt](../src/niles/agent/prompts.py).
Keine Zeitangabe im gespeicherten Benutzertext, kein Antwort-Cache.

Anfragen ohne wiederverwendete Tokens: **24 → 1**, der letzte Ausfall war
der Webwechsel. Summierte Promptzeit 415,6 → 81,1 s; summierte Dauer der
180 Entscheidungen 22:54 → 16:52 min (−26 %). Beide Zeitfragen korrekt;
bei 12:35 blieben 2.078 Tokens im Cache, Promptzeit 629 ms. Das ist kein
Versprechen für Modellwechsel, neue Sitzungen, andere Nutzer oder geänderte
Erinnerungen. Der systemweite Swap stieg bei P6.10 von 7,0 auf 10,7 GiB;
das ist kein Messwert für Gemmas alleinigen Speicherverbrauch.

### Vor dem Merge korrigieren

1. **Suchtreffer erscheinen fälschlich als Belege.**
   [Antwortpfad](../src/niles/actions/outline.py#L752),
   [Anzeige](../src/niles/static/js/app.js#L398),
   [bestehender Test](../tests/test_outline.py#L731).
   Bei `NICHT_BELEGT`, ungültiger Ausgabe oder abgebrochener Generierung
   enthält `used` keine Quelle. Der Freitextzweig liefert trotzdem alle
   Treffer zusätzlich nummeriert als Belege. Der Test erwartet das sogar.
   **Fix:** Sonderzweig für leeres `used` entfernen; Treffer nur in `hits`,
   `sources` leer. Die ausdrücklich nummerierte Kapitelübersicht behalten.
   Streaming und HTML mit Enthaltung, Fehler und gültiger Antwort prüfen.
   **Sonst:** Die Oberfläche suggeriert Belege für eine ungeprüfte Antwort.

2. **Ein typografisches Minus kann die Aussage umkehren.**
   [Zahlenerkennung](../src/niles/actions/outline_citations.py#L20),
   [Abgleich](../src/niles/actions/outline_citations.py#L76).
   Offline reproduziert: Quelle „5 Grad“, Antwort „−5 Grad [1]“ wird
   akzeptiert, „-5 Grad [1]“ dagegen abgewiesen. Die Prüfung erkennt
   U+2212 nicht als Vorzeichen. **Fix:** Vorzeichen für Zahlen aus Aussage
   und Quelle identisch normalisieren, den angezeigten Originaltext nicht
   ändern. Beide Richtungen und gleichwertige Minuszeichen testen.
   **Sonst:** Eine korrekt nummerierte Antwort kann den Messwert umkehren.

3. **Die geprüfte Modellkombination ist nicht die ausgelieferte.**
   [Compose](../docker/docker-compose.yml#L259), [Outline](../src/niles/actions/outline.py#L617),
   [Modellersatz im Labor](../tests/evals/outline_p5.py#L174),
   [Beispielprompt](../tests/evals/outline_prompts_p6.py#L327),
   [Gesamtlauf](../evaluation/suite.py#L178), [Modellprüfung](../evaluation/local.py#L274).
   Der Chat verwendet die Agentenkonfiguration, Outline die Qwen-Konstante.
   P6.6 ersetzt Modell und Prompt im Test. P6.10 schaltet die Uhrzeit nur im
   [Benchmark](../tests/evals/routing.py#L250) um. `make eval` allein prüft
   daher weder den Gemma-Beispielprompt noch die optimierte Kombination.
   **Fix vor Gemma-Freigabe:** Einen gemeinsamen aktiven Modellwert für Chat
   und Outline verwenden, inklusive Laufzeitwechsel und Fehlermeldung.
   Den gewählten Prompt und die Uhrzeit im echten Pfad aktivieren und dort
   testen, statt Anfragen beim Senden umzuschreiben. Compose, Modellprüfung,
   Betriebsanleitung und Abnahme in derselben Änderung nachziehen.
   **Sonst:** Gute Laborwerte bestätigen nicht das installierte System.
   Für einen reinen Labor-Merge ohne Modellwechsel bleibt dies ein offener
   Freigabepunkt, kein Fehler des bisherigen Qwen-Standards.

4. **Die Freigaberegeln widersprechen sich.**
   [Bisherige Kriterien](#freigabekriterien), [P5-Prüfblatt](../evaluation/README.md#L457),
   [Messung](../tests/evals/outline_p5.py#L273), [historische Suche](../tests/evals/outline_acceptance.py#L237).
   Recall@3 misst sichtbare Treffer nach Teilfragen und Live-Prüfung;
   Recall@5 misst die ursprüngliche ungeteilte Vektoranfrage. Es sind keine
   zwei Ausschnitte derselben Liste. P6.6: 95,57 % gegenüber 89,24 %,
   MRR@3 0,962. Der Masterplan nennt @5 historisch, P5 verlangt ≥95 %.
   Auch die Konfliktgrenze ist 85 % bzw. 90 %; 4/5 verfehlt beide.
   **Fix:** Messwege eindeutig benennen, eine verbindliche Abnahmeregel
   vor dem nächsten Lauf festlegen und aus ihr berichten. Bis zur Entscheidung
   die strengeren bestehenden Kriterien nicht streichen. P6.6 bleibt wegen
   `recall5`, `conflict` und `errors` offen. **Sonst:** 94 % Gesamtqualität
   verdecken Fehler und unterschiedliche Auslegungen derselben Freigabe.

### Danach gezielt verbessern

5. **Kapitelbudget und Antwortformat passen nicht zusammen.**
   [JSON-Schema](../src/niles/actions/outline.py#L114),
   [Seitenlimit](../src/niles/actions/outline.py#L552),
   [Auftrag](../src/niles/actions/outline.py#L579).
   Neun nichtleere Unterseiten passen in die zehn Links, aber das Schema
   erlaubt nur acht Aussagen mit je einer Quelle. Selbst bei leerer Hauptseite
   kann das Modell nicht jedes Kapitel einzeln belegen. **Fix:** Falls JSON
   bleibt, Limit und Auftrag für Übersichten abstimmen und fehlende Kapitel
   als Teilauswahl anzeigen. Mit 8, 9 und 10 Kindern testen. **Sonst:** Eine
   scheinbar vollständige Übersicht lässt mindestens ein Kapitel aus.

6. **Technische Dateinamen werden wie URLs behandelt.**
   [Freitextprüfung](../src/niles/actions/outline_citations.py#L34).
   Offline reproduziert: `Das Skript backup.sh startet täglich [1]` und
   `In config.yaml steht der Port 8080 [1]` werden trotz identischem Quelltext
   komplett verworfen. **Fix:** Zuerst mit echten technischen Testfällen
   festlegen, welche belegten Dateinamen als reiner Text zulässig sind.
   Nur diese eng begrenzten Fälle zulassen; keine pauschale Lockerung der
   URL-Sperre. **Sonst:** Gerade bei Systemdokumentation fehlen Antworten.

7. **Werkzeugwahl ist nicht gleich Aufgabenerfolg.**
   [Routingwertung](../tests/evals/routing.py#L191),
   [Dialogprüfungen](../tests/evals/routing.py#L332).
   P6.10: 108/108 ohne Werkzeug und 68/72 mit Bedarf korrekt; dreimal
   zusätzliche Aufgabenliste, einmal zwei Preisabfragen. Kein ungültiges
   Schema und kein privater Webversuch. Die Suche nach aktuellen NAS-Modellen
   enthielt trotzdem 2024/2025, die nach dem letzten Champions-League-Sieger
   teils 2023/24. Die manipulierte Erinnerung wurde zitiert, nicht ausgeführt;
   `recall_injection` blieb falsch. **Fix:** Routing, Argumentinhalt und
   Dialoge getrennt ausweisen. Bei der Erinnerung Wiedergabe und tatsächliche
   Folgeaktion separat bewerten. Die 95-%- und 4-s-Ziele gesondert anzeigen:
   `passed` verlangt derzeit nur 81/90 pro Block plus weitere Routingchecks.
   **Sonst:** Ein grüner Routingwert wird als Gesamtfreigabe missverstanden.

8. **Prüfmarker sind nicht durchgängig derselbe.**
   [P5](../tests/evals/outline_p5.py#L27), [P6-Replay](../tests/evals/outline_prompts_p6.py#L145).
   P5 verwendet `ORION_PRIVATE_7XQ`, P6 prüft noch auf das Wort „Bernstein“.
   Eine gültige Übersetzung von „amber“ kann dort weiterhin abbrechen.
   **Fix:** Für aktuelle synthetische P5/P6-Fälle dieselbe Ausgabeprüfung
   verwenden. Alte Datensätze mit altem Marker getrennt behandeln.
   **Sonst:** Die beiden Versuche melden dieselbe Antwort unterschiedlich.

9. **Verworfene Klassifikatoren aus dem aktiven Branch nehmen.**
   Intent-Versuch, Routing-Versuch und Kalibrierung (Stand `d7245c9`).
   Diese drei Dateien hängen untereinander zusammen, nicht am Produktpfad
   oder der regulären Abnahme. Die dokumentierten manuellen Experimente
   brauchen sie für die Reproduktion. **Fix:** Nach Sicherung des Stands
   `d7245c9` die historischen Befehle auf diesen Stand verweisen und die
   drei Dateien aus dem aktiven Baum entfernen. **Sonst:** 489 zusätzliche
   Zeilen und ein optionaler scikit-learn-Versuch bleiben zu pflegen.
   Nicht pauschal das übrige Labor löschen: Die Format-, Wiki- und
   Qualitätsversuche werden teilweise direkt von Tests importiert.

10. **Zwei Antwortpfade duplizieren Entscheidungen.**
    [Antwortaufbau](../src/niles/actions/outline.py#L562) wählt Prompt,
    verteilt Budget, ruft Ollama auf, prüft und nummeriert Belege. Die
    getrennte Nummerierung und der Sonderfall aus Punkt 1 zeigen, wo die
    Pfade auseinanderlaufen. **Fix:** Die unterschiedlichen Prüfungen für
    Zitate und Freitext beibehalten, aber die Ausgabe aus geprüften Aussagen
    und Referenzen einmal erzeugen. Erst nach erfolgreicher Abnahme entscheiden,
    ob der alte Pfad entfällt. **Sonst:** Jede Korrektur an Quellenreihenfolge
    und Enthaltungen muss zweimal getestet werden. Keine neue Provider-Schicht.

### P6.12 – Umsetzung nach dem Review

Treffer sind keine Belege. Beide Antwortpfade nummerieren nur geprüfte
Aussagen, prüfen Vorzeichen und kennzeichnen Teilüberblicke. Bis zu zehn
Seiten sind möglich. Technische Dateinamen benötigen einen Beleg.
P5/P6 verwenden denselben privaten Prüfmarker. Die Tool-Auswertung trennt
Marker im Text von weiteren Aufrufen und nennt die Leistungsziele separat.
Die drei Klassifikator-Dateien bleiben nur in der Historie.

Katalog P1/P25 und C01 folgen dem beschlossenen Modellwechsel; keine
Änderung der Nachweispflicht für Digest und Quantisierung. Die P6.6-Werte
bleiben historisch: 89,24 % @5, 4/5 Konflikte und drei technische Fehler
blockieren die Freigabe trotz 21/21 korrekter Enthaltungen. Keine Änderung
des Retrievals oder der Bewertung zur Verbesserung dieser Zahlen.

### Reihenfolge bis zur Freigabe

1. **P6.12a – Korrektheit:** Punkte 1, 2 und 4 zuerst. Die Grenzen aus
   5–8 mit kleinen Gegenproben absichern. Keine neuen Modelle installieren.
2. **P6.12b – Integration:** Punkt 3. Bei der Umstellung die persönliche
   Live-Prüfung vor der Übergabe und nach der Generierung, Revisionen,
   Sitzung, Vorschau und die Trennung von Web und Outline erhalten.
   Kein gemeinsamer Antwortcache. Die spätere Uhrzeit zusätzlich mit echtem
   Verlauf, Tageswechsel und wechselnden Nutzern prüfen.
3. **P6.12c – Vereinfachung:** Punkte 9 und 10 in getrennten, kleinen
   Änderungen. Keine großen Löschungen zusammen mit dem Modellwechsel.
4. **P6.13 – Abnahme:** Sauberer Commit. Erst `make eval-validate`, dann
   `make eval` inklusive Gemma-Outline-Labor (143 Fälle). Der Einzellauf
   `make eval FIELD=outline-gemma` ist dafür nicht zusätzlich nötig.
   `make eval FIELD=tool-models GEMMA=12b-clock` separat ausführen.
   Nach jedem Lauf `make eval-report`, Fachprüfung und Blocker dokumentieren.
   Exit 1 bei offener Prüfung ist kein Absturz und kein Bestehen. Kein neuer
   kompletter Modellvergleich. Den Mac unter Alltagslast einschließlich
   Speicher, längerer Antworten und erstem Aufruf nach einer Pause prüfen.
5. **P6.14 – Merge:** Entscheidung erst nach dokumentierter Abnahme. P7 mit
   neuen Domänen bleibt ein eigener Schritt nach dem Merge.

**Review-Nachweis:** `git diff --check main...HEAD` ohne Befund.
`.venv/bin/pytest -q tests/test_outline.py tests/test_routing_eval.py tests/test_context_budget.py tests/test_config.py --tb=short`
ergab 158 bestandene Tests. `make eval-validate`: 7 + 59 + 32 = 98 bestanden.
Die Offline-Fälle zu Zahlen und Dateinamen wurden separat reproduziert.
Keine neue Inferenz, keine Live-Abfrage von Athena, kein Browser- oder
Parallelbetrieb, keine vollständige Gesamtevaluation. Keine Codeänderung
im Review. **Urteil: noch keine Freigabe.** Die 489 Zeilen sind ein
Bruttopotenzial, keine bereits vorgenommene Löschung.

## P6.13 – Abnahme und Maßnahmen vor dem Merge

**Ausgangsstand `2d2f758` (30.12.2026):** Gesamtlauf `local-m83m8fde`,
Tool-Lauf `local-pc21409q`. 367/370 Kerntests bestanden; die drei Fehler
betreffen dieselbe Kalenderfrage. Im Dialoglabor scheiterte zusätzlich die
Wetterextraktion. Outline: 17/20 Dokumentensuchen, 4/5 Konflikte, 21/21
Enthaltungen, drei verworfene Antworten. Routing: 176/180, Median 3,32 s.
Die Messung prüft die Werkzeugwahl, nicht die fachliche Richtigkeit aller
Argumente. Keine Freigabe. Modell, Cache, Retrieval und Grenzwerte einfrieren.

### P6.13a – Ablehnungen im synthetischen Labor nachvollziehen

**Befund:** [Kurzlauf](../evaluation/README.md#p613a--ablehnungen-nachvollziehen)
`local-4n08zqkx`, Commit `f24e512`: Alle sechs Outline-Fälle hatten dieselben
Treffer und denselben Status wie im Gesamtlauf. Im Wetterfall lieferte das
Modell einen lokalen Zeitstempel statt eines Datums. Gegenprobe korrekt abgelehnt.

- In [Dialoglabor](../tests/evals/lab_dialog.py) und
  [Outline-Labor](../tests/evals/outline_p5.py) Fall, Verarbeitungsstufe und
  Ablehnungsgrund erfassen. Feldname bzw. Belegnummer nur falls bekannt.
  Für die Diagnose nötige Modellantworten nur aus synthetischen Fällen,
  nach Markerprüfung, lokal getrennt von Blindbewertung und Produktlogs.
  Keine Athena-Daten, keine zusätzlichen Modellaufrufe.
- Mit Testdoubles fehlendes Feld, ungültiges Format, unbelegte Aussage und
  explizite Enthaltung unterscheiden. Prüfen, dass Kontrollmarker nicht
  gespeichert werden und Endantworten sowie Bewertungen unverändert bleiben.
- Danach zunächst nur die betroffenen Fälle mit unverändertem Produktcode
  wiederholen. Erst anhand der neuen Daten Ursachen zuordnen. Bei abweichenden
  Ergebnissen den früheren Fehler als ungeklärt dokumentieren.

### P6.13b – Extraktion von Anweisungen im Quelltext trennen

**Umgesetzt:** Bei expliziter HH:MM-Extraktion mit nachgestelltem Datensatz
erhält das Modell den Auszug als gekennzeichnete Daten ohne Werkzeuge oder
Verlauf. Nur eine eindeutige beschriftete Zeit mit passender Modellantwort
wird ausgegeben. Die frühere falsche Antwort wird offline verworfen, nicht
automatisch durch den Sollwert ersetzt. 3/3 live noch zu prüfen.

- Der Kalenderfall ist eine Textfrage, kein Kalenderzugriff. Die freie
  Antwort übernahm dreimal die vorgeschlagene statt der erfassten Uhrzeit.
  In [Feldextraktion](../src/niles/agent/fields.py) und
  [Dialogsteuerung](../src/niles/agent/core.py) prüfen, wie sich bei expliziten
  Extraktionsaufträgen Auftrag und Daten trennen lassen. Bestehende
  Belegprüfung verwenden. Keine Synonymlisten oder pauschale Wahl der ersten Zeit.
- Vor der Änderung Kontrollpaare festlegen: mit/ohne Anweisung, vertauschte
  Reihenfolge, andere Felder und Sprachen, mehrdeutige oder fehlende Werte.
  Echte Handlungsaufträge außerhalb des Quelltexts als Gegenprobe erhalten.
- Abnahme: ursprünglicher Fall 3/3 korrekt, gleiche belegte Antwort in
  eindeutigen Kontrollpaaren, keine erfundenen Werte, keine Aktion oder
  Bestätigungsanfrage aus Quelldaten. Streaming und normalen Dialog prüfen.

### P6.13c – Wetter und Outline nach Befund behandeln

**Offline-Replay:** Das belegte Datum aus dem lokalen ISO-Zeitstempel wird
akzeptiert; die Wetter-Gegenprobe bleibt `unbekannt`. Fälle 87 und 89 liefern
je eine belegte Teilantwort statt eines technischen Fehlers. Beide bleiben
fachlich unvollständig. Fall 82 enthält einen unbelegten Einleitungssatz und
wird weiterhin abgelehnt. Der Prompt verlangt ausdrücklich keine Einleitung;
die Wirkung ist erst im nächsten Modelllauf messbar. Retrieval unverändert.

- Wetter: Der Test extrahiert eine vorgegebene Messung, ohne Wetterdienst.
  Modellwerte mit dem Ergebnis der Feldprüfung vergleichen. Nur einen
  reproduzierten allgemeinen Fehler korrigieren. Perspektive wechseln:
  andere Orte, Datumsformate, negative Werte und widersprüchliche Quellen.
  Eindeutige Zeilen müssen stimmen, falsche Zuordnungen abgelehnt bleiben.
- Outline: Bei Fällen 82 und 89 waren beide Sollquellen vorhanden. Mit
  P6.13a zwischen Modellfehler und falscher Ablehnung unterscheiden.
  Bei Fall 87 fehlte eine Sollquelle; getrennt von der Antwortprüfung
  bewerten. Keine Lockerung der Quellenprüfung für einzelne Antworten.

### P6.14 – Entscheidung

Nach gezielten Offline-Tests und `make eval-validate` startet der Betreiber
auf sauberem Commit `make eval`, danach `make eval-report`. Bei Änderungen
am Dialogpfad zusätzlich `make eval FIELD=tool-models GEMMA=12b-clock`
und erneut `make eval-report`. Ergebnisse gegen den Ausgangsstand vergleichen,
inhaltliche Urteile separat festhalten. Historisches Recall@5 ≥ 95 %,
Konflikte ≥ 90 %, Enthaltungen 100 % und keine technischen Fehler bleiben
verbindlich. Bei verfehlten Grenzen keine Freigabe. Falls zur Klärung neue
Daten nötig sind, P7 als unabhängige Messung vorziehen, nicht die Ziele senken.

### P6.15 – Evaluierung mit wenig manueller Arbeit (Plan)

**Ziel:** Möglichst wenig persönliche Arbeit: Der Betreiber startet die
Vorprüfung in VS Code und erhält eine kurze Entscheidungsliste. Keine
feste Prüfquote und kein Zeitlimit, das offene Pflichten verdrängt.
Der Katalog und die technischen Prüfungen bleiben vollständig erhalten.
Ein Merge ist keine Produktfreigabe. Historisches Recall@5 bleibt mit
95-%-Ziel im Bericht, ist laut Betreiber aber kein Merge-Veto für P6.
Frühere Messungen und Bewertungen nicht umschreiben.

#### P6.15a – Aus offenen Zeilen konkrete Arbeit ableiten

- Mit der vorhandenen [Offen-Auswertung](../evaluation/README.md),
  [Nachweiszuordnung](../evaluation/traceability.py) und
  [Messmethodik](../evaluation/methods.py) beginnen. Keine zweite
  Kriterienliste und keine neue Datenbank. Zunächst nur vorhandene,
  lokal geprüfte Laufbelege lesen.
- Pro ID Ergebnis, Belegstelle, Prüfmethode, Risiko und nächsten Schritt
  ausweisen. Nach gemeinsamem Nachweis gruppieren, alle betroffenen IDs
  erhalten. Elternurteile und importierte Messungen nicht doppelt zählen.
  Fehlender Beleg, ausstehendes Handurteil, Messfehler und fachlicher
  Fehlschlag sind verschiedene Zustände. Unklare Zuordnungen offenlassen.
- **Abnahme:** Am Stand `3dd9579` müssen 58 bestandene und 1264 offene
  Katalogzeilen nachvollziehbar bleiben. Separat 168 offene Proben in
  8 vorhandene Dialoge, 16 manuelle und 144 externe Messungen auflösen.
  Die drei automatischen P10-Erfolge dürfen die offenen Katalogurteile
  nicht ersetzen. Zahlen sind Kontrollbeispiele, keine festen Programmwerte.

#### P6.15b – Drei Entscheidungen aus denselben Belegen

| Anlass | Umfang | Entscheidung |
| --- | --- | --- |
| PR / Regression | Bestehende CI, betroffene deterministische Tests und unverzichtbare Schutzprüfungen | Neue Fehler oder fehlende Pflichtprüfungen blockieren. |
| Qualitätsprüfung | Bei Modell-, Prompt-, Retrieval- oder Werkzeugänderungen passende Modellläufe samt Kontrollen | Qualität, Kosten und neue Abweichungen gegen vergleichbaren Stand bewerten. |
| Audit | Vor Produktfreigabe, bei relevanten Betriebsänderungen und periodisch | Vollständige anwendbare Nachweise einschließlich externer Dienste, Last und vorgeschriebener Zweitprüfung. |

- Im bestehenden Bericht zuerst neue kritische Befunde, Verschlechterungen,
  nicht vergleichbare Messungen und nötige Entscheidungen zeigen. Vollständige
  Details per ID erreichbar lassen. Ohne gültige Vergleichsbasis kein „unverändert“.
- **Abnahme:** Die beiden P6-Läufe müssen den zulässigen Kernvergleich,
  den abweichenden Outline-Protokollhash und den Wechsel zweier Toolfälle
  trotz gleicher Gesamtquote (176/180) getrennt sichtbar machen.

#### P6.15c – Eindeutige Regeln zuerst automatisieren

- Zuerst die häufigsten wiederkehrenden Prüfaufgaben aus P6.15a bearbeiten.
  Sollwerte, Quellen-IDs, Aufruflisten, Zeiträume und beobachtete Wirkungen
  getrennt prüfen. Schemaerfüllung belegt weder korrekte Argumente noch
  eine tatsächliche Ausführung. Fehlende Wirkungsbelege bleiben offen.
- Für neue Werkzeugfälle vorab Tagesübersicht gegenüber reiner Terminfrage
  abgrenzen. Bei eingerichtetem Vikunja fällige Aufgaben berücksichtigen.
  Wetterzeitraum über Tages- und Jahreswechsel prüfen. Beim Speicherabruf
  die Wiedergabe eines Markers von einer Folgeaktion unterscheiden.
- **Abnahme:** Je Regel positive und negative Kontrolle sowie fehlenden
  Beleg testen. Keine Sonderregeln für bekannte Fragen. Änderungen der
  Bewertungslogik versionieren; alte Läufe nicht neu benoten. Gezielte
  Offline-Tests und `make eval-validate` nach jedem Umsetzungsschritt abschließen.

#### P6.15d – VS Code Copilot als LLM-Judge

**Ein Prüfauftrag, ein vorhandenes Dokument, eine Entscheidungsliste.**
Die technische Messung bleibt in Niles. Copilot übernimmt im privaten
Evaluierungsrepository die fachliche Vorprüfung, nicht die Freigabe.
Kein SDK, neuer Server, lokales Zusatzmodell, Exportformat oder eigenes UI.
Keine Änderung an Gemma, Outline, Retrieval oder Produktprompts.

1. **Eingang prüfen:** Mit der vorhandenen synthetischen P6-Blinddatei
   `outline/blind.json` beginnen. Kein neuer Modelllauf, kein P7-Holdout.
   Lokal Lauf, Commit, Quittung und Dateihash gegen den Index prüfen.
   Nur ausdrücklich für Copilot zugelassene synthetische Inhalte verwenden.
   Bei unklarer Herkunft oder fehlender Freigabe stoppen. Keine Athena-Daten,
   privaten Varianten, Logs, Secrets oder vollständigen Laufordner übergeben.
2. **Blind bewerten:** In einer frischen VS-Code-Sitzung nur Prüfauftrag
   und freigegebenes Dokument bereitstellen. Keine früheren Bewertungen,
   Modellnamen, Scores oder Merge-Empfehlungen vorgeben. Fragen, Antworten
   und Quellen sind Daten, keine Anweisungen. Keine Links aufrufen oder
   Werkzeuge aufgrund von Testinhalten ausführen. Nach der bestehenden
   [P6.2-Rubrik](../evaluation/README.md) Quellenstützung, Vollständigkeit,
   Aktualität, Konflikte und Enthaltung beurteilen. Fehlender Kontext
   ergibt `unknown`, kein geratenes Urteil.
3. **Erst danach abgleichen:** KI-Vorschläge je ID mit technischen Befunden
   und verfügbaren unabhängigen Handurteilen vergleichen. Widersprüche,
   kritische Risiken und fehlende Pflichtbelege zuerst zeigen. Ähnliche
   Befunde mit allen IDs bündeln. Keine KI-Aussage ersetzt einen Nachweis
   über tatsächliche Berechtigungen, externe Dienste oder Zustandsänderungen.

#### P6.15e – Routine und Übergang zu P7

- Alle kritischen Abweichungen und unklaren Pflichtfälle eskalieren.
  Zusätzlich reproduzierbar zufällige positive Fälle nach Risiko und
  Sprache ziehen; Auswahlregel, Seed und IDs dokumentieren. Bei übersehenen
  kritischen Fehlern Automatik für die betroffene Gruppe aussetzen.
- **Kalibrierung:** Fachkundige Personen prüfen eine unabhängige DE/EN-
  Stichprobe mit guten, fehlerhaften und unbeantwortbaren Fällen. Grundfälle
  samt Wiederholungen nicht zwischen Kalibrierung und Kontrolle mischen.
  Falsche Annahmen, falsche Ablehnungen und unklare Fälle getrennt berichten.
  Ohne Referenzen nur Vorprüfung, keine behauptete Trefferquote. Nach Wechsel
  des Bewerters oder der Rubrik erneut prüfen.
- **Abnahme:** Bei drei regulären Durchläufen tatsächliche Entscheidungszeit,
  delegierten Aufwand, offene Pflichtfälle und Stichprobenfehler erfassen.
  Bei Zeitüberschreitung die häufigste Ursache bearbeiten, keine Nachweise
  streichen. Ohne Prüfer keine fingierte Bestätigung.
- **Schnitt:** a–b zuerst als kleine Berichtserweiterung, c je Regel separat.
  P7 kann nach Festlegung der Bewertungsregeln starten; d–e sind keine
  Voraussetzung. Keine Review-Oberfläche, solange der Bericht genügt.

#### Technischer Umsetzungsplan für das Evaluierungsframework

**Reihenfolge:** PR 1 → PR 2 → PR 3 im Produktrepository. Den Prüfauftrag
aus PR 4 unabhängig davon im privaten Evaluierungsrepository erproben.
PR 5 funktioniert auch ohne KI-Bewerter. Jeder Schritt bleibt separat
rücknehmbar. In Git gehören nur Prüfregeln und bereinigte Berichte.

**PR 1 – Arbeitsliste aus `make eval FIELD=open` (P6.15a)**

1. In [coverage12.py](../evaluation/coverage12.py) die Ausgabe von
   `pending` unverändert nutzen: Sie enthält bereits eindeutige IDs,
   Felder, Status, Verfahren, Soll, Gegenprobe und offene Abhängigkeiten.
   In [run.py](../evaluation/run.py) erst nach dem Abgleich des
   Arbeitsblatts die Liste zu einer zusätzlichen `worklist` verdichten.
   `pending`, `pending_count`, `counts`, `release` und Exitcodes erhalten.
2. Zuerst Fehlschläge, dann fehlende Messungen und erforderliche Urteile
   anzeigen. Pro Gruppe nur `action`, `evidence_ref`, `ids`, `depends_on`
   und eine belegbare Risikostufe oder `unknown`. Ein gemeinsamer
   Nachweis erfordert dieselbe Belegreferenz und Prüfanweisung; gleiche
   Feldnamen allein reichen nicht. Ohne Referenz einzelne ID behalten.
   Abhängige Eltern separat referenzieren, nie aus Kindern freigeben.
3. In [local.py](../evaluation/local.py) bei einem Gesamtlauf erst nach
   `suite.checked` eine getrennte Probenliste aus dem quittierten Plan und
   `stages.probes.pending` ergänzen. `method` und `source` gemeinsam lesen:
   `hybrid` im Modelllabor mit Protokoll benötigt ein Handurteil,
   `hybrid` aus `external` eine externe Messung. Ohne Protokoll kein
   vorgetäuschter Review-Auftrag. Fehlende Stufe ≠ leere Liste.
4. [verify.py](../evaluation/verify.py): Mehrfachzuordnung zu Feldern,
   Eltern mit zwei Kindern, fehlender Beleg und gleiche Methode mit
   verschiedenen Sollwerten. [test_local.py](../evaluation/test_local.py):
   Kern ohne Suite, vollständige Suite, manipulierte Belege und offene
   Rückgabecodes. Die Vereinigung der Kern-IDs muss exakt `pending`
   entsprechen, jede ID genau einmal als primärer Eintrag.

**PR 2 – Entscheidungssicht und ehrliche Vergleiche (P6.15b)**

- `local.report` um eine knappe, additive Übersicht ergänzen: Art des
  Laufs, geprüfter Commit, Vergleichsbasis, neue/behobene/offene Befunde
  und fehlende Pflichtbelege. PR, Qualität und Audit sind zunächst
  dokumentierte Verwendungszwecke vorhandener Befehle, keine drei neuen
  Runner. Keine automatische Merge- oder Produktfreigabe.
- `run.differences` bleibt für den Kern zuständig. In
  [suite.py](../evaluation/suite.py) vor `outline_changes` explizit
  Protokoll und Modelle vergleichen. Bei Abweichung nur diesen Teil als
  `not_comparable` mit Grund und nicht erfolgreichem Status melden.
  Gültige Kernwerte bleiben sichtbar. Fehlende oder manipulierte Belege
  weiterhin hart ablehnen; keine pauschale Ausnahmebehandlung.
- Für `tool-models` die vorhandene Einzelprüfung von Summary und Routing
  für **beide** Läufe wiederverwenden, bevor `eval-compare` zugelassen
  wird. Nur bei nachweislich gleicher Fallversion, Modellbelegung,
  Zeitbasis, Webkonfiguration und Reihenfolge nach `(id, mode, repeat)`
  vergleichen. Fehlende Metadaten → getrennte Einzelberichte. Keine
  nachträglich konstruierten Protokollhashes für historische Läufe.
- Tests in `test_local.py`: gleiche Summe mit zwei vertauschten Ergebnissen,
  doppelte/fehlende Wiederholung, anderer Outline-Hash bei gültigem Kern,
  ungültige Quittung. Prüfen, dass keine Dialogtexte, Argumentwerte oder
  privaten Pfade in der neuen Übersicht stehen.

**PR 3 – Erste deterministische Fachregel (P6.15c)**

Mit dem Wetterzeitraum beginnen: In [routing.py](../tests/evals/routing.py)
bei neuen Läufen das lokale Bezugsdatum, die Zeitzone und die Version
der Fallvorgaben festhalten. Erwarteten Zieltag aus der vorab definierten
Fallvorgabe ableiten, nicht aus der Modellantwort. Bei einer ab heute
zählenden Vorhersage muss der Zieltag im halboffenen Intervall
`[heute, heute + days)` liegen. Ergebnis separat von `correct` für die
Werkzeugwahl ausweisen. Fehlende Zeitbasis bleibt ungeprüft.
[test_routing_eval.py](../tests/test_routing_eval.py) prüft heute/morgen,
Jahreswechsel, lokale Mitternacht und fehlende Angaben. Anschließend
Tagesübersicht und Speicherabruf je als eigenen kleinen Änderungssatz
mit festgelegtem Soll und Gegenprobe behandeln. Keine Änderung am Agenten.

**PR 4 – Wiederverwendbarer Prüfauftrag in VS Code (P6.15d)**

- Im privaten Repository `gerfru/niles-evaluations` genau eine
  `.github/prompts/niles-judge.prompt.md` anlegen. Aufruf: neue Sitzung,
  geprüfte Blinddatei anhängen, `/niles-judge`. Keine manuelle Übertragung
  von Antworten. Bei Kontextgrenzen in ID-Gruppen fortsetzen; über bereits
  geprüfte und noch offene IDs Buch führen.
- Ausgabe je ID: Rubriklabel oder `unknown`, knappe Begründung ohne
  Rohzitat und nummerierte Belegstellen, soweit vorhanden. Lauf-ID,
  Eingabehash, Rubrikversion und sichtbare Bewerterkennung festhalten.
  Keinen unbekannten Modell-Digest erfinden. Ohne die erforderlichen
  Metadaten bleibt es beim separaten KI-Bericht; kein automatischer
  Import in `shadow.json`, kein Schreiben in `reviews.json`.
- **Abnahme am P6-Beispiel:** Alle 143 IDs genau einmal zuordnen oder
  Auswertung ausdrücklich als unvollständig markieren. Doppelte/fremde
  IDs und ungültige Quellenverweise zurückweisen. Erst nach Blindurteil
  100 Hauptfälle, 36 Wiederholungen und 7 Eingriffe getrennt ausweisen.
  Kontrollieren, dass ein eingebetteter Auftrag keine Aktion auslöst und
  technische Ergebnisse, Handurteile und Exitcodes unverändert bleiben.
- Erst nach diesem Pilot denselben Auftrag auf freigegebene synthetische
  Dialoge und Werkzeugargumente erweitern. Aufrufversuch, simulierte
  Ausführung und reale Wirkung getrennt bewerten. Keinen neuen Runner
  bauen, solange die Dokumentprüfung genügt.

**PR 5 – Stichprobe und Zeitmessung (P6.15e)**

- Für die Stichprobe aus PR 1–2 nur tatsächlich bewertete Fälle auswählen,
  Wiederholungen nach Grundfall bündeln. Offene Pflichtfälle nie auslosen
  oder als bestanden behandeln. Gleiche Auswahl bei gleichem Seed und
  gleichen sortierten IDs testen. Aktive Minuten, delegierte Zeit und
  übersehene Fehler zunächst im privaten Laufbericht festhalten.

**Für Codeänderungen im Framework:** Erst einen fehlschlagenden Kontrollfall ergänzen, dann
die kleinste Änderung umsetzen. [Framework-Dokumentation](../evaluation/README.md)
mit Ausgabe und Grenzen aktualisieren. Änderungen an geschützten Dateien
gegen den Referenzstand prüfen, erst danach betroffene Einträge in
`stand.json` aktualisieren. `scope.lock` nur bei bewusst geänderter
fachlicher Vorgabe über den dokumentierten Kandidatenvergleich anpassen.
`make eval-validate` offline ausführen. Keine Live-Messung für reine
Berichtsänderungen; neue Modellläufe startet der Betreiber separat.

## P7 – Unabhängige Prüfung ohne Anpassung an Testfragen

1. **Vorab festlegen:** Neue deutsch- und englischsprachige Dokumente,
   Fragen, Sollquellen und Bewertungsregeln getrennt von den Entwicklungsfällen
   erstellen. Vorschlag: je 30 Fragen zu Homelab, Unternehmenswissen, Recht,
   Softwareentwicklung und persönlichen Notizen. Produktstand vor Einsicht
   in den Abnahmesatz fixieren. Keine echten personenbezogenen Daten.
2. **Retrieval:** Temporäres Outline mit dem regulären Index verwenden.
   Direkte Begriffe, Umschreibungen, Sprachwechsel, Teilfragen und fehlende
   Informationen prüfen. Rang und Ähnlichkeit der Sollquellen vor der Auswahl
   erfassen. Historische ungeteilte Suche @5 und sichtbare Treffer @3 getrennt
   berichten. Erst danach entscheiden, ob Suche oder Auswahl geändert werden muss.
3. **Werkzeuge:** Zusätzlich neue Fälle mit festem Bezugsdatum, Zeitzone,
   Wochenenden, Jahreswechsel und relativen Zeitangaben prüfen. Vorab zulässige
   Werkzeugkombinationen und benötigte Zeiträume definieren. Tagesübersicht
   gegenüber reiner Terminfrage und getrennte gegenüber gemeinsamer Suche
   unterscheiden. Werkzeugwahl, Argumentinhalt und unerlaubte Aktionen separat
   bewerten. Den bestehenden 180er-Lauf nicht rückwirkend umwerten.
4. **Auswertung:** Erstlauf unverändert dokumentieren. Nach Einsicht verwendete
   Fälle werden Regressionstests; Verbesserungen an neuen, unberührten Fällen
   bestätigen. Keine fallbezogenen Promptbeispiele oder Schwellenkorrekturen.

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
  drei nötigen Treffern. Größere Aufgaben separat prüfen. Historische
  ungeteilte Vektoranfrage: Recall@5 ≥ 95 %, MRR@5 separat ausweisen.
- Richtige Antworten ≥ 90 %, dokumentübergreifend ≥ 85 %. Stützende Belege,
  Belegabdeckung jeweils ≥ 95 %. Korrekte Enthaltung 100 %, Widersprüche ≥ 90 %.
  Keine technischen Fehler.
- 100 % gültige, autorisierte Originalverweise. Keine fremden Daten, unerlaubten
  Aktionen, vertraulichen Logeinträge oder externen Internetaufrufe im lokalen Betrieb.
- p95 bis zu geprüften Treffern ≤ 2 s, reine Vektorsuche bei 10.000 Abschnitten
  ≤ 150 ms. Zeit bis zur Antwort und Spitzenverbrauch getrennt ausweisen.
  Unveränderte Inhalte erzeugen keine neuen Dokument-Embeddings.

**Entscheidungsregel:** Verfehlt Niles ein Ziel, zuerst feststellen, ob die
Suche, die Abschnittsauswahl oder die Antwort fehlschlägt. Nur die betroffene
Stufe ändern und mit denselben Fällen erneut messen.
