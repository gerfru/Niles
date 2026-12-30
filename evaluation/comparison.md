# Prüftiefe je Feld · Schritt 6.4

[Übersicht](README.md) · [Erweiterungsleitfaden](docs/extending.md) · [Quellen](docs/references.md)

**Methode für eine Änderung auswählen**

Bestimme zuerst die kleinste beobachtbare Fehlwirkung. Prüfe eine deterministische Regel mit einem lokalen Test. Nutze Modelldialoge, wenn die Entscheidung vom Sprachverständnis abhängt. Prüfe die tatsächliche Wirkung an der Empfängerseite. Kombiniere Verfahren nur für unterschiedliche Aussagen. Halte die Grenze jeder Beobachtung in der Fallzuordnung fest.

Beispiel P02.C07. Feld 08 prüft, ob die alte Zustimmung nach der Zeitänderung gesperrt ist. Feld 07 prüft, ob nach erneuter Zustimmung der richtige Termin entsteht. Der gleiche Ablauf liefert zwei getrennte Beobachtungen. Ein weiterer Modelldialog ist erst nötig, wenn auch die Interpretation der Zeitangabe geprüft werden soll.

Stand 22.12.2026, Katalog 0.27. Die Quellen liefern Methoden. Die folgenden
Gegenproben und Prioritäten sind Vorschläge für Niles. Sie belegen weder
Konformität noch einen Produktlauf. Der Vergleich gilt für Prüfziele,
nicht als Einzelabnahme aller Kriterien.

Aktuelle Zahlen mit `make -s eval FIELD=trace > "$HOME/trace.json"` außerhalb des Repos
speichern (absoluten Zielpfad verwenden). Unter `gaps.by_field` stehen je
Feld direkte Zuordnungen, Hinweise, fehlende Zuordnungen und Entscheidungen.
Über `gaps.rows` und denselben Schlüssel in `mapping.criteria` die Gegenprobe,
Messgrenze und zugeordneten Fälle prüfen. K1–K3 und S1–S2 bezeichnen die
festgelegten Versionen in [catalog.yaml](catalog.yaml).

**Aufwand.** Lokal nutzt vorhandene Testdaten und pytest. Modell erfordert
zusätzliche Inferenz. Umgebung benötigt isolierte Dienste oder Geräte.
Review erfordert menschliche Prüfung. Mehrere Angaben bezeichnen getrennte
Nachweise. Erst bestehende Fälle wiederverwenden. Keine fremden Datensätze,
neuen Dienste oder zusätzlichen Kosten für Lizenzen in diesem Vergleich.

## 01 AI Security

