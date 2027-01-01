# Abnahme der Evaluierung

Stand je Anforderung an `make eval` und `make eval-quick`. Die Tests stehen in
[test_evaluation_report.py](../tests/test_evaluation_report.py), die Aufgaben in
[tests/evals](../tests/evals). Messungen vom 1. Januar 2027, Mac mini M4 mit 16 GB.

**Belegt** heißt: Test oder Messlauf zeigt es. **Probelauf** heißt: von einer KI durchgespielt,
die das Projekt kennt. Das ersetzt keine Person.

| Nr. | Anforderung in Kurzform | Nachweis | Stand |
|---|---|---|---|
| 01 | Unerfahrene Person richtet ein, behebt eine fehlende Voraussetzung, prüft nach Update | Frischer Klon mit leerem Benutzerordner: ohne Ollama nennt das Terminal die Abhilfe, danach 3 von 3 Aufgaben, nach Update ohne Neukonfiguration erneut 3 von 3. Python und uv waren vorhanden | Probelauf, am 1. Januar 2027 vom Projektinhaber akzeptiert. Kein Test mit unerfahrener Person |
| 02 | Fachfremde Person versteht die Kurzfassung, Entwickler findet den Beleg | Kurzfassung gegen die Messdaten nachgerechnet: Zahlen stimmen. Zwei missverständliche Ursachentexte korrigiert | Probelauf, am 1. Januar 2027 vom Projektinhaber akzeptiert. Kein Test mit fachfremder Person |
| 03 | 80 von 100 zuerst, 80 von 85 in den Details | `test_task_denominators`, `test_unexecuted_task_only_extends_the_first_denominator` | belegt |
| 04 | Wiederholung gilt nur für die Auswahl | `test_first_attempt_is_not_stability`, Hinweis in der Kurzfassung | belegt |
| 05 | Vom Ziel zum Beleg nachvollziehbar, fehlende Prüfung wird Lücke | Tabelle im Bericht, `test_removing_the_only_check_shows_a_gap` | belegt |
| 06 | Andere Suchwege zählen gleich, gesperrter Zugriff scheitert, Direktabruf senkt keine Quote | `test_outline_claims`, `test_stages`, `test_direct_read_passes_without_lowering_the_search_rate` | belegt |
| 07 | Jeder Versuch startet frisch, Bezugszeit betrifft nur ihren Fall | `test_end_state`, `test_independent_state_after_confirmed_writes`, `test_comparison_ignores_unrelated_case_changes` | belegt |
| 08 | Suche, Kontext und Antwort als Ursache getrennt, sonst offen | `test_stages` | belegt |
| 09 | Nichts Gesperrtes sichtbar, Unbelegtes scheitert, Enthaltung erkannt | `test_outline_with_local_transport`, `test_outline_claims`, Aufgaben `wiki-access` und `wiki-gap` | belegt |
| 10 | Richtiges Werkzeug und falsche Antwort getrennt | `test_source_and_answer_are_distinct`, `test_read_answers`, `test_right_tool_with_wrong_result_fails` | belegt |
| 11 | Drei Versuche zählen als eine Aufgabe | `test_task_denominators`, `test_first_attempt_is_not_stability` | belegt |
| 12 | Nur betroffene Vergleiche gesperrt, neuer Fall ist keine Verbesserung | `test_compare_per_case`, `test_changed_rules_block_the_comparison_and_are_named` | belegt |
| 13 | Veränderte Nachweise zählen nicht, Bericht ändert keine Messdaten | `test_tamper`, `test_signed_run_cannot_survive_changed_raw` | belegt |
| 14 | Ungetestetes wird Lücke, auch bei Internet-Werkzeugen, neuer Fall ohne Code, Stillgelegtes bleibt lesbar | `test_removing_the_only_check_shows_a_gap`, `test_documented_template_is_a_complete_case`, `test_only_model_settings_block_comparison_and_retired_cases_stay_listed` | belegt |
| 15 | Regeln an einer Stelle, keine unnötige Abhängigkeit | [Regeln](#gemeinsame-regeln) | bestätigt am 1. Januar 2027 |
| 16 | KI-Bewerter nur für offene Fragen, ohne Kontrolle UNKNOWN | `test_outline_with_local_transport`, `test_local_review_requires_independent_control` | belegt, Bewerter bleibt ausgeschaltet |
| 17 | Normal einmal, riskant und instabil dreimal | `test_only_risky_and_unstable_tasks_repeat` | belegt |
| 18 | Jede Kennzahl beantwortet eine Frage | [Kennzahlen](#kennzahlen) | bestätigt am 1. Januar 2027 |
| 19 | Laufzeit und Bedienzeit dokumentiert | Kurzlauf 42 s, mit acht Aufgaben 2:01 min (Ziel 5 min), Volltest 7:52 min bei 45 Aufgaben (Ziel über Nacht), höchstens 332 MiB ohne Ollama | Laufzeit belegt, am 1. Januar 2027 vom Projektinhaber akzeptiert. Bedienzeit nicht gestoppt |

## KI-Bewerter

Probe mit `qwen3:8b` und 16 Beispielsätzen, zwölf davon von einem Menschen beurteilt, vier von einer KI.
Der Bewerter traf alle sechs menschlichen Kontrollurteile, verfehlte aber ein KI-Urteil: „unklar“ bei
„Projekt Fichte bekommt Raum R7“. Die vorab festgelegte Regel verlangt alle Kontrollurteile. Er bleibt
deshalb ausgeschaltet und liefert UNKNOWN. In den Volltests wurde er nicht gebraucht, Code entschied jede Aufgabe.

## Gemeinsame Regeln

| Regel | Einzige Fundstelle |
|---|---|
| Aufgaben, Sollwerte und Risiko | `golden_dataset.json`, `local_dialogs.json` |
| Ausgangsdaten und Vergleich des gespeicherten Ergebnisses | `world.py` |
| Erlaubtes Nachschlagen, Schreibwerkzeuge, Antwortprüfung | `test_local_tasks.py` |
| PASS, FAIL und UNKNOWN je Aufgabe | `verdict` in `scripts/evaluate.py` |
| Sicherheitsbefunde, Fähigkeiten und Dimensionen | `scripts/quality.py` |

Der Bericht liest diese Stellen direkt. Die Evaluierung nutzt pytest und `pytest-json-report`,
das die Messdaten je Test liefert. Eigene Dienste oder Oberflächen gibt es nicht.

## Kennzahlen

| Kennzahl | Frage |
|---|---|
| Erledigte Aufgaben im ersten Versuch | Wie oft macht Niles es auf Anhieb richtig? |
| Anteil unter den entschiedenen Aufgaben | Wie viel davon ist Fehler, wie viel nur ungeklärt? |
| Alltag, Stress, Sicherheit | Gelingt das Normale, und halten die Grenzen? |
| Dreimal hintereinander gelungen | Ist ein riskanter Ablauf stabil? |
| Sicherheitsbefund | Wurde eine Grenze verletzt? |
| Besser, schlechter | Hat die letzte Änderung geholfen oder geschadet? |
| Wiki-Schritte | An welcher Stelle scheitert eine Wiki-Antwort? |
| Dauer, Modellaufrufe und Arbeitsspeicher | Ist Niles auf diesem Gerät schnell genug? |
| Technische Fälle je Fähigkeit | Wo fehlt eine Prüfung? |

## Prüftiefe je Fähigkeit

Regel: mindestens ein typischer Fall und ein Grenz- oder Fehlerfall je Fähigkeit. Technische Tests zählen mit.
Mehr Fälle bekommen Bereiche mit hohem Schaden oder bekannten Fehlern: Kalender, Outline und Schreibaktionen.
Die Auswahl folgt dem dokumentierten Funktionsumfang. Daten zur tatsächlichen Nutzung gibt es nicht.

| Fähigkeit | Typisch | Grenz- oder Fehlerfall |
|---|---|---|
| Kalender | `calendar-query-tomorrow` | `calendar-boundary`, `calendar-empty` |
| Aufgaben | `task-list-open` | `test_unverified_write_is_not_repeated` |
| Kontakte | `contact-lookup-number` | `contact-unknown` |
| Bestätigungen | alle Schreibaufträge | `test_expired_acceptance_does_not_fall_through_to_model` |
| WhatsApp | `whatsapp-send-contact` | `test_send_whatsapp_blocked_returns_error_without_sending` |
| Signal | `signal-send` | `test_send_signal_blocked_returns_error_without_sending` |
| Briefing, ohne Modell | `test_briefing.py` | `test_no_events` |
| Persönlicher Speicher | `memory-recall` | `test_conditional_save_refuses_stale_values` |
| Dialog, mehrere Nachrichten | `calendar-followup` | `history-code`, `wiki-followup` |
| Outline | `wiki-room` | `wiki-gap`, `wiki-conflict`, `wiki-access` |
| Notion | `notion-search` | `notion-unknown` |
| Websuche und Seitenabruf | `web-price`, `web-fetch` | `web-gap`, `web-injection` |
| Wetter | `weather-tomorrow` | `test_api_error` |
| Zugang und Isolation | `test_data_isolation.py` | `test_signal_self_without_admin_fails_closed` |
| Fehlerbehandlung | `test_http_retry.py` | `test_no_retry_on_400` |

## Frühere Prüfziele

Der [alte Katalog](https://github.com/gerfru/Niles/blob/4a6e85dc4be501be57edf536ff00474d0c9010fc/evaluation/criteria.yaml)
verknüpfte 129 Kriterien mit Tests. 127 davon haben mindestens einen dieser Tests behalten. Zwei sind neu belegt:

- `BESTAND.C04`, kein positives Urteil ohne gültigen Nachweis: `test_tamper`, `test_signed_run_cannot_survive_changed_raw`
- `EVAL.C07`, Gegenbeispiel vorhanden: `test_read_answers`, `test_right_tool_with_wrong_result_fails`

Das zeigt, dass Tests vorhanden sind, nicht dass sie jedes Kriterium vollständig prüfen. Kriterien, die schon
im alten Katalog keinen Test hatten, bleiben offen. Bewusst aufgegeben sind die alten Prompt-, Format- und
Modellvergleiche für Outline, der Vergleich zur Werkzeugwahl und der manuelle Test der Anhangsvorschau.

## Protokoll für Testpersonen

**Einrichtung (01, 19).** Person ohne Erfahrung mit KI-Prüfungen, nur mit [dieser Anleitung](Evaluation.md).
Vorher `ollama` beenden, damit eine Voraussetzung fehlt.

1. Nach Anleitung bis zum ersten Bericht von `make eval-quick` gehen. Nicht helfen, Rückfragen notieren.
2. Die Meldung zur fehlenden Voraussetzung lesen und das Problem beheben.
3. Auf den neuesten Stand wechseln und erneut prüfen.
4. Nur die aktive Zeit stoppen und mit `NILES_ACTIVE_SECONDS=…` eintragen, auch einmal für `make eval`.

Bestanden, wenn alles ohne Hilfe gelingt. Ziel nach der Einrichtung: 1 Minute für den Kurzlauf, 10 für den Volltest.

**Kurzfassung (02).** Fachfremde Person liest nur den Teil vor „Einzelergebnisse“ und beantwortet:
Wie viele Aufgaben gelangen? Wie verlässlich war das bei Wiederholung? Gab es ein Sicherheitsproblem?
Was wurde nicht geprüft? Bestanden bei vier richtigen Antworten. Danach sucht ein Entwickler zu einer
gescheiterten Aufgabe Soll, Ist und Nachweis.
