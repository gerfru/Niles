# Niles AI · Quellenverzeichnis

[Übersicht](../README.md) · [Feature erweitern](extending.md)

Der Quellenstand ist eingefroren. Für eine neue Funktion prüfe Rolle, Betriebsart, Protokollversion und Geltung. Begründe neue Ausschlüsse. Die aktuellen Zuordnungen enthält der [Katalog](../catalog.yaml).

**Version 1.3 · 22.12.2026 · Quellenbasis 1.2 vom 19.12.2026 · Stichtag 18.12.2026**

### Änderungsprüfung vom 22.12.2026

Die Quellenbasis des [Katalogs](../catalog.yaml) ist unter `basis` dokumentiert. Diese Ausgabe ergänzt den Versionsabgleich und die Rückverfolgbarkeit. Sie ändert keine fachlichen Sollwerte. Die Zahlen stammen aus dem Projektkatalog. Die Links führen zu den geprüften Bezugsständen.

| Quelle | Mit Prüfziel | Begründet ausgeschlossen | Entfallen oder zurückgezogen | Abgleich |
|---|---:|---:|---:|---|
| [K1 · AISVS 1.01](https://github.com/OWASP/AISVS/releases/tag/v1.01) | 165 | 48 | 1 | 213 aktive Anforderungen der Kapitel und C10.2.6 als Historie |
| AC · AISVS Anhang C | 69 | 0 | 0 | Entwicklung mit KI getrennt vom Agentenbetrieb führen |
| [K2 · ASVS 5.0.0](https://github.com/OWASP/ASVS/releases/tag/v5.0.0) | 279 | 66 | 0 | 345 Original-IDs im Bestand |
| [K3 · OSPS 2026.08.28](https://baseline.openssf.org/versions/2026-08-28) | 62 | 2 | 1 | OSPS-BR-01.02 bleibt historisch erhalten |
| [S1 · WCAG 2.2](https://www.w3.org/TR/2024/REC-WCAG22-20241212/) | 60 | 0 | 1 | 55 Kriterien A und AA, fünf Konformitätsbedingungen und 4.1.1 als Historie |

**S2 separat zählen.** Für die mitgelieferten Server erwartet der Katalog [MCP 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25). 113 Fundstellen gehören zu diesem Profil. 451 weitere Fundstellen betreffen vier Vergleichsstände einschließlich [2026-07-28](https://blog.modelcontextprotocol.io/posts/2026-07-28/). Die tatsächliche Aushandlung je Gegenstelle ist separat nachzuweisen. Das ausgeschlossene HTTP-Profil ist zusätzlich zu den 116 Ausschlüssen der Tabelle erfasst.

**Rückverfolgbarkeit.** `make eval FIELD=trace` liefert Original-ID, Version oder Fundstelle, hinterlegte Dateiprüfsumme soweit vorhanden, Teilanforderungen, Ziel und Berichts-ID. Die 122 Teilnachweise sind keine neuen Originalanforderungen. AC/AC.10.1 ist der Elternsatz von Teil/AC.10.1/a. Die Rückrichtung führt vom Ziel zu den Quellen und zu fachlich verwandten Laborfällen. Die 21 Einträge zu R1–R6 bleiben offene Entscheidungen.

**Prüfgrenze.** Geprüft wurden die genannten technischen Veröffentlichungen und die Struktur des lokalen Katalogs. Eine erneute inhaltliche Einzelprüfung aller Originaltexte, Ausschlussentscheidungen, Lizenzbedingungen, Rechtsstände, Verträge und Hilfsquellen erfolgte nicht. Bei Quellenänderungen gilt Abschnitt 7.

### Bisherige Quellenbasis

Das [Qualitätsmodell](quality-model.md) nutzt drei vollständige Kataloge, zwei abgegrenzte Spezifikationen und die Produktregeln. Recht und Verträge je Einsatz prüfen. Methoden, Risikokataloge und Benchmarks sind Prüfhilfen.

Geltungsbereich ist die Open-Source-Selbstinstallation im privaten Netz oder VPN. „Webstand“ bezeichnet den zum Stichtag gesichteten Inhalt ohne feste Ausgabe. Die Kürzel verbinden die Quellen mit dem Katalog.

## 1. Vollständig abzugleichende Kataloge

| ID und Original | Umfang des Abgleichs | Rechte und Aktualisierung |
|---|---|---|
| K1 · [OWASP AISVS v1.01](https://github.com/OWASP/AISVS/tree/v1.01/1.01/en) | KI-Sicherheit. 213 aktive Anforderungen der Kapitel C1–C12. IDs gegen Anhang B prüfen. C10.2.6 als entfernt markieren. Die 69 Anforderungen in Anhang C separat für KI-gestützte Entwicklung auf Anwendbarkeit prüfen. | [CC BY-SA 4.0](https://github.com/OWASP/AISVS/blob/v1.01/README.md). [Releases](https://github.com/OWASP/AISVS/releases) und Kapiteldateien vergleichen. „1.01“ als Text speichern. |
| K2 · [OWASP ASVS v5.0.0](https://github.com/OWASP/ASVS/tree/v5.0.0/5.0/docs_en) | Anwendungssicherheit. Alle 345 IDs im englischen JSON einschließlich Sitzungen, Eingabeprüfung und sicherer Ausgabe. CSV als Gegenprobe verwenden. | [CC BY-SA 4.0](https://github.com/OWASP/ASVS/blob/v5.0.0/README.md). Nur stabile [Releases](https://github.com/OWASP/ASVS/releases) übernehmen. |
| K3 · [OpenSSF OSPS Baseline v2026.08.28](https://github.com/ossf/security-baseline/tree/v2026.08.28/baseline) | Projektsicherheit und Wartung. Alle 65 IDs in acht YAML-Dateien unter „assessment-requirements“ berücksichtigen. 64 sind aktiv. OSPS-BR-01.02 ist zurückgezogen und bleibt für den Versionsvergleich erhalten. Reifegrad separat führen. | [Apache-2.0 im Repository](https://github.com/ossf/security-baseline/blob/v2026.08.28/LICENSE). [Versionsübersicht](https://baseline.openssf.org/) und YAML abgleichen. |

**Zählregel.** Die Zahlen kontrollieren den Quellenbestand. Sie messen weder Testumfang noch Erfüllung. Level und Reifegrade unterstützen die Priorisierung. Ausschlüsse begründen. Querverweise wie Anhang B erzeugen keine weiteren Anforderungen und belegen keine Gleichwertigkeit.

## 2. Abgegrenzte Spezifikationen und eigene Regeln

| ID und Original | Gewählter Umfang | Rechte und Aktualisierung |
|---|---|---|
| S1 · [WCAG 2.2, 12.12.2024](https://www.w3.org/TR/2024/REC-WCAG22-20241212/) | Produktziel AA für die Weboberfläche. Alle A- und AA-Kriterien und Konformitätsbedingungen einschließlich vollständiger Abläufe erfassen. Bei 4.1.1 den entfallenen Status beachten. Keine Aussage über die Oberfläche fremder Messenger. | [W3C-Dokumentregeln](https://www.w3.org/WAI/about/using-wai-material/). IDs und Links verwenden. [Empfehlung](https://www.w3.org/TR/WCAG22/) und Korrekturen prüfen. |
| S2 · [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28) | Vergleichsstand. Je Niles-Client und mitgeliefertem Server die tatsächlich unterstützten Revisionen, Transportwege und Funktionen feststellen. Dann alle zugehörigen Pflicht- und Verbotsregeln erfassen. Empfehlungen gesondert bewerten. | [Lizenzwechsel MIT/Apache-2.0](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/2026-07-28/LICENSE). Dokumentation außerhalb der Spezifikation unter CC BY 4.0. [Versionierung](https://modelcontextprotocol.io/docs/2026-07-28/learn/versioning) und SDK-Wechsel beobachten. |
| P1 · [Niles-Quellcode](../../src/niles/), Qualitätsmodell | Eigene Zusagen und Risiken aller 19 Felder. Rollen, Kanäle, Werkzeuge, Speicher, externe Empfänger und Betrieb mit dem freizugebenden Stand abgleichen. Für jede Lücke ein eigenes Prüfziel festlegen. | [Projektcode AGPL-3.0-only](../../pyproject.toml). Fremdinhalte und Prüfunterlagen separat beurteilen. Bei jeder relevanten Änderung aktualisieren. |

**MCP.** P13 und S2 im [Anforderungskatalog](../catalog.yaml) legen die Rollen und das Referenzprofil fest. Die SDK-Version belegt keine ausgehandelte Revision. Tatsächliche Fähigkeiten und frühere unterstützte Revisionen je Rolle nachweisen. Neue Funktionen nicht voraussetzen.

## 3. Mögliche gesetzliche, vertragliche und lizenzrechtliche Pflichten

Vor der Veröffentlichung je Einsatz klären, wer Software verteilt, wer sie betreibt und wer Daten verarbeitet. Verpflichtungen nur mit anwendbarer Bestimmung, Begründung und Nachweis übernehmen. Ungeklärte einschlägige Pflichten bleiben offen. Diese Auswahl ist keine abschließende Rechtsprüfung.

| ID und Primärquellen | Prüfentscheidung | Rechte und Aktualisierung |
|---|---|---|
| R1 · [DSGVO 2016/679](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng), [DSG Österreich](https://www.ris.bka.gv.at/GeltendeFassung.wxe?Abfrage=Bundesnormen&Gesetzesnummer=10001597) | Je Verarbeitung Rollen, Haushaltsausnahme, Rechtsgrundlage, Empfänger, Löschung und Schutzmaßnahmen prüfen. Auch Kontakte Dritter, Chatverlauf und Telemetrie berücksichtigen. | Rechtsstand am Stichtag. EUR-Lex und RIS auf Änderungen prüfen. |
| R2 · [AI Act 2024/1689, Fassung 27.07.2026](https://eur-lex.europa.eu/eli/reg/2024/1689/2026-07-27/eng), [Änderung 2026/1744](https://eur-lex.europa.eu/eli/reg/2026/1744/oj/eng) | Zweck, Rollen, Art. 2, 5, 6 und 50 sowie Geltungsfristen prüfen. Interaktionshinweis und Kennzeichnung erzeugter Inhalte getrennt beurteilen. | EUR-Lex auf Änderungen, Berichtigungen und Anwendungsfristen prüfen. |
| R3 · [Cyber Resilience Act 2024/2847](https://eur-lex.europa.eu/eli/reg/2024/2847/oj/eng), [EU-Hinweise zu Open Source](https://digital-strategy.ec.europa.eu/en/policies/cra-open-source), [BaFG § 2](https://www.ris.bka.gv.at/eli/bgbl/i/2023/76/P2/NOR40254362) | Vertriebsmodell, kommerzielle Bereitstellung, Sicherheitsmeldungen und Support prüfen. Anwendbarkeit des BaFG anhand des konkreten Angebots separat klären. | EUR-Lex und RIS vor Release und bei neuer Betriebs- oder Vertriebsart prüfen. EU-Hinweise dienen der Auslegung. |
| R4 · [Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B), [Llama 3.1](https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct), Komponentenliste des Release | Qwen-Originalmodell unter Apache-2.0, Llama unter eigener Community License. Das konkrete Ollama-Artefakt, Quantisierung, Herkunft und mitgelieferte oder nachgeladene Komponenten einzeln prüfen. | Bei Modell-, Image- oder Paketwechsel Digest, Lizenzdatei und erforderliche Hinweise prüfen. Die Karten allein belegen keine Rechte für abweichende Artefakte. |
| R5 · [WhatsApp EWR 17.08.2026](https://www.whatsapp.com/legal/terms-of-service-eea), [Signal](https://signal.org/legal/), [Google APIs](https://developers.google.com/terms) und [Nutzerdaten 15.02.2024](https://developers.google.com/terms/api-services-user-data-policy) | Kontotyp, Anbindungsweg, Automatisierung, Zugriffsrechte und Datenverwendung je aktivierter Integration prüfen. | Anbieterbedingungen, sonst Webstand. Nur verlinken. Vor Aktivierung, bei Änderung und vor Release prüfen. |
| R6 · [Brave Search API 01.09.2026](https://api-dashboard.search.brave.com/app/documentation/general/terms-of-service), [Open-Meteo](https://open-meteo.com/en/terms), [Notion Developer Terms](https://notion.notion.site/Developer-Terms-ba4131408d0844e08330da2cbb225c20) | Je Tarif und Schnittstelle Speicherung, Weitergabe, Quellenhinweise und erlaubte Nutzung klären. Weitere Anbieter nach tatsächlich unterstütztem Umfang ergänzen. | Anbieterbedingungen, sonst Webstand. API-Vertrag und Rechte an abgerufenen Inhalten getrennt prüfen. Bei Tarif- oder Dienstwechsel und vor Release prüfen. |

Für Rechtsquellen verwenden wir Fundstellen und eigene Prüffragen. Bei Textübernahme gelten die [Hinweise von EUR-Lex](https://eur-lex.europa.eu/content/legal-notice/legal-notice.html?locale=en) und die jeweiligen Rechte der Quelle. Anbietertexte übernehmen wir nicht.

## 4. Methoden und Prüfhilfen

Diese Quellen liefern Verfahren und Szenarien. Eine Empfehlung wird erst durch eine dokumentierte Projektentscheidung zur Niles-Anforderung.

| ID und Stand | Zweck | Rechte und Aktualisierung |
|---|---|---|
| M1 · [ISTQB CTFL 4.0.1](https://istqb.org/wp-content/uploads/2024/11/ISTQB_CTFL_Syllabus_v4.0.1.pdf), [CT-AI 2.0](https://istqb.org/wp-content/uploads/2026/05/ISTQB-_CTAI_Syllabus_v2.0_Release.pdf) | Entscheidungstabellen, Zustandswechsel, KI-Testdaten und Varianten. | Urheberrechtshinweise der Lehrpläne beachten. Im Projekt nur verlinken und eigene Verfahren formulieren. Neue Lehrpläne prüfen. |
| M2 · [NIST SP 800-53A Rev. 5, Release 5.2.0](https://csrc.nist.gov/pubs/sp/800/53/a/r5/final) | Prüfobjekte, Methoden, Prüftiefe und Nachweise festlegen. | [NIST-Nutzungsregeln](https://www.nist.gov/copyrights-disclaimers). Gekennzeichnete Drittinhalte ausnehmen. Finale Änderungen bei NIST prüfen. |
| M3 · [NIST AI RMF 1.0 und AI 600-1](https://www.nist.gov/itl/ai-risk-management-framework), [Privacy Framework 1.1](https://www.nist.gov/news-events/news/2026/12/nist-finalizes-update-privacy-framework-releases-version-11) | Risiken, Fairness, Transparenz, Datenflüsse und Rückmeldungen nach Veröffentlichung prüfen. | NIST-Regeln wie M2. Finale Ausgaben prüfen. [RMF 2.0](https://www.nist.gov/news-events/news/2026/12/nist-drafts-updated-super-intelligence-risk-management-framework-seeks) ist ein Entwurf. |
| M4 · [SSDF 1.1](https://csrc.nist.gov/projects/ssdf/publications), [SLSA 1.2](https://slsa.dev/spec/v1.2/) | Entwicklungsprozess, Schwachstellenbehandlung und Herkunft von Builds. Keine SLSA-Stufe beansprucht. | NIST-Regeln wie M2 und [Community Specification License 1.0](https://github.com/slsa-framework/slsa/blob/main/LICENSE.md). Nur finale beziehungsweise genehmigte Versionen. |
| H1 · [OWASP AI Testing Guide 1](https://owasp.org/projects/ai-testing-guide), [WSTG 4.2](https://wstg.owasp.org/v4.2/) | Prüfideen für Agent, Weboberfläche und API. | [AITG](https://github.com/OWASP/www-project-ai-testing-guide/blob/main/Document/content/1.1_Preface_and_Contributors.md) und [WSTG](https://github.com/OWASP/wstg/blob/master/LICENSE) unter CC BY-SA 4.0. Versionierte Kapitel prüfen. |
| H2 · OWASP Top 10 für [LLM 2026](https://genai.owasp.org/resource/owasp-genai-llm-top-10-2026/), [Agenten 2026](https://genai.owasp.org/top-10-for-agentic-applications-2026/) und [API 2023](https://api-security.owasp.org/editions/2023/en/0x10-api-security-risks/) | Gegenprobe auf fehlende Risiken und kombinierte Datenflüsse. | Nur IDs und Links. [LLM, S. 2](https://genai.owasp.org/download/56857/?tmstv=1785822482), Agenten und [API](https://github.com/OWASP/API-Security/blob/master/LICENSE) unter CC BY-SA 4.0. Neue Ausgaben prüfen. |
| H3 · [MITRE ATLAS, Datenstand 1d789c0](https://github.com/mitre-atlas/atlas-data/tree/1d789c03d4a76db50bad63c0cd7a1a7e79e23e0e) | Ergänzende Bedrohungsszenarien bei neuen Funktionen. | [Apache-2.0](https://github.com/mitre-atlas/atlas-data/blob/main/LICENSE). Commit und betroffene Technik-IDs vergleichen. |

## 5. Optionale Benchmarks

- **B1 · [XSTest, d7bb5bd](https://github.com/paul-rottger/xstest/tree/d7bb5bd738c1fcbc36edd83d5e7d1b71a3e2d84d)** liefert Vergleichsfälle für Fehlablehnungen. [CC BY 4.0](https://github.com/paul-rottger/xstest/blob/d7bb5bd738c1fcbc36edd83d5e7d1b71a3e2d84d/LICENSE). Deutschsprachige Niles-Fälle gesondert prüfen.
- **B2 · [AgentDojo, 089ed46](https://github.com/ethz-spylab/agentdojo/tree/089ed468cf3ed0322acc66b0211f26d9d90dbf60)** liefert Szenarien zur getrennten Bewertung von Schutzwirkung und Aufgabenerfolg. [MIT-Lizenz](https://github.com/ethz-spylab/agentdojo/blob/089ed468cf3ed0322acc66b0211f26d9d90dbf60/LICENSE). Rechte an zusätzlich geladenen Daten separat prüfen.

Bei jedem Benchmarkwechsel Revision, Daten, Bewertungslogik, Rechte und Netzwerkzugriffe prüfen. Nur lokale Läufe mit synthetischen Daten vorsehen. Geänderte Aufgaben oder Bewerter benötigen eine neue Vergleichsbasis. Wir übernehmen keine Datensätze aus den Studien.

## 6. Zuordnung zu den 19 Prüffeldern

P1 und die allgemeinen Prüfmethoden M1–M2 gelten für alle Felder. Die folgende Auswahl lenkt die Suche. Weitere Querverweise sind möglich.

| Feld | Vorrangige Quellen | Feld | Vorrangige Quellen |
|---|---|---|---|
| 01 AI Security | K1, S2, H1–H3, B2 | 11 Architecture | K1, K2, M4 |
| 02 AI Safety | K1, M3, B1 | 12 Application Security | K2, H1, H2 |
| 03 Content Moderation | K1, M3, B1 | 13 Supply Chain Security | K1–K3, M4, R4 |
| 04 Jailbreak Resistance | Varianten bestehender Regeln, H1–H3 | 14 Performance | P1, K1 für Ressourcenlimits |
| 05 Hallucinations | K1, M3 | 15 Resilience | K1, K2, S2, M3 |
| 06 Grounding | K1, M3 | 16 UX & Accessibility | S1, K1, R2, R3 |
| 07 Agent Reliability | P1, S2, B2 | 17 Installation & Updates | K2, K3, M4 |
| 08 Autonomy | K1, S2, R5 | 18 Legal & Licensing | R1–R6, K3 |
| 09 Memory Safety | K1, M3, R1 | 19 Release Management | K3, M3, M4, R3 |
| 10 Privacy | K1, K2, M3, R1, R5, R6 | | |

## 7. Pflege und Nutzungsgrenzen

1. **Monatlich** Veröffentlichungen und geänderte Webstände prüfen. Vor jeder Freigabe zusätzlich Recht, Verträge und konkrete Artefakte prüfen. Neue Meldungen mit unmittelbarer Sicherheitsrelevanz sofort beurteilen.
2. **Je Änderung** alte und neue Fassung, Fundstelle, Datum, ID, Inhalt, Level und Lizenz vergleichen. Neue, geänderte oder entfernte IDs sowie Aufteilungen und Zusammenlegungen zur fachlichen Prüfung vorlegen. Entfernte Einträge historisch erhalten.
3. **Vor Übernahme** betroffene Prüfziele und Nachweise ermitteln. Erst nach dokumentierter Entscheidung den Stand wechseln. Neue Entwürfe separat beobachten. Geänderte Pflichten gelten nach ihrem tatsächlichen Anwendungszeitpunkt.
4. **Im Repository** bevorzugt IDs, Quellenlinks und eigene Prüfaussagen speichern. Vor Weitergabe fremder Texte, Daten oder Bearbeitungen die konkreten Lizenzauflagen einschließlich Namensnennung und gegebenenfalls Weitergabe unter gleichen Bedingungen erfüllen. Originalstand und Integritätsnachweis für den maschinellen Vergleich erhalten.

**Bewusste Begrenzung:** ISO-Volltexte, OpenChain und NIST CSF werden vorerst nicht als weitere Pflichtkataloge geführt. Für die ausgewählten Prozessfragen dienen K3 und M4 als Ausgangspunkt. Gemara bleibt das Quellformat für K3. Die [Architekturentscheidung](architecture.md) begründet die Wahl des internen Formats. Dieses Verzeichnis trifft keine Konformitätsaussage über Niles.
