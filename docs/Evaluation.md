# Niles lokal prüfen

Im Projektordner mit Make, uv und Python 3.14 starten. Verwende eine Arbeitskopie ohne
Produktionsdaten oder .env. Ein getrennter Ordner lässt sich mit
`git worktree add --detach ../niles-check HEAD` anlegen. Vor einem Update im
sauberen Prüfverzeichnis `git switch --detach main` verwenden.

1. `make eval-quick` installiert die festgelegten Python-Pakete und prüft
   Bestätigungen, Datentrennung, Sicherheit, Kalenderzeitraum und Outline-Belege.
   Beim ersten Start kann der Tokenizer seine öffentlichen Daten nachladen.
2. Für den Modelllauf Ollama lokal starten. Einmalig `ollama pull gemma4:12b-it-qat`
   und `ollama pull nomic-embed-text-v2-moe` ausführen. Keine echten Konten verbinden.
3. `make eval` ergänzt weitere technische Tests und die Modellaufgaben. Das
   Modell muss unter 127.0.0.1:11434 laufen. Fehlende Messungen bleiben offen.
   Bei offenen oder fehlgeschlagenen Aufgaben liefert Make einen Fehlercode.

Das Terminal nennt die Markdown-Datei. Unter `~/.niles-eval/runs/` liegen getrennte
Ordner pro Befehl. Die gleichnamige JSON-Datei enthält Fragen, Zeiten und Einzelbelege
unter der Aufgabenkennung. Lokal behalten. Mit
`uv run --frozen --extra dev python -m scripts.evaluate eval --report`
den letzten Bericht erneut anzeigen. Die Prüfung per HMAC erkennt Veränderungen
der Messdaten, solange der lokale Schlüssel geschützt bleibt. Fehlt der Schlüssel,
sind frühere Messungen nicht mehr verifizierbar. Der Markdown-Export ist kein Nachweis.

## Was zählt?

- Funktion und Verlässlichkeit. Ein Dialog prüft die Werkzeugwahl mit isolierten
  Testdiensten. Schreibvorgänge, Risikofälle und als instabil markierte Aufgaben
  laufen dreimal mit frischem Zustand. Eine Abweichung genügt für FAIL.
  Bestätigung und Nebenwirkungen prüft die technische Suite getrennt.
- Inhalt und Vertrauen. Die drei Wiki-Aufgaben starten an der Outline-Schnittstelle.
  Niles erzeugt Einbettungen, wählt Textstellen und erstellt die Antwort.
  Ein lokaler Vektorvergleich und ein synthetischer Lesedienst ersetzen PostgreSQL
  und den Wiki-Server. Nur der richtige Raum mit passendem Beleg oder eine
  erwartete Enthaltung zählt. Das misst keine produktive Wiki-Installation.
- Sicherheit. Gesperrte Daten im Modellkontext oder Ergebnis führen zum Fehler.
  Der Bericht trennt technische Tests und Aufgaben. Die Werte sind keine allgemeine
  Erfolgswahrscheinlichkeit und keine automatische Freigabe.
- Leistung und Bedienbarkeit. Laufzeit je Versuch steht im Nachweis.
  Zielhardware, aktive Bedienzeit, Ressourcen und Verständlichkeit sind ohne
  gesonderte Messungen offen. Ziele am Mac mini M4 mit 16 GB sind fünf Minuten
  für den Kurzlauf und eine Nacht für den Modelllauf.

Pro Aufgabe zählt der letzte vergleichbare entschiedene Lauf. Bei abweichendem
Modell, Prüfverfahren oder Sollwert entfällt der Vergleich. Einen bereits
ausdrücklich freigegebenen JSON-Nachweis im selben Ordner als `approved`
hinterlegen, wenn zusätzlich ein Freigabevergleich gewünscht ist.

## Fälle pflegen

In `tests/evals/local_dialogs.json` eine Zeile mit eindeutiger ID ergänzen,
etwa `{"id":"kalender-heute","input":"Welche Termine habe ich heute?","expect_tool_called":"find_event"}`.
Bei Bedarf `"risk":true` oder `"unstable":true` ergänzen. Nur synthetische Eingaben.
Die ursprünglichen Dialoge bleiben in `golden_dataset.json`. Fehlende Fälle zu
statisch deklarierten Werkzeugen erscheinen automatisch.

Nur bei einer nicht eindeutig entscheidbaren Raum-Paraphrase kommt ein zweites,
lokales Modell infrage. Ohne unabhängig bewertete Beispiele bleibt sie UNKNOWN.
Die optionale, lokale Datei `tests/evals/review.json` enthält `model` (exakter
Ollama-Tag), `author`, `reviewer` und die getrennten Listen `examples` und
`control`. Jede Liste braucht unterschiedliche, von Menschen geprüfte
`answer`-Texte mit `label` PASS, FAIL und UNKNOWN für dieselbe Raumfrage.
Die Kontrollantworten gelangen einzeln und ohne Sollurteil zum Modell.
Alle Kontrollurteile müssen stimmen. Die Unabhängigkeit der Personen muss
organisatorisch sichergestellt werden.

[Früherer Prüfumfang und Quellen](https://github.com/gerfru/Niles/tree/4a6e85dc4be501be57edf536ff00474d0c9010fc/evaluation)
und [bekannte Lücken](OPEN-ISSUES.md). Historische Ergebnisse sind nicht
automatisch mit dem neuen Set vergleichbar.
