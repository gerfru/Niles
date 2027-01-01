# Niles lokal prüfen

Im Projektordner mit Make, uv und Python 3.14 starten. uv installiert die
festgelegten Testabhängigkeiten beim ersten Aufruf. Es ist kein Modell nötig.

- `make eval-quick` prüft Sicherheit, Datentrennung, Kalenderzeitraum und ausgewählte Outline-Fälle.
- `make eval` prüft alle sechs technischen Testgruppen dieses Piloten, einschließlich Kalenderverwaltung und Bewertungslogik.

Der Befehl nennt die neue Markdown-Datei unter `~/.niles-eval/pilot/`.
Bei Fehlern oder offenen Tests liefert er einen Fehlercode. Einzelne Tests
im Projektordner mit `uv run --frozen --extra dev python -m pytest -q tests/test_outline.py`
wiederholen. Dafür den Dateinamen aus dem Bericht einsetzen.

Die Zahlen zählen technische Tests. Sie sagen noch nicht, wie oft Niles eine
echte Wiki-Frage richtig beantwortet. Modellläufe, fachliche Bewertung,
Versionsvergleich und eine Freigabe sind nicht Teil dieses Piloten.
