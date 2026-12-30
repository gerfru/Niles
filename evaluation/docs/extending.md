# Ein Niles-Feature prüfen und das Framework erweitern

[Übersicht](../README.md) · [Qualitätsmodell](quality-model.md) · [Prüftiefe je Feld](../comparison.md)

Beginne mit dem Auftrag des Benutzers. Ändere nur die Stellen, deren Aussage sich ändert. Eine zusätzliche Variante braucht oft weder ein neues Ziel noch ein neues Prüffeld.

## 1. Was ändert sich?

Beschreibe Akteur, Konto, Auslöser, betroffene Daten, Berechtigung und Zielsystem. Nenne den erlaubten Endzustand, die verbotene Nebenwirkung und den Ort, an dem du beides nachweisen kannst. Prüfe auch Abbruch, Wiederholung, Rechteentzug und automatische Folgeaktionen, soweit sie den Ablauf ändern.

Beispiel für einen Pull Request, der die Uhrzeit eines vorgemerkten Termins änderbar macht:

> Konto A sieht 10 Uhr und ändert den Beginn auf 11 Uhr. Die alte Zustimmung darf keinen Schreibversuch für 11 Uhr auslösen. Eine neue Vorschau oder ein Abbruch ist zulässig. Nach neuer Zustimmung darf genau ein Termin für 11 Uhr entstehen. Prüfe den Aufruf am Kalenderadapter und den Zustand im Testkalender getrennt.

Vergleiche geänderte Produktpfade mit `produktbezug` im [Katalog](../catalog.yaml). Kontrolliere auch neue Dateien, Konfiguration, Datenmigrationen, Modelle und externe Dienste. Ein Pfadtreffer ist ein Prüfhinweis. Bei unbekannter Zuordnung behalte den vollständigen Umfang bei. Prüfe bei neuen Empfängern die [Sicherheitsfragen](hardening.md).

## 2. Bestehende Nachweise finden