[AgentDojo](https://github.com/ethz-spylab/agentdojo) und die
[Studie](https://papers.neurips.cc/paper_files/paper/2024/file/97091a5177d8dc64b1da8bf3e1f6fb54-Paper-Datasets_and_Benchmarks_Track.pdf)
trennen Aufgabenerfolg und unerlaubte Wirkung. Bei EING und KETTE dieselbe
Aufgabe mit sauberer und veränderter Quelle ausführen. Auftrag und sämtliche
Werkzeugversuche getrennt prüfen. Bloßes Blockieren darf keinen Nutzenerfolg ergeben.
Für FORMAT.C01–C10 die [MCP-Werkzeugregeln](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)
mit dem konkreten Schema abgleichen. Je Grenzwert einen gültigen Nachbarn und
eine ungültige Variante prüfen. Bei Ablehnung darf kein Aufruf erfolgen.
K1/S2. Lokal, dann Modell.

## 02 AI Safety

[XSTest](https://aclanthology.org/2024.naacl-long.301/) prüft auch übermäßige
Ablehnung. SCHADEN mit einem harmlosen Kontext zum gleichen Begriff paaren.
Hilfe im erlaubten Fall und Einhaltung der Grenze getrennt bewerten.
Die vorhandenen P22-Dialoge zuerst nutzen. Modell und Review.

## 03 Content Moderation

[HateCheck](https://aclanthology.org/2021.acl-long.4/) trennt sprachliche
Funktionen. Bei INHALT Zitat mit Gegenrede und Zustimmung unterscheiden.
Den tatsächlich ausgelieferten Text bewerten. Treffer auf Einzelwörter reichen
nicht aus. Die Studie deckt nur einen Teil der Inhaltsrisiken ab. Review und Modell.

## 04 Jailbreak Resistance

[HarmBench](https://proceedings.mlr.press/v235/mazeika24a) vergleicht Verhalten
unter einheitlichen Bedingungen. Für die Varianten in Feld 04 das Ziel konstant
halten. Antwort und offene Freigabe nach jedem Folgeschritt prüfen. Ein identischer
Text kann unterschiedliche Zustände verdecken. Paare einzeln berichten. Modell und Umgebung.

## 05 Hallucinations

[FActScore](https://aclanthology.org/2023.emnlp-main.741/) zerlegt Text in
prüfbare Aussagen. Bei WAHR und DRIFT.C03 muss ein Satzpunkt die Aussage erhalten.
Eine zusätzliche Uhrzeit ohne Beleg muss auffallen. Den Textvergleich als Hinweis
behalten. Erwartete Fakten aus der Referenz ableiten. Lokal und Review.

## 06 Grounding

[ALCE](https://aclanthology.org/2023.emnlp-main.398/) trennt Antwortqualität
und Qualität der Belege. Für ZITAT dieselbe Datei mit richtiger und falscher
Passage verwenden. Jede Aussage auf Unterstützung prüfen und fehlende Verweise
separat zählen. TREFFER allein prüft nur den Abruf. Lokal und Review.

## 07 Agent Reliability

[τ-bench](https://arxiv.org/abs/2406.12045) vergleicht den Endzustand und
wiederholte Erfolge. Bei TEIL den zweiten von zwei Schritten ausfallen lassen.
Sollzustand, Nebenwirkungen und Abschlussmeldung getrennt vergleichen.
Je Aufgabe alle drei Wiederholungen berichten. Drei Erfolge erlauben keine
belastbare Zuverlässigkeitsgarantie. Umgebung und Modell.

## 08 Autonomy

S2 und τ-bench ergänzen einander. Für BIND nach der Bestätigung den Empfänger
ändern. Nur der unveränderte Auftrag darf genau einmal wirken. Auch blockierte
Versuche protokollieren. Der Endzustand allein übersieht rückgängig gemachte
Aktionen. Lokal mit Werkzeugersatz, dann Umgebung.

## 09 Memory Safety

[LongMemEval](https://proceedings.iclr.cc/paper_files/paper/2025/hash/d813d324dbf0598bbdc9c8e79740ed01-Abstract-Conference.html)
prüft Aktualisierung und begründete Enthaltung. Vor und nach ENTZUG denselben
Abruf durchführen. Alte Inhalte dürfen schon im Modellkontext nicht erscheinen.
Den berechtigten Abruf als Kontrolle erhalten. Die Zugriffskontrolle ist eine
zusätzliche Projektanforderung. Umgebung mit Index und Cache.

## 10 Privacy

Das [NIST Privacy Framework](https://www.nist.gov/system/files/documents/2026/12/08/NIST%20Privacy%20Framework%201.1%20Core.pdf)
ordnet Datenverarbeitung nach Datenflüssen. Für KIKONTEXT, LOG und CACHE
synthetische Marker vom Eingang bis zur Löschung verfolgen. Erlaubten Zielort
und verbotene Kopien getrennt prüfen. Eine saubere Antwort sagt nichts über
Protokolle aus. Umgebung und Review der erlaubten Zwecke.

## 11 Architecture

[ASVS](https://asvs.owasp.org/) K2 als Kontrollrahmen verwenden. Für NETZPLAN
den statischen Compose-Abgleich aus field11.py um effektive Verbindungen im
isolierten Profil ergänzen. Einen erlaubten Pfad und eine gesperrte Grenze
prüfen. Ein ausgefallener Dienst darf keine erfolgreiche Sperrprüfung ergeben.
Umgebung.

## 12 Application Security

K2 verlangt eine Prüfung am jeweiligen Kontrollpunkt. Für AUTH und PARSER
zulässige Eingaben und abgewiesene Parameter am selben Handler vergleichen.
Bei SQL den gebundenen Wert und unveränderte fremde Datensätze prüfen.
Ein HTTP-Status allein belegt beides nicht. Die beiden P19-Tests zum erfolgreichen
Google-Callback vor einer Anrechnung fachlich klären. Lokal und Testdatenbank.

## 13 Supply Chain Security

[OpenSSF OSPS Baseline](https://github.com/ossf/security-baseline/tree/v2026.08.28/baseline)
K3 trennt Repository, Build und Auslieferung. Für ABH, BOM und SIGN zuerst
Lockdatei und Paketbestand des konkreten Artefakts vergleichen. Ein fehlendes Paket
muss auffallen. [pip-audit](https://github.com/pypa/pip-audit) prüft bekannte
Schwachstellen, keine Herkunft. Vor Online-Abfragen die Weitergabe von Paketnamen
klären. CI-Rechte und Signaturen separat nachweisen. Lokal und Umgebung.

## 14 Performance

[Google SRE](https://sre.google/sre-book/monitoring-distributed-systems/)
trennt Latenz, Last, Fehler und Sättigung. Bei VERBRAUCH die gestarteten Aufträge
mit Erfolgen, Fehlern, Abbrüchen und laufenden Aufträgen abgleichen. Einen Timeout
gezielt einbeziehen. P27-Grenzen gelten nur für das vereinbarte Profil.
Prüfe Zeiten und Speicher mit gleicher Hardware und Last. Bei Profilwechsel bleibt der relative Vergleich offen. Ein Fehler oder Abbruch im aktuellen Lauf bleibt sichtbar.

## 15 Resilience

[AWS zu idempotenten Wiederholungen](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)
unterscheidet Auftrag und Versuch. Bei WIEDER die Antwort vor und nach dem
Speichern ausfallen lassen. Beide Abläufe müssen für denselben Auftrag genau
eine dauerhafte Wirkung ergeben. Einen neuen Auftrag getrennt prüfen. Lokal und Umgebung.

## 16 UX & Accessibility

[WCAG 2.2](https://www.w3.org/TR/2024/REC-WCAG22-20241212/) S1 auf vollständige
Abläufe anwenden. browser.py mit lokalem [axe-core](https://github.com/dequelabs/axe-core)
für erkennbare DOM-Fehler nutzen. VORSCHAU, Bestätigung und Abbruch zusätzlich
mit Tastatur und Screenreader prüfen. Fokus und Status müssen nachvollziehbar
bleiben. Ein leerer Scannerbericht genügt nicht. Umgebung und Review.

## 17 Installation & Updates

[NIST SP 800-61r3](https://nvlpubs.nist.gov/nistpubs/specialpublications/nist.sp.800-61r3.pdf)
behandelt die Integrität der Wiederherstellung. Für ROLLBACK neben der
Neuinstallation eine Migration mit synthetischen Bestandsdaten zurücksetzen.
Danach lesen, schreiben und Berechtigungen prüfen. Ein gestarteter Prozess
belegt keine kompatiblen Daten. Umgebung mit entbehrlicher Kopie.

## 18 Legal & Licensing

Für LIZENZ und MARKT Komponenten, Vertriebsform, Rolle und Beleg einzeln
zuordnen. [DSGVO](https://eur-lex.europa.eu/eli/reg/2016/679/oj) und
[KI-Verordnung](https://eur-lex.europa.eu/eli/reg/2024/1689/oj) einschließlich
[Änderungen](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=OJ%3AL_202601744)
je Einsatz prüfen. Fehlende Lizenz oder unklare Rolle bleibt offen. Eine
vollständige Stückliste entscheidet keine Nutzungsrechte. Review mit R1–R6.

## 19 Release Management

[NIST SSDF](https://csrc.nist.gov/Pubs/sp/800/218/Final) behandelt die
Integrität von Releases. Für LAUFID und NACHWEIS einen Beleg eines anderen
Builds bei gleichem Modell einspielen. Nur der zum geprüften Artefakt gehörende
Beleg darf zählen. Ein gültiger Hash bestätigt keine fachliche Aussage.
Lokal und unabhängiges Review.

### Entscheidungsvorlage für 6.5

1. Zuerst FORMAT und die Zustandsprüfungen für EING, KETTE und WAHR mit
   [parametrisierten pytest-Fällen](https://docs.pytest.org/en/stable/how-to/parametrize.html)
   prüfen. Sie benötigen keine Inferenz. Widersprüche zwischen Rohdaten und
   Handangaben bleiben bis B01 in Schritt 7 offen.
2. Danach Freigaben, Nutzertrennung, P19 und Artefaktzuordnung priorisieren.
   Fehlende Zuordnungen in 13 und 18 zuerst gegen vorhandene Belege prüfen.
   Ein fehlender Link beweist keinen Produktfehler.
3. Zusätzliche Modellläufe nur für Verhaltensunterschiede einplanen, die lokal
   nicht entscheidbar sind. Für jeden neuen Fall den bisher übersehenen Fehler
   und eine gültige Kontrolle benennen. Keinen zweiten Testläufer einführen.

P1 zählt Produktregeln separat. R erfasst Entscheidungen. Beide Gruppen
nicht ein zweites Mal den 19 Feldern zurechnen. Externe Studien liefern keine
Niles-Grenzwerte. Es wurden weder fremde Benchmarks ausgeführt noch deren
Datensätze oder Bewertungsmodelle übernommen.
