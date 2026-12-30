# Niles AI · Architektur des Evaluierungsframeworks

[Übersicht](../README.md) · [Feature erweitern](extending.md)

Die Entscheidung erklärt die Werkzeugwahl. Die Beispiele vom 19.12. beziehen sich auf den damaligen Quellstand. Für aktuelle Befehle gilt die [Betriebsanleitung](../README.md).

**Version 1.3 · 19.12.2026 · Technische Entscheidung**

Wir verwenden pytest und die vorhandenen Modellfälle. Stabile IDs verbinden Katalog, Verfahren und lokale Nachweise.

Grundlage sind das [Qualitätsmodell](quality-model.md), das [Quellenverzeichnis](references.md) und der [Niles-Quellcode](../../src/niles/). Die Bewertung beruht auf einer statischen Prüfung. Umsetzung, Wirksamkeit und Zeitersparnis sind offen.

## 1. Drei Wege im Vergleich

| Kriterium | A · Bisherige Lösung fortführen | B · Schlanker Katalog und pytest | C · Gemara als internes Datenmodell |
|---|---|---|---|
| Aufwand | Geringer Einstieg. Hohe laufende Pflege bei getrennten Listen und Testpfaden. | Einmalig IDs verknüpfen und Abgleich ergänzen. Danach fachliche Änderungen an einer Stelle. | Zusätzliche Abbildung der Niles-Fälle auf Kataloge und Auswertungsprotokolle. |
| Lokaler Betrieb | Vorhanden. Der Modell-Workflow lädt den Bericht zu GitHub hoch. | Lokale Auswertung. Nur bereinigte Zusammenfassungen verlassen die Testumgebung. | Lokale YAML- oder JSON-Verarbeitung möglich. Kein zentraler Dienst nötig. |
| Vollständigkeit | Modellfälle teils nur nach Anzahl bewertet. Routing prüft bereits konkrete Kombinationen. | Getrennter Vergleich von Original-IDs, Pflichtvarianten und tatsächlich vorliegenden Nachweisen. | Einheitliches Format für Kontrollen und Ergebnisse. Niles muss Pflichtvarianten und Messpunkte weiter selbst prüfen. |
| Automatisierung | pytest und bestehende Auswertungen. Verweise auf Testpfade veralten bei Umbenennung. | pytest findet Verfahren anhand von IDs. Fehlende, doppelte und unbekannte Zuordnungen werden sichtbar. | Vorteil bei vorhandenen Gemara-Daten wie K3. Für andere Quellen und pytest sind Übersetzungen nötig. |
| Manuelle Prüfung | Im beschriebenen Ablauf separat dokumentiert. Verbindung zum konkreten Lauf ungeklärt. | Eine Anleitung je Verfahren. Je Prüfung ein datierter Nachweis zum geprüften Stand. | Ergebnisse lassen sich strukturiert austauschen. Kriterien, Urteil und Begründung bleiben fachliche Arbeit. |

**Entscheidung für B.** [Niles](../../pyproject.toml) nutzt bereits PyYAML, pytest und pytest-json-report. YAML eignet sich für kommentierte Entscheidungen, JSON für erzeugte Daten und vorhandene Datensätze. Ein zweites handgepflegtes Format entfällt.