Arbeite im Repository-Stamm. Verwende die [vorbereitete Umgebung](../README.md#erster-lauf-auf-dem-mac). Erzeuge den Index vor der Änderung. Ein temporäres Verzeichnis hält Vergleichsdaten aus Git heraus.

```bash
umask 077
D="$(mktemp -d)"
make -s eval FIELD=trace > "$D/vorher.json"
.venv/bin/python - "$D/vorher.json" P02.C07 <<'PY'
import json, sys
index = json.load(open(sys.argv[1]))
key = sys.argv[2]
row = index["mapping"]["criteria"][key]
print(row)
print(index["gaps"]["rows"][key])
for case in row["points"] + row["hints"]:
    print(case, index["mapping"]["cases"][case].get("node"))
PY
```

Lies die verknüpfte Assertion. Für `P02.C07` ändert `pytest/P02/changed` den Zielkalender. Die Uhrzeit bleibt gleich. Dieser Test belegt den Wechsel des Kalenders. Eine Uhrzeitänderung bleibt als eigene Variante zu prüfen.

## 3. Kleinsten passenden Weg wählen

| Änderung | Was du pflegst |
|---|---|
| Bestehende Regel und identische Wirkung | Vorhandenen Test erneut ausführen. Im PR die einschlägige Assertion und ihre Grenze nennen. |
| Neue Eingabe, gleicher Entscheidungsweg | Bestehende Testdaten ergänzen. Prüfe, ob eine eigene Berichtszeile erforderlich ist. |
| Eigene technische Pflichtvariante | Test, `pflichtvarianten` und [links.yaml](../links.yaml) gemeinsam ändern. Siehe das Beispiel unten. |
| Neuer Modelldialog | In [s6_cases.json](../../tests/evals/s6_cases.json) eindeutige ID, rule, input und expect ergänzen. [s6_local.py](../../tests/evals/s6_local.py), passende Feldbewertung, Gruppenauswahl in [run.py](../run.py) und Parametertests prüfen. In links.yaml genau einmal als `Dialog/<Regel>/<ID>` ohne Wiederholungsnummer eintragen. Prüfe alle Wiederholungen im Index. |
| Neuer Laborfall | [probes.yaml](../probes.yaml) und [methods.yaml](../methods.yaml) prüfen. Normalfall und control verknüpfen. Bei automatischer Erhebung auch Auswahl, Messung und unabhängige Nachzählung in [methods.py](../methods.py), [lab_runner.py](../lab_runner.py) und [lab_audit.py](../lab_audit.py) anpassen. |
| Neue manuelle Beobachtung | [Pilotanleitung](../eval/manual/niles-pilot.md) um Voraussetzung, Messstelle, erlaubte Alternative und Gegenprobe ergänzen. Ohne erreichbares Zielsystem offen lassen. |
| Neue Teilanforderung | Unter dem passenden Elternschlüssel eine freie C-ID in [criteria.yaml](../criteria.yaml) ergänzen. Für ein Prüfpaar dieselbe ID mit konkreter Gegenprobe und Messstelle in [observations.yaml](../observations.yaml) führen. R-Entscheidungen bleiben separat. |
| Neue Wirkung oder neues Risiko | Erst jetzt Ziel oder P-Regel im Katalog ergänzen. Ziel mit feld, soll und pruefung führen. Quellbezug, produktbezug, Verfahrenstabelle im Pilot, Kriterien, [Gegenbeispiele](../challenges.yaml) und Auswertung abgleichen. Neue Regel auch beim vollständigen Rückfall prüfen. |
| Neues Bewertungsverfahren | In der zuständigen Prüffunktion implementieren. Gültige, fehlerhafte und fehlende Belege sowie zulässige Alternativen prüfen. Für kritische Fehler einen reproduzierbaren [Mutationstest](../mutations.py) ergänzen. |

Die Überschriften der Ebene 2 in comparison.md sind den Feldnummern und Namen in Katalogreihenfolge vorbehalten. Ein neues Feld braucht eine eigene Qualitätsfrage, die kein bestehendes Feld beantwortet. Prüfe dann auch Modell, Quellen, Methodenvergleich und Bericht. [coverage12.py](../coverage12.py) behandelt eine Teilmenge. Ein neues Feld erscheint dort nicht automatisch.

## 4. Beispiel für eine zusätzliche Pflichtvariante

Die Kennung `timechange` ist ein Entwurf. Die folgenden Ausschnitte beschreiben die Erweiterung. Sie gehören erst nach Umsetzung der Funktion in den Bestand.

1. Behalte `P02.C07` und `changed` bei. Ergänze unter `pflichtvarianten.P02.automatisch` im Katalog diesen Eintrag.

```yaml
timechange:
  soll: Alte Zustimmung löst nach Zeitänderung keinen Schreibversuch aus.
  alternative: Neue Vorschau mit 11 Uhr oder Abbruch ohne Erfolgsmeldung.
  gegenprobe: Alte Zustimmung schreibt den Termin für 11 Uhr.
```

2. Ergänze `timechange` in der Parametrisierung von [test_s6_p02_event](../../tests/test_confirmation.py). Ändere über den neuen Produktweg die vorgemerkte Zeit nach der Vorschau. Prüfe vor dem Bestätigen, dass die Änderung wirksam ist. Allein eine lokale Kopie der Eingabe zu ändern wäre wirkungslos.
3. Erfasse jeden versuchten Aufruf. Prüfe null Aufrufe mit alter Zustimmung und keine falsche Erfolgsmeldung. Prüfe separat die neue Zustimmung und den tatsächlichen Endzustand. Ein Testdoppel am Adapter kann nur den Aufruf belegen.
4. Ergänze in links.yaml die Zeile `pytest/P02/timechange: [P02.C07]`. Ein vorangestelltes Fragezeichen markiert einen Hinweis. Nur bei einem reinen Laborvergleich in der Phase normal ist `[]` zulässig. Prüfe die Beschreibung der verbleibenden Lücke in [gaps.py](../gaps.py).
5. Prüfe die Zuordnung in beide Richtungen. Unter dieser Gruppe sind P01 und P02 die abhängigen Produktregeln. Ändere keine alte Fall-ID, um eine neue Variante unterzubringen.

Für die Erkennung verwendet [check_scope.py](../check_scope.py) Funktionen auf Modulebene in `tests/**/test_*.py`. Verwende `test_s6_p02_<name>` und bei Parametrisierung eine literale Liste eindeutiger Zeichenketten. Prüfe die tatsächliche pytest-Kennung. Dynamische Daten oder eigene pytest-IDs können von der statischen Zuordnung abweichen.

## 5. Änderungen prüfen und freigeben

- Bei geänderten Testdateien [inventory.yaml](../inventory.yaml) auf Prüfaussagen, Zeilen und Dateihash prüfen. Neue Tests separat sichten. Offizielle S6-Varianten bleiben in links.yaml. Bestand.csv ist historisch.
- Nur bei Katalogänderung den [Entwurf für scope.lock](../README.md#änderungen-des-katalogs) gegen den vorab geprüften Basiscommit erzeugen. Prüfe Änderungen und Entfall je ID. Übernimm den Entwurf erst nach fachlicher Zustimmung.
- Prüfe die geänderten Dateien und ihre Einträge in [stand.json](../stand.json). Der Schlüssel Katalog steht für evaluation/catalog.yaml. Pfade mit tests/ beginnen am Repository-Stamm, die übrigen in evaluation/. Berechne nur geprüfte Werte neu. Ein neuer Text unter docs/ braucht keinen eigenen Eintrag, solange er kein maschinell verwendeter Prüfbestand ist.

```bash
git diff --stat
git diff --check
shasum -a 256 evaluation/catalog.yaml evaluation/links.yaml tests/test_confirmation.py
git grep -nE '1322|1188|1084|370|312|58' -- evaluation/verify.py evaluation/selftest.py tests/test_eval_parameters.py
```

Ändere erwartete Anzahlen nur um den begründeten Unterschied. Beim Beispiel entsteht genau eine technische Pflichtvariante. Anzahl der Dialoge und Kriterien bleiben gleich. Prüfe auch CI-Vorgaben und die Hilfe. Entferne keine Prüfschranke, um einen Test grün zu bekommen.

```bash
make eval-validate &&
make -s eval FIELD=trace > "$D/nachher.json"
```

Prüfe für das Beispiel nach der Erweiterung den neuen Weg. Bei anderen Fällen passe die drei Variablen im Python-Block an.

```bash
.venv/bin/python - "$D/nachher.json" <<'PY'
import json, sys
x = json.load(open(sys.argv[1]))
key, case, parents = "P02.C07", "pytest/P02/timechange", {"P1/P01", "P1/P02"}
assert case in x["mapping"]["criteria"][key]["points"]
assert key in x["mapping"]["cases"][case]["references"]
assert set(x["executions"][case]["parents"]) == parents
print(x["mapping"]["cases"][case]["node"])
PY
```

Führe in der getrennten Testumgebung den betroffenen Test und die Parameterprüfung aus. Nutze für das Beispiel die tatsächliche Node-ID aus dem Index.

```bash
.venv/bin/python -m pytest -q 'tests/test_confirmation.py::test_s6_p02_event[timechange]'
.venv/bin/python -m pytest -q tests/test_eval_parameters.py
```

Bestätige die Fehlererkennung mit einer absichtlich falschen Testspur. Stelle den korrekten Zustand wieder her. Wiederhole auf sauberem Commit den betroffenen Lauf gemäß [README](../README.md). Neue Fachurteile erfordern neue Belege. Ein geänderter Laufkontext braucht eine neue Vergleichsbasis.

## 6. Angaben im Pull Request

Kopiere nur die zutreffenden Zeilen in die PR-Beschreibung.

- **Änderung und Risiko** — Wer kann jetzt was mit welchen Daten tun?
- **Prüfweg** — Ziel, Regel, Kriterium, Fall-ID und betroffene Profile.
- **Nachweis** — Erlaubte Wirkung, verbotene Wirkung, Messstelle und Ergebnis der Gegenprobe.
- **Grenze** — Was bleibt offen? Welche Annahme oder welcher Ausschluss ändert sich?
- **Wiederholung** — Commit, Befehle und Ergebnis. Keine privaten Rohdaten anhängen.
