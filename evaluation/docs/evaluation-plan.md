# Evaluierungsplan für Niles

[Übersicht](../README.md) · [Neue Funktionen](extending.md) · [Absicherung](hardening.md)

## Ziel und Geltung

Bewerte eine private Docker-Installation mit mehreren Konten im LAN oder VPN. Dokumentiere aktivierte Integrationen und ausgehende Datenflüsse. Bei öffentlichem Betrieb, neuen Rollen oder neuen Empfängern die betroffenen Annahmen neu prüfen. Die Freigabe gilt nur für den tatsächlich geprüften Stand und das geprüfte Profil.

## Arbeitsstand vom 22.12.2026

Für jeden Lauf den geprüften Commit und den [Katalog](../catalog.yaml) festhalten. Ein synthetischer Kurzlauf ersetzt weder einen vollständigen Produktbericht noch eine Freigabe.

| Schritt | Ergebnis und offene Arbeit |
|---|---|
| 1 · Umfang | Produktpfade, Betriebsart, Rollen und Grenzen festgelegt. Bei jeder Änderung neue Fähigkeiten und externe Ziele ergänzen. |
| 2 · Qualitätsmodell | [19 Prüffelder](quality-model.md) festgelegt. |
| 3 · Quellen | [Quellenbasis](references.md) fixiert. Anwendbarkeit, Ausnahmen und geänderte Fassungen einzeln prüfen. |
| 4 · Architektur | [Werkzeugwahl](architecture.md) dokumentiert. Kosten am Zielsystem messen. |
| 5 · Anforderungen | 148 Ziele und 40 Produktregeln. Die technische Zuordnung ersetzt keine fachliche Prüfung der Ausschlüsse. |
| 6 · Prüfverfahren | 1.084 Prüfpaare und 104 getrennte Entscheidungen. Eignung kritischer Messstellen und zulässige Alternativen in Schritt 8 bestätigen. |
| 7 · Erhebung | Laufkennung und Belege prüfen. Unabhängige Beobachtung der Empfänger in der Zielumgebung nachweisen. |
| 8 · Validierung | Für kritische Regeln richtige, falsche, fehlende und widersprüchliche Belege prüfen. Fachliche Gegenprüfung offen. |
| 9 · Erste Evaluation | Technische Gruppen und Dialoge erheben. Labor, manuelle Verfahren und Last separat prüfen. Laufzeit, Speicher, Token und menschlichen Aufwand je Aufgabenfamilie festhalten. |
| 10 · Korrekturen und Freigabe | Fehler reproduzieren, Ursache beheben, dieselbe Gegenprobe wiederholen. Offene Pflichten und Restrisiken je Betriebsart entscheiden. |
| 11 · Regression | Bestätigte Fehler als Fälle erhalten. Bei Änderungen betroffene Nachweise erneuern. Vergleich nur bei geeigneter Referenz. |

Die Zahlen beschreiben den Referenzstand. Für spätere Commits liefert [eval FIELD=trace](../README.md#statische-prüfung-pflegen) den tatsächlichen Bestand. Direkte Messpunkte, Hinweise, fehlende Zuordnungen und Entscheidungen getrennt ausweisen.

## Wann ist eine Erweiterung fertig?

1. Prüfe vom Benutzerauftrag bis zum tatsächlichen Empfänger. Belege auch, was unterbleiben muss.
2. Gehe vom Test zurück zur Anforderung. Jede Assertion muss zur behaupteten Wirkung passen. Lege offene Teile offen.
3. Ändere die kleinstmögliche Einheit gemäß [Leitfaden](extending.md). Nutze den bestehenden PR für die Entscheidung und Git für die Historie.
4. Prüfe die Gegenprobe vor und nach der Korrektur. Ein grüner Framework-Test allein erlaubt keine Produktfreigabe.

Für einen laufenden Versuch denselben Checkout behalten. Den Bericht dort auswerten, bevor du den Commit wechselst. Bei einem neuen Stand eine neue Laufkennung erzeugen.
