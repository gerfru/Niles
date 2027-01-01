# Niles – Offene Aufgaben

Nur offene Punkte. Nach erfolgreicher Prüfung den Eintrag entfernen, IDs nicht
wiederverwenden. Rohdaten und vollständige Berichte bleiben privat.
Siehe [Prüfablauf](https://github.com/gerfru/Niles/blob/4a6e85dc4be501be57edf536ff00474d0c9010fc/evaluation/README.md) und [Freigabekriterien](Deployment.md#outline-quality-gates).

## Hoch

### N-01 · Technische Antwortausfälle

- **Befund:** Bei 35 von 150 Outline-Fragen gab es keine geprüfte KI-Antwort.
  Bei 29 davon waren alle Sollquellen unter den ersten drei Treffern.
- **Ziel:** Fehler bei Kontextauswahl, Generierung und Prüfung unterscheiden.
- **Abnahme:** Keine technischen Ausfälle im Vergleichslauf. Ungültige Belege
  und entzogene Berechtigungen verhindern weiterhin die Ausgabe.

### N-02 · Mehrere Dokumente finden

- **Befund:** Bei 20 Synthesefragen lag Recall@3 bei 55 %. Nur bei 5 Fragen
  waren alle benötigten Dokumente unter den ersten drei Treffern.
- **Ziel:** Für jede Teilfrage die passenden Quellen finden.
- **Abnahme:** Recall@3 insgesamt mindestens 90 %, dokumentübergreifende
  Antworten mindestens 85 % korrekt. Verbesserungen an neuen Fragen bestätigen.

## Mittel

### N-03 · Antworten auf die genannte Quelle begrenzen

- **Befund:** Sieben zurückgestellte Fälle aus P6 bleiben offen:
  41, 44, 47, 50, 53, 56 und 59. Ungefragte Gegenquellen relativierten die Antwort.
- **Ziel:** Zwischen einer Frage zu einem Dokument und einem Vergleich unterscheiden.
- **Abnahme:** Alle sieben Fragen aus der genannten Quelle beantworten.
  Bei offenen Vergleichen echte Widersprüche weiterhin nennen.

### N-04 · Lange Antwortzeiten und Speicherbedarf

- **Befund:** Median 12,91 s, p95 52,84 s. Die systemweite Swap-Belegung
  allein belegt keinen Speicherfehler in Niles.
- **Ziel:** Wartezeit nach dem ersten Treffer verkürzen.
- **Abnahme:** Bei vergleichbarer Last sinkt die p95-Antwortzeit ohne
  Qualitätsverlust. Spitzenverbrauch separat messen.

### N-05 · Fortschritt im Webchat anzeigen

- **Befund:** Das erste Ergebnis kam im Median nach 0,74 s, die Antwort deutlich später.
- **Ziel:** Geprüfte Treffer sofort nutzbar machen und den aktuellen Schritt anzeigen.
- **Abnahme:** Suche, Antworterstellung und Abschluss sind auch per Screenreader
  unterscheidbar. Keine erfundenen Fortschrittswerte oder ungeprüften Antworttexte.

### N-06 · Alltagsprüfung vereinfachen

- **Befund:** 1.264 offene Katalogzeilen verdeckten den Unterschied zwischen
  fehlenden Nachweisen und Produktfehlern.
- **Ziel:** Ein Befehl zeigt Regressionen, Verbesserungen und nötige Entscheidungen.
- **Abnahme:** Kein Repo-Wechsel, kein manuelles Kopieren von JSON oder Prüfsummen.
  Vorhandene Belege ohne Modelllauf neu auswerten. Freigabeprüfung separat halten.

### N-07 · KI-Urteile in den Bericht übernehmen

- **Befund:** Die bisherige Blindbewertung endet im Chat.
- **Ziel:** Fachliche KI-Urteile getrennt von technischen und menschlichen
  Ergebnissen erfassen.
- **Abnahme:** Lauf, Eingabehash, Rubrik, IDs und Quellen prüfen. Unklare oder
  widersprüchliche Urteile eskalieren. KI ersetzt keine technischen Sicherheitsnachweise.

## Normal

### N-08 · Werkzeugauswahl und Zeiträume

- **Befund:** 176/180 Entscheidungen entsprachen dem alten Soll. Viermal
  ergänzte Niles bei einer Tagesübersicht den Kalender sinnvoll um Aufgaben.
- **Ziel:** Tagesübersichten, reine Terminfragen und Wetterzeiträume getrennt prüfen.
- **Abnahme:** Neue Fälle mit festem Bezugsdatum, Zeitzone und Jahreswechsel
  prüfen Auswahl und Zeitraum. Alte Ergebnisse nicht rückwirkend ändern.

### N-09 · P7 fachlich bewerten

- **Befund:** 150 Fragen ausgeführt, noch keine fachliche Gesamtbewertung.
  Recall@3 von 82,59 % ist keine Antwortgenauigkeit.
- **Ziel:** Den Erstlauf unabhängig nach Inhalt, Vollständigkeit und Quellen bewerten.
- **Abnahme:** Alle 150 IDs genau einmal zuordnen. Fehler, berechtigte Enthaltungen
  und unklare Fälle getrennt berichten. Erstlauf unverändert lassen.
