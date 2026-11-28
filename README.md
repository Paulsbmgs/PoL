# APOIO SAD: Schicht und Tourenplanung (erster Aufschlag)

Umsetzung des Dokuments "POL Lösungsansatz Schichtplanung und Tourenplanung (Pseudocode)" in Python.
Die Dateien entsprechen den Algorithmen 0 bis 3 im Dokument.

| Datei | Inhalt |
| --- | --- |
| `config.py` | alle Parameter, jeweils mit Verweis auf die Annahme (A1 bis A20, I1 bis I6) |
| `step0_data.py` | ALGORITHMUS 0: Excel einlesen, Besuche bilden, Jobs, Zufallsadressen, Reisezeiten, Bedarf r[d,t] |
| `step1_shifts.py` | ALGORITHMUS 1: MILP (Z1), (N1) bis (N4) mit PuLP |
| `step2_sa.py` | Schritt 2: DECODE, INITIAL, RANDOM_MOVE (MP, SP, IRS, CM), Multi Neighborhood SA |
| `main.py` | ALGORITHMUS 3: Gesamtablauf mit Rückkopplung, Ausgabe nach `ergebnisse/` |
| `data_visualization.py` | erzeugt `ergebnisse/touren.html`: Gantt je Tag (Sicht Pflegekräfte / Patienten), Schichtplan, Karte der Patientenstandorte auf OpenStreetMap |

## Installation und Start

```bash
cd "PoL Code Test"
python3 -m pip install -r requirements.txt
python3 main.py                                   # schneller Testlauf, ca. 1 bis 3 Minuten
python3 main.py --iters 1000000 --runs 10 --workers 4   # Einstellungen laut A19 und Ceschia
python3 main.py --max-iter 1                      # ohne Rückkopplung
```

Python 3.9 oder neuer. Wichtig: `pulp<3`, denn PuLP 4 bringt den CBC Solver nicht mehr mit
(der Code fällt dann auf HiGHS zurück, das extra installiert sein muss).

## Ausgaben in `ergebnisse/`

* `schichtplan.csv`: Kraft x Tag mit F, S oder frei
* `touren.csv`: je Tag und Kraft die Besuche in Reihenfolge mit Modus, Zeitfenster, Start, Ende, Verspätung
* `kpis.json`: Unterdeckung U, Verlauf der Rückkopplung, KPIs je Tag (Reisezeit, Verspätung, Überstunden, Wartezeit, Auslastung, Autos)
* `jobs.csv`, `bedarf_r_final.csv`, `knoten_adressen.csv`: Zwischenergebnisse aus Schritt 0

## Zusätzliche Annahmen der Implementierung (I1 bis I6)

Die Annahmen A1 bis A20 aus dem Dokument sind im Code als Kommentar `// A..` markiert. Bei der Umsetzung kamen diese dazu:

| Nr. | Annahme | Warum |
| --- | --- | --- |
| I1 | Reisezeiten synthetisch statt OSRM oder Google Maps: Luftlinie x 1,3 Umwegfaktor, Auto 25 km/h plus 5 min Parken, zu Fuß 4,5 km/h. Die Matrizen sind dadurch symmetrisch. | Kein Netzzugriff auf einen Routingdienst nötig. Zum Austauschen nur `travel_matrices()` in `step0_data.py` ersetzen. |
| I2 | Gebietszentren (Algés, Linda-a-Velha, Carnaxide, Outurela, Barronhos) = Ortspunkte aus OpenStreetMap (Nominatim); Zufallsadresse im Umkreis von 0,6 km. Depot = Sitz von APOIO (38.7241, −9.2237), Koordinaten aus Google Maps übernommen. | A11 verlangt zufällige Adressen; die Koordinaten sind Näherungen und sollten geprüft werden. |
| I3 | Standard I = 100.000 SA Iterationen und 3 Läufe je Tag statt 10^6 und 10. | Ein Lauf mit 10^6 dauert in Python rund 25 s je Tag; für Tests reicht weniger. Über `--iters` und `--runs` einstellbar. |
| I4 | Für tau_bar in Schritt 0 wird die mittlere Besetzung 10 x 5 / 7 ≈ 7,1 Kräfte angesetzt, also Autoanteil 4 / 7,1. | K_d ist vor Schritt 1 noch unbekannt. In Schritt 2 wird tau_bar je Tag mit dem echten K_d neu berechnet. |
| I5 | Ein Job je (Patient, Wochentag, Tageszeit); mehrere Besuche desselben Patienten im selben Tageszeit Slot an einem Tag werden zu einem Job. Zeilen mit Gebiet "0" fallen weg. | Folgt aus A7; betrifft nur Einzelfälle. |
| I6 | Ein Zug, der verworfen wird (unzulässig oder Nullzug), wird bis zu 20 mal neu gezogen; danach zählt die Iteration als verbraucht. | Das Dokument lässt offen, ob verworfene Züge als Iteration zählen. |

## Erste Beobachtungen aus dem Testlauf

* Schritt 0 liefert werktags 58 bis 65 Jobs (5 bis 7 Doppelbesuche), am Wochenende je 27. Das passt zu den Werten im Dokument.
* Der Bedarf r[d,t] hat werktags eine deutliche Spitze zwischen 12:30 und 14:00 (bis zu 11 Kräfte). Schritt 1 lässt deshalb rund 30 Slots unterdeckt.
* Schritt 2 findet werktags Touren fast ohne Verspätung und ohne Überstunden. Am Sonntag entstehen bei 3 Kräften etwa 36 min Überstunden.
* Die Rückkopplung ändert wenig: Mit n_min = n_max = 5 gibt es genau 50 Schichten pro Woche, und (N4) begrenzt das Wochenende. Höheres r am Sonntag kann deshalb kaum zusätzliches Personal bringen. Das ist genau der Fall "10 Kräfte reichen nicht" aus dem Dokument, oder ein Hinweis, (N4) oder c_u zu überdenken.

## Nächste Schritte

* Echte Reisezeiten (OSRM) einbinden und Gebietskoordinaten prüfen
* Benchmark: beobachteten Plan aus den Daten (gleicher Wochentag) mit derselben Zielfunktion bewerten
* Parameter kalibrieren (beta, w4, sigma_CM) und Delta Bewertung oder numba für 10^6 Iterationen
* Visualisierung: nach `main.py` mit `python3 data_visualization.py` aufrufen (Kartenkacheln werden einmal nach `karte_cache/` geladen)