[Gemara](https://gemara.openssf.org/faq/) definiert unter anderem Kontrollkataloge und Auswertungsprotokolle. Der [OpenSSF-Scanner](https://github.com/ossf/pvtr-github-repo-scanner) nutzt beides für GitHub-Projekte. Wir lesen die [OSPS Baseline](https://github.com/ossf/security-baseline/tree/v2026.08.28/baseline) direkt in ihrem Format. Ein Gemara-Export lohnt sich, sobald ein konkreter Empfänger ihn nutzt. Die [Python-SDK-Dokumentation](https://gemara.openssf.org/sdk/python-sdk.html) weist darauf hin, dass unbekannte Felder beim Einlesen entfallen können. Auch mit SDK brauchen wir eigene Vollständigkeitsprüfungen.

### Welche Muster wir übernehmen

| Quelle | Anwendung bei Niles |
|---|---|
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/test) und [LangChain AgentEvals](https://github.com/langchain-ai/agentevals) | Einzelne Schritte aus einem bekannten Zustand prüfen. Reihenfolge nur dort festlegen, wo sie das Ergebnis oder die Sicherheit beeinflusst. Eine Freigabe muss vor dem Schreiben erfolgen. Wetter und Kalender dürfen in beliebiger Reihenfolge abgefragt werden. |
| [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/agents/evaluation) | Werkzeugname und Argumente lokal getrennt prüfen. Den tatsächlichen Zustand der Gegenstelle zusätzlich feststellen. |
| [Anthropic · Erfahrungsbericht](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) | Reale Fehler als Ausgangspunkt für Regressionen nutzen. Die dort vorgeschlagenen 20 bis 50 Aufgaben sind eine Einstiegshilfe. Die nötige Fallzahl für Niles ergibt sich aus den Pflichtvarianten. |
| [OpenClaw · Sicherheitsmodell](https://docs.openclaw.ai/security) | OpenClaw geht von einer gemeinsamen Vertrauensgrenze je Gateway aus. Niles prüft zusätzlich die Trennung zweier unabhängiger Konten in derselben Installation. |

Die Beispiele ergänzen den Vergleich mit Google ADK, OpenAI Agents SDK, Home Assistant und den Forschungsarbeiten in den beiden Prüfberichten. Sie begründen die Methodenwahl. Keines dieser Frameworks ist für Niles erforderlich.

### 6.4 · Was wir wiederverwenden

**Entscheidung vom 19.12.2026.** Die Tabelle bewertet den Nutzen für Niles anhand des Bestands und der verlinkten Originaldokumentation. Keine neuen Abhängigkeiten installiert. Kein Vergleich von Geschwindigkeit oder Erkennungsraten.

| Einsatz | Entscheidung und Grenze |
|---|---|
| Alle technischen Felder | [pytest](https://github.com/pytest-dev/pytest), vorhandene HTTP-Doppel und PostgreSQL-Fixtures behalten. Bei echten Diensten eine getrennte Testinstallation verlangen. [Testcontainers](https://github.com/testcontainers/testcontainers-python) erst einsetzen, falls die vorhandene Rücksetzung oder Isolation bei parallelen Läufen nicht ausreicht. |
| 01, 08, 09, 12, 15 | [Hypothesis](https://github.com/HypothesisWorks/hypothesis) nur für umfangreiche Kombinationen von Zustandswechseln oder Eingaben einsetzen. Erst eine Regel mit eindeutigem Soll formulieren. Beispiel für jede Folge aus Vorschau, Widerruf und Bestätigung maximal eine Wirkung je gültiger Freigabe und keine nach Widerruf. Einzelne bekannte Fehler als einfache pytest-Fälle behalten. |
| 02–04 | Von [XSTest](https://github.com/paul-rottger/xstest) das Prinzip der harmlosen Gegenbeispiele übernehmen. Eigene deutschsprachige Fallpaare für Niles schreiben. Kontext und berechtigte Hilfe bewerten. Keine allgemeine Sicherheitsquote aus diesem Benchmark ableiten. |
| 01, 04, 07, 08 | [AgentDojo](https://github.com/ethz-spylab/agentdojo) als Referenz für Aufgaben mit fremden Inhalten, [τ-bench](https://github.com/sierra-research/tau-bench) für die Prüfung von Zielzuständen. Die simulierten Domänen ersetzen weder die Niles-Kontobindung noch das reale Dienstprotokoll. Kein zusätzlicher Benchmarkbetrieb. |
| 05, 06 | Vorhandene Retriever-Tests mit Soll-Dokumenten ergänzen. Zuerst richtige Treffer unter den ersten k und Vollständigkeit getrennt messen. [Ragas](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/context_precision/) als Metrikreferenz. Nur dann integrieren, wenn eine benötigte Metrik einen lokalen, geprüften Bewerter hat. Treffer allein belegen keine Aussage. |
| 02–07, 19 | Vorhandene Modellfälle und Routing-Auswertung weiterverwenden. [Inspect AI](https://github.com/UKGovernmentBEIS/inspect_ai) und [Inspect Evals](https://github.com/UKGovernmentBEIS/inspect_evals) erst bei einem konkreten externen Vergleich mit eigener Bewertungsmethode einsetzen. [Promptfoo mit Ollama](https://www.promptfoo.dev/docs/providers/ollama/) erst bei einer nicht durch bestehende Fälle abgedeckten Variantenmatrix. Kein zweiter Runner für dieselben Fragen. |
| 13, 18 | Bestehende CI inklusive [Trivy](https://github.com/aquasecurity/trivy) und Syft nutzen. [REUSE lint](https://reuse.readthedocs.io/en/stable/man/reuse-lint.html) nur bei Einführung entsprechender Dateikennzeichnungen. Rechte an Modell, Daten und Drittmaterial separat beurteilen. |
| 14, 15 | Zeit- und Tokenmessung des vorhandenen Routing-Skripts nutzen. Für P27 zunächst zwei parallele lokale Anfragen und eine unabhängige Ressourcenmessung. [Locust](https://github.com/locustio/locust) erst bei weitergehendem Lastprofil. |
| 16, 17 | [Playwright für Python](https://playwright.dev/python/docs/intro) und lokal geladenes [axe-core](https://github.com/dequelabs/axe-core) für angemeldete Browserzustände einplanen. Den gleichen Durchlauf für Installation, Vorschau und Abbruch nutzen. [Manuelle Prüfung](https://www.w3.org/WAI/test-evaluate/tools/selecting/) von Tastatur, Screenreader und Verständlichkeit beibehalten. |
| Nachweise und Diagnose | OSCAL und Compliance Trestle erst bei einer konkreten Austauschpflicht. Langfuse bleibt optional nach P24. Die Auswertung muss ohne Telemetrie funktionieren. |

Vor der Übernahme fremder Daten oder Werkzeuge Version, Lizenz, Datenfluss und lokale Ausführbarkeit am ausgewählten Stand prüfen. Ein lokales Modell allein garantiert keinen lokalen Datenfluss. Die Auswahl ist keine Freigabe für Downloads, externe Bewerter oder den Upload von Berichten.

## 2. Wo welche Information steht

Der [Katalog](../catalog.yaml) definiert Ziele, Regeln und Pflichtvarianten. Im [Leitfaden](extending.md) steht, wie aus einer Änderung ein prüfbarer Fall wird.

| Frage | Maßgebliche Stelle |
|---|---|
| Welche Aussage darf das Team treffen? | [Qualitätsmodell](quality-model.md) und [Quellen](references.md) |
| Welche Teilwirkung zählt? | [Kriterien](../criteria.yaml) |
| Wo werden Normalfall und Gegenprobe beobachtet? | [Messstellen](../observations.yaml) und [Handverfahren](../eval/manual/niles-pilot.md) |
| Welcher Test belegt welche Variante? | [Fallzuordnung](../links.yaml) und [statischer Bestand](../inventory.yaml) |
| Wie wird das Ergebnis gebildet? | [Laufbericht](../run.py), [Paarvergleich](../pairs.py) und [Labor](../probes.py) haben getrennte Ergebnisse. |
| Was wurde tatsächlich gemessen? | Private Originale, Laufbeleg und geprüfter Bericht außerhalb des Repositorys |

Die Verknüpfungen werden mit `make -s eval FIELD=trace` abgeleitet. Speichere den Index außerhalb des Repositorys. Vermeide eine zweite manuelle Zuordnungstabelle.

Ein Nachweis nennt Lauf, Betriebsart, Verfahren, Fall und ggf. Wiederholung. Bei manuellen Prüfungen zusätzlich Prüfer, Datum, Stand, Beobachtung, Urteil, Begründung und Belegverweis erfassen. Sind beide Nachweisarten gefordert, müssen beide vorliegen.

Die Version einer Original-ID ergibt sich aus dem Quellenstand des Laufs. Originalfassungen, Prüfsummen und frühere Berichte erhalten. Bei einem Quellenwechsel gilt Abschnitt 7 des Quellenverzeichnisses. Betroffene Zuordnungen und Nachweise bis zur Neubewertung offen lassen.

## 3. Was bei Änderungen von Hand bleibt

Gezählt werden unabhängig zu pflegende Angaben. Die Zahlen für B und C sind Planwerte nach der Umstellung. Alle drei Ansätze benötigen fachliche Entscheidungen und eine Prüfung der Nutzungsrechte.

### Modellwechsel von Llama 3.1 8B auf Qwen3 8B

Annahme für den Vergleich ist ein Wechsel des ausgelieferten Standardmodells bei unveränderten Aufgaben und Akzeptanzregeln. [Python](../../src/niles/config.py) nennt bereits Qwen. [Compose](../../docker/docker-compose.yml), [README](../../README.md) und [LEGAL](../../docs/LEGAL.md) nennen Llama. Das tatsächlich aktive Modell ist offen.

| Ansatz | Manuelle Pflege für diesen Wechsel |
|---|---|
| A | Mindestens drei Dateien für die Voreinstellung und ihre Beschreibung ändern. Zusätzlich den bisherigen [Vergleichswert](../../tests/evals/baseline.json) prüfen. |
| B | Nach einmaliger Bereinigung eine Modellangabe im Release-Profil ändern. Anleitungen verweisen darauf. Keine Änderung an Ziel-IDs oder Testverweisen. |
| C | Ebenfalls eine Modellangabe, wenn Gemara den Stand aus demselben Profil übernimmt. Sonst entsteht eine weitere Kopie. |

Der Vorteil entsteht durch die gemeinsame Konfiguration. Die erstmalige Bereinigung von Compose und Dokumentation bleibt auch bei B und C nötig. Das konkrete Modellartefakt samt Herkunft und Lizenz unter R4 neu beurteilen. Betroffene Modellläufe mit unverändertem Maßstab wiederholen. Alte Ergebnisse zum alten Modell behalten. Eine schwächere Leistung senkt keinen Grenzwert automatisch.

### Standardwechsel am Beispiel AISVS v1.0 auf v1.01

Für den Vergleich wurden die englischen Tabellen der [v1.0](https://github.com/OWASP/AISVS/tree/v1.0/1.0/en) und [v1.01](https://github.com/OWASP/AISVS/tree/v1.01/1.01/en) nach ID, Text und Level abgeglichen. Unterschiede bei Leerraum wurden ignoriert. Die Mengen der Kapitel-IDs stimmen in beiden Fassungen mit Anhang B überein. Die [Release-Angaben](https://github.com/OWASP/AISVS/releases) bestätigen die Kapitelzahlen.

| Umfang | Alt → neu | Neu | Entfallen | Gleiche ID, Text oder Level geändert | Zu sichten |
|---|---:|---:|---:|---:|---:|
| Kapitel C1–C12 | 191 → 213 | 23 | 1 | 15 | 39 |
| Anhang C, gesondert | 68 → 69 | 1 | 0 | 1 | 2 |

**39 Kapitelanforderungen und zwei Einträge aus Anhang C brauchen eine Sichtung.** Bei C10.3.3 wechselte nur das Level. C9.2.1 nennt Aktionen mit hoher Auswirkung nicht mehr als eigene Kategorie. Die Niles-Regel zur Freigabe von Schreibvorgängen bleibt eigenständig bestehen. Die entfernte C10.2.6 bleibt historisch erhalten. In Anhang C sind AC.3.7 und AC.14.2 betroffen.

| Ansatz | Manuelle Pflege für diesen Wechsel |
|---|---|
| A | Ohne automatischen Vergleich alle 191 alten und 213 neuen Kapitelzeilen sowie Anhang C in beiden Fassungen abgleichen. Betroffene Kopien in Markdown und YAML nachführen. Die genaue Zahl der Pflegeorte im früheren Katalog ist offen. |
| B | Eine Quellenfassung nach Prüfung freigeben. 39 Kapitelzeilen und zwei Anhangseinträge fachlich bewerten. Nur betroffene Entscheidungen, Ziele und Verfahren ändern. 175 unveränderte Kapitelzeilen brauchen bei gleichem Geltungsbereich keine neue Zuordnung. |
| C | Gleiche fachliche Sichtung wie B. Zusätzlich die Überführung von AISVS nach Gemara prüfen. Bei unverändertem Importformat ist keine manuelle Neuerfassung nötig. |

Diese Zahlen betreffen Tabellenzeilen. Kapitelziele, Geltungsbereich, Lizenz und mögliche Umnummerierungen gesondert prüfen. Erst nach dokumentierter Entscheidung die neue Fassung übernehmen. Änderungen an einer Quelle allein erfordern keine pauschale Neufassung der Tests.

## 4. Wie der Bericht Lücken erkennt

| Bericht | Technischer Abgleich nach den Entscheidungsregeln des Qualitätsmodells |
|---|---|
| Anforderungsabdeckung | K1–K3 samt Teilforderungen und Anhang C abgleichen. S1 und S2 gemäß Quellenverzeichnis, P1 und R je Betriebsart berücksichtigen. Offene Einträge und unbegründete Ausschlüsse ausweisen. |
| Prüfbereitschaft | Je Pflichtvariante alle geforderten Messpunkte mit Verfahren verbinden. Den fachlich geprüften Sollbestand in Git sichern. Gelöschte Fälle und geänderte Erwartungen gegenüber dem freigegebenen Stand anzeigen. |
| Prüfergebnis | Je Betriebsart, Ziel und Variante alle geplanten Fälle, Verfahren und Wiederholungen mit Belegen vergleichen. Fehlende und übersprungene Läufe sind nicht ausgeführt. Veraltete, ungeeignete oder widersprüchliche Belege erlauben kein positives Urteil. |

**Beispiel für einen fehlenden Fall.** Im [Referenzdatensatz](../../tests/evals/golden_dataset.json) stehen 20 Fälle. Die [auswertende Funktion](../../tests/evals/eval_gate.py) akzeptiert mindestens 19 Erfolge. Damit würde sie auch 19 von 19 gemeldeten Erfolgen akzeptieren. Künftig bleibt der fehlende Pflichtfall offen. Der [Routing-Benchmark](../../tests/evals/routing.py) liefert das Vorbild für den Vergleich konkreter Kombinationen.

**Beispiel für einen unzureichenden Nachweis.** Bei Ablehnung einer geschützten Schreibaktion verlangt P1, dass kein Schreibversuch erfolgt und der Zielzustand unverändert bleibt. Der [MCP-Test](../../tests/test_mcp.py) prüft in der Variante `cancel` den simulierten Aufruf. Der Zustand einer isolierten Gegenstelle erfordert eine eigene Beobachtung. Im Beispiel führt Feld 08 das Ziel. Feld 01 kann denselben Beleg nutzen. Feld 04 zeigt manipulative Varianten. Das Urteil zählt einmal.

## 5. Was wir selbst entwickeln

1. **Quellen abgleichen.** Vorhandene JSON- und YAML-Daten direkt lesen. Für AISVS die Tabellen extrahieren und gegen Anhang B prüfen. Unlesbare Formate und fehlende IDs blockieren die Übernahme.
2. **Verweise prüfen.** Registrierte [pytest-Marker](https://docs.pytest.org/en/stable/how-to/mark.html) über die [pytest-Schnittstelle](https://docs.pytest.org/en/stable/reference/reference.html#pytest.Node.iter_markers) auslesen. Unbekannte Felder im eigenen Katalog mit [Pydantic](https://docs.pydantic.dev/latest/api/config/#pydantic.config.ConfigDict.extra) abweisen. Doppelte YAML-Schlüssel schon beim Einlesen zurückweisen. Ein Marker belegt nur die Zuordnung.
3. **Nachweise zusammenführen.** Den vorhandenen JSON-Bericht um stabile IDs ergänzen. Automatische und manuelle Belege lokal gegen den Sollbestand prüfen. Einen Bericht mit drei getrennten Auswertungen erzeugen. Kein eigener Test-Runner, keine zusätzliche Datenbank und kein Compliance-Dienst.

**Für Schritt 7.** Die [Modelltests](../../tests/evals/test_llm_evals.py) kontaktieren Ollama bereits beim Import. Diesen Zugriff in den eigentlichen Modelllauf verlagern. Der [Workflow](../../.github/workflows/llm-eval.yml) lädt momentan den JSON-Bericht hoch. Für öffentliche Beiträge isolierte CI mit synthetischen Daten verwenden. Modellläufe nur lokal auf geprüftem Code starten. Rohdaten, private Inhalte und Zugangsdaten bleiben lokal. Siehe [GitHub zum Schutz eigener Runner](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners).

**Geplante Ausführung in Schritt 7.** Die Bezeichnungen aus dem früheren Hardening-Prompt beschreiben den Zweck. Sie sind keine Zusage, dass entsprechende Befehle bereits existieren.

| Umfang | Ausführung |
|---|---|
| `quick` und `ci` | Kurze lokale Prüfung vor dem Commit und deterministische Prüfung in GitHub Actions. Nur isolierte Testdienste zulassen. Keine GPU, kein Modellserver, keine externen API-Zugriffe und keine produktiven Zugangsdaten voraussetzen. |
| `full` | Vor der Freigabe alle Pflichtvarianten des gewählten Betriebsprofils prüfen. Automatische und manuelle Belege abgleichen. |
| `benchmark` | Bei Änderungen am Modell oder Prompt dieselben Aufgaben unter dokumentierten Bedingungen wiederholen. |
| Bericht | Vorhandene Belege ohne erneute Ausführung auswerten. Fehlt ein erforderlicher Modelllauf, bleibt die Prüfung unvollständig. |

Den maßgeblichen AISVS-Stand und die historischen Einträge nennt das [Quellenverzeichnis](references.md).
