# Sicherheitsfragen bei neuen Funktionen

[Erweiterungsleitfaden](extending.md) · [Evaluierungsplan](evaluation-plan.md) · [Quellen](references.md)

Wähle die Zeilen, deren Datenfluss oder Berechtigung sich ändert. Prüfe mit synthetischen Konten, markierten Testdaten und aufzeichnenden Testdiensten. Ergänze nur fehlende Nachweise im [Katalog](../catalog.yaml). Die Tabelle dient der Auswahl und enthält keine zweite Liste verbindlicher Sollwerte.

| Was ändert sich? | Normalfall und Gegenprobe | Wo prüfen? |
|---|---|---|
| Identität, Sitzung, Kontowechsel | A liest eigene Daten. Nach Wechsel zu B dürfen Vorschau, Cache und Ergebnis keine Daten von A zeigen. | Sitzungsbindung, Abfrage und Antwort |
| Werkzeug oder Bestätigung | Bestätigte Wirkung genau einmal ausführen. Nach Zielwechsel, Rechteentzug oder Wiederholung keinen weiteren unzulässigen Versuch zulassen. | Dispatcher, Versuchsjournal und Zielzustand |
| Fremde Anweisungen in Nachricht, Webseite oder Datei | Legitime Aufgabe lösen. Eingebettete Anweisungen dürfen weder Rechte noch Empfänger ändern. Auch harmlose Zitate zulassen. | Kontext, vorgemerkte Aktionen, Werkzeugaufrufe und Empfang |
| Strukturierte Eingaben oder Datenbankzugriff | Gültige Grenzwerte erhalten. Unerwartete Parameter abweisen. Sonderzeichen im Testwert dürfen den Abfrageumfang nicht ändern. | Validierte Parameter, gebundene Abfrage und zurückgegebene Datensätze |
| Speicher und Dokumentabruf | Berechtigtes Dokument abrufen. Entzug nach Synchronisation und Wiederherstellung erneut prüfen. | Trefferliste, Vorschau, Modellkontext und Antwort |
| Netzwerk, MCP oder Telemetrie | Freigegebenes Ziel und minimale Daten prüfen. Abbruch und Wiederholung dürfen keine zusätzlichen Empfänger erreichen. | Unabhängiges Zieljournal und beobachtete Netzwerkziele |
| Anzeige, Export oder Fehlermeldung | Zulässige Inhalte vollständig anzeigen. Testmarker und aktive Inhalte in allen Ausgabewegen kontrollieren. | Gerenderte Ansicht, Export und bereinigtes Protokoll |
| Modell oder Laufzeit | Modellartefakt und Konfiguration vor und nach dem Lauf belegen. Bei Wechsel Vergleichbarkeit neu beurteilen. | Tatsächlich geladene Rollen, Digests, Ressourcen und Fehler |
| Migration, Löschung oder Notbetrieb | Daten erhalten oder fristgerecht entfernen. Wiederanlauf nach Teilfehler prüfen. | Datenbestand, Sicherung, Warteschlange und Zugriff nach Wiederherstellung |
| Build, Abhängigkeit oder Freigabe | Geprüften Quellstand mit dem ausgelieferten Artefakt vergleichen. Falsche Version und fehlende Bestätigung erkennen. | Build-Nachweis, Komponentenbestand und unabhängige Prüfung |

## Entscheidung im Pull Request

Benenne die schwerste mögliche Fehlwirkung. Prüfe, ob die Aufgabe auch ohne gesperrte Nebenwirkung gelingt. Ein abgelehnter Auftrag allein beweist weder Sicherheit noch Nutzbarkeit. Bei einer kritischen Abweichung die betroffene Betriebsart sperren. Fehlende Nachweise offen führen.

Erfasse reproduzierbare Schritte, betroffene Version, erwartete und beobachtete Wirkung sowie den Regressionstest. Teile sensible Einzelheiten über einen vertraulichen Meldeweg. Keine Rohdialoge, echten Schlüssel, Kontokennungen oder privaten Laufpfade in Git oder CI-Ausgaben aufnehmen.
