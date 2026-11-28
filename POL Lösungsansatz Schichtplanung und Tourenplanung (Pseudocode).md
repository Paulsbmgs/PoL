# POL Lösungsansatz: Schichtplanung und Tourenplanung (Pseudocode)

Nov 26, 2026 · @Paul

## Überblick

Wir planen die Woche des SAD von APOIO in zwei Stufen: **Schritt 1** legt per MILP fest, welche der 10 Pflegekräfte an welchem Tag Frühschicht (08:00 bis 16:00), Spätschicht (12:00 bis 20:00) oder frei hat. **Schritt 2** berechnet für jeden Tag mit genau diesen Kräften die Touren (Zuordnung, Reihenfolge, Verkehrsmittel) mit dem Multi-Neighborhood Simulated Annealing (SA) von Ceschia et al. (2024). Eine optionale **Rückkopplung** (Schritt 3) erhöht den Personalbedarf in Schritt 1 dort, wo ein Tag in Schritt 2 zu viel Verspätung oder Überstunden erzeugt.

Datenbasis: registos seniorbiz, Februar bis Mai 2026, 7.840 Zeilen, 78 Patienten. Daraus ergeben sich werktags 60 bis 67 regelmäßige Besuche pro Tag (davon rund 6 Doppelbesuche), am Wochenende rund 27.

Im Pseudocode schreiben wir Indizes als Arrays, also x\[k,d,s\] für die Variable mit den Indizes k, d, s. Formeln stehen als LaTeX-Blöcke.

## Schematische Darstellung

&#91;embedded content: Ablauf · 4 Stufen mit Ein- und Ausgabevariablen, 1 Rückkopplung\]

Die mittlere Spalte zeigt den Ablauf, links stehen die Eingaben und rechts die Ergebnisse jeder Stufe. Die gestrichelte Linie ist die optionale Rückkopplung: Schritt 3 erhöht den Bedarf r\[d,t\], danach wird Schritt 1 neu gelöst.

### English version

&#91;embedded content: Workflow · 4 stages with input and output variables, 1 feedback loop\]

The middle column shows the workflow, inputs are on the left and results of each stage on the right. The dashed line is the optional feedback: Step 3 increases demand r\[d,t\], then Step 1 is solved again.

## Annahmen

Alle Annahmen sind nummeriert und werden im Pseudocode als Kommentar (// A7) referenziert. Werte mit "zu kalibrieren" sind Startwerte für Experimente.

| Nr. | Annahme | Begründung und Datenbasis |
| --- | --- | --- |
| A1 | Horizont: eine Woche Mo bis So. Zeit in Minuten ab 08:00 (t = 0) bis 20:00 (t = 720). | Betriebszeiten laut Aufgabenstellung. |
| A2 | 10 gleich qualifizierte Pflegekräfte; jede darf jeden Besuch übernehmen (Skill-Matrix = 1). | Aufgabe nennt 10 Kräfte; die Daten enthalten 15 Kürzel (A bis O), vermutlich Fluktuation und Vertretungen. Die Skill-Prüfung aus Ceschia bleibt im Code generisch. |
| A3 | Schichten F (08:00 bis 16:00) und S (12:00 bis 20:00), höchstens eine Schicht pro Tag. | Aufgabe. Ruhezeit S am Tag d bis F am Tag d+1 beträgt 12 h und damit mehr als die gesetzlichen 11 h, daher keine eigene Restriktion. |
| A4 | Vertrag 40 h pro Woche, also 5 Schichten pro Kraft und Woche. | Daten: 4,3 bis 5,6 Arbeitstage pro Kraft und Woche. Parameter n\_min, n\_max bleiben anpassbar. |
| A5 | Pausen werden in Version 1 nicht modelliert. | Erweiterung: Pseudo-Job "Pause" (30 min, Fenster 12:00 bis 14:30) ohne Reisezeit. |
| A6 | Jeder Besuch eines Patienten an einem Tag ist ein eigener Job j mit eigenem Zeitfenster; zwei Jobs desselben Patienten haben Reisezeit 0. | Ceschia kennt nur ein Zeitfenster pro Patient. In rund 37 % der Patiententage gibt es 2 oder mehr Besuche. |
| A7 | Ein Besuchsslot (Patient, Wochentag, Tageszeit) ist regelmäßig, wenn er an mindestens 50 % der entsprechenden Wochentage im Datensatz vorkommt. | Liefert werktags 60 bis 67 Jobs und am Wochenende 27, passend zu den beobachteten Tageswerten. |
| A8 | Zeitfenster \[a\_j, b\_j\] = Median der beobachteten Ankunftszeit ± 30 min, begrenzt auf 08:00 bis 20:00. | Echte Zeitfenster fehlen in den Daten. Die Standardabweichung der Ankunftszeit je Patient und Slot liegt im Median bei rund 27 min. |
| A9 | Servicedauer p\_j = Median der Dauer (Abfahrt minus Ankunft) je Patient und Slot; Fallback 28 min. | 2.674 von 7.840 Zeilen haben keine Abfahrt; Dauern über 120 min gelten als vergessener Check-out und werden verworfen. 28 min = globaler Median. |
| A10 | q\_j = 2 (gleichzeitiger Doppelbesuch, Trennung 0), wenn mindestens 50 % der Besuche des Slots von 2 Kräften gleichzeitig erfolgten; sonst q\_j = 1. | 9 Patienten haben einen Doppelanteil über 50 % (bettlägerig). Sequenzielle Doppelbesuche aus Ceschia werden nicht benötigt. |
| A11 | Adressen: zufällige, realistische Wohnadresse im angegebenen Gebiet. Depot = Sitz von APOIO (Lage noch offen, vorläufig zentral in Outurela). | Vorgabe der Aufgabenstellung (Datenschutz). Outurela hat mit Abstand die meisten Besuche. |
| A12 | Asymmetrische Reisezeiten tau\_car (inkl. 5 min Parkzeit) und tau\_walk aus OSRM oder Google Maps. Park-and-Walk: im selben Gebiet wird gelaufen, wenn das schneller ist. | Aufgabe nennt Fahren, Laufen und Parken mit Weiterlaufen. Der Rückweg zum Auto wird vernachlässigt (Approximation). |
| A13 | Pro Tag fahren höchstens V = 4 Kräfte mit Auto; ein Fahrzeug bleibt den ganzen Tag bei derselben Kraft. Alle anderen laufen. | 4 Fahrzeuge laut Aufgabe. Früh- und Spätschicht überlappen von 12:00 bis 16:00, eine Übergabe ist daher nicht möglich. |
| A14 | Jede Tour startet zu Schichtbeginn am Depot und endet dort. Rückkehr nach Schichtende zählt als Überstunden (weich, bestraft). | Ceschia: alle starten bei t = 0, kein Schichtende. |
| A15 | Kraft k ist für Job j zulässig (Elig(j)), wenn e\_k ≤ b\_j und a\_j + p\_j ≤ l\_k gilt. | Ersetzt die Skill-Kompatibilität aus Ceschia; verhindert, dass ein Abendbesuch einer Frühschicht zugeordnet wird. |
| A16 | Verspätung ist weich, Beginn vor a\_j verboten (Warten). Gewichte w1 = w2 = w3 = 1/3 wie bei Ceschia, Überstunden w4 = 1 (zu kalibrieren). | Ceschia Abschnitt 3. |
| A17 | Alle Daten deterministisch; Ausfälle, Absagen und Pannen erst in Challenge 2. | Aufgabe trennt Challenge 1 und 2. |
| A18 | Bedarf für Schritt 1: Arbeitslast je 30-min-Slot = q\_j · (p\_j + mittlere Reisezeit), gleichmäßig auf das Zeitfenster verteilt; Puffer beta = 1,2. | Einfache, nachvollziehbare Kopplung beider Stufen; beta wird über die Rückkopplung korrigiert. |
| A19 | SA-Parameter aus Ceschia Tabelle 3; T0 und Tf werden mit dem Verhältnis unserer mittleren Reisezeit zu rund 18 min (Mitte der Spannen der Kummer-Instanzen) skaliert; I = 10^6 Iterationen. | Ceschia skaliert in Abschnitt 6.2 genauso. 10^6 statt 10^8 wegen Python; Instanzen mit rund 65 Jobs sind klein. |
| A20 | Neue Nachbarschaft ChangeMode (CM) mit sigma\_CM = 0,04 (zu kalibrieren). | Nötig für die Verkehrsmittelwahl, die Ceschia nicht abbildet. |

## Notation

Mengen:

```latex
\begin{aligned}
D &= \{1,\dots,7\} && \text{Tage (Mo bis So)} \\
S &= \{F, S\} && \text{Schichten mit Fenster } [e_s, l_s] \\
T &= \{1,\dots,24\} && \text{30-min-Slots von 08:00 bis 20:00} \\
K &= \{1,\dots,10\} && \text{Pflegekräfte} \\
J_d & && \text{Jobs (Besuche) an Tag } d \\
K_d &\subseteq K && \text{an Tag } d \text{ eingeteilte Kräfte (Output Schritt 1)} \\
M &= \{\text{car}, \text{walk}\} && \text{Verkehrsmittel}
\end{aligned}
```

| Symbol | Bedeutung | Stufe |
| --- | --- | --- |
| r\[d,t\] | benötigte Anzahl Kräfte in Slot t an Tag d | Input 1 (aus Schritt 0) |
| cov\[s,t\] | 1, wenn Schicht s den Slot t abdeckt | Input 1 |
| avail\[k,d\] | 1, wenn Kraft k an Tag d verfügbar ist (Urlaub, Wunschfrei) | Input 1 |
| n\_min\[k\], n\_max\[k\] | minimale und maximale Schichten pro Woche | Input 1 |
| c\_u, c\_o | Kosten je Slot Unter- bzw. Überdeckung (z. B. 100 und 1) | Input 1 |
| x\[k,d,s\] | 1, wenn Kraft k an Tag d Schicht s arbeitet | Variable 1 |
| u\[d,t\], o\[d,t\] | Unter- und Überdeckung in Slot t | Variable 1 |
| e\[k\], l\[k\] | Beginn und Ende der Schicht von k am betrachteten Tag | Output 1, Input 2 |
| loc\[j\] | Ort von Job j (Patientenadresse), Depot = 0 | Input 2 |
| a\[j\], b\[j\] | frühester und spätester Servicebeginn von Job j | Input 2 |
| p\[j\] | Servicedauer von Job j in min | Input 2 |
| q\[j\] | benötigte Kräfte (1 oder 2) | Input 2 |
| dmin\[j\], dmax\[j\] | min. und max. Abstand der beiden Servicebeginne (hier 0, 0) | Input 2 |
| tau\_m\[u,v\] | Reisezeit von u nach v mit Verkehrsmittel m | Input 2 |
| V | Anzahl Fahrzeuge (4) | Input 2 |
| w1 bis w4 | Gewichte Reisezeit, Summe Verspätung, max. Verspätung, Überstunden | Input 2 |
| Pi | Permutation aller Jobs in J\_d (globale Reihenfolge) | Lösung 2 |
| Theta\[j\] | Paar (c1, c2) der Kräfte für Job j; c2 nur bei q\[j\] = 2 | Lösung 2 |
| mu\[k\] | Verkehrsmittel von Kraft k am Tag | Lösung 2 |
| s\[j,k\], R\[k\] | Servicebeginn von k bei j; Route von k | Output 2 |
| TT\[k\], tard\[j,k\], OT\[k\] | Reisezeit, Verspätung, Überstunden | Output 2 (KPIs) |

## Schritt 0: Datenaufbereitung

Schritt 0 macht aus den Rohdaten die Jobs je Wochentag, die Reisezeitmatrizen und den Personalbedarf r\[d,t\] für Schritt 1. Er läuft einmal; Ergebnisse als CSV oder JSON speichern (das JSON-Format von Ceschia eignet sich als Vorlage für Schritt 2).

```text
ALGORITHMUS 0: DATENAUFBEREITUNG
Eingabe : registos seniorbiz (Blätter Feb bis Mai), Gebietsliste, Depotadresse, beta, Parkzeit
Ausgabe : J[d] für alle d in D (mit loc, a, b, p, q, dmin, dmax), tau_car, tau_walk, r[d,t]

 1  rows <- alle Blätter einlesen; Datum vereinheitlichen; Uhrzeiten in Minuten ab 08:00
 2  entferne Zeilen mit Patient = 0 oder ohne Datum
 3  dur <- Abfahrt - Ankunft
 4  setze dur <- NA, falls Abfahrt fehlt oder dur nicht in [3, 120]          // A9
 5  // Besuche bilden: Zeilen mit gleichem (Patient, Datum) und Ankunft max. 10 min auseinander
 6  visits <- gruppiere rows; ncg[v] <- Anzahl verschiedener Kräfte in Besuch v
 7  slot[v] <- Morgen (< 11:00) | Mittag (< 14:30) | Nachmittag (< 17:00) | Abend
 8  FÜR JEDES (Patient i, Wochentag d, Slot g):
 9      freq <- #Tage mit Besuch in (i, d, g) / #Tage mit Wochentag d im Datensatz
10      WENN freq >= 0,5 DANN                                                // A7
11          erzeuge Job j; loc[j] <- Adresse(i)
12          m <- Median der Ankunftszeiten in (i, d, g)
13          a[j] <- max(0, m - 30);  b[j] <- min(720, m + 30)                 // A8
14          p[j] <- Median(dur in (i, d, g)), falls vorhanden, sonst 28       // A9
15          q[j] <- 2, falls Anteil(ncg >= 2) >= 0,5, sonst 1                 // A10
16          dmin[j] <- 0;  dmax[j] <- 0                                      // gleichzeitig
17          J[d] <- J[d] + {j}
18  FÜR JEDEN Patienten i: Adresse(i) <- zufällige Wohnadresse im Gebiet(i)    // A11
19  tau_car, tau_walk <- OSRM/Maps für alle Paare aus {Depot} + Adressen     // A12
20  tau_car[u,v] <- tau_car[u,v] + Parkzeit       für alle u != v
21  FÜR alle u, v im selben Gebiet: tau_car[u,v] <- min(tau_car[u,v], tau_walk[u,v])
22  tau_bar <- mittlere Reisezeit zu den 3 nächsten Nachbarn (Modusmix V / |K_d|)
23  // Personalbedarf je Slot                                                // A18
24  load[d,t] <- 0 für alle d, t
25  FÜR JEDES d in D, j in J[d]:
26      w <- q[j] * (p[j] + tau_bar)                                         // Arbeitsminuten
27      verteile w gleichmäßig auf alle Slots t, die [a[j], b[j] + p[j]] schneiden
28  r[d,t] <- ceil(beta * load[d,t] / 30)
29  r[d,t] <- max(r[d,t], max{ q[j] : j in J[d] aktiv in Slot t })          // Doppelbesuche
30  RETURN J, tau_car, tau_walk, r
```

## Schritt 1: Deterministisches Schichtplanungsmodell

Schritt 1 ist ein kleines MILP mit 10 · 7 · 2 = 140 Binärvariablen, das PuLP mit CBC in Sekunden löst. Es deckt den Bedarf r\[d,t\] möglichst gut ab; Unterdeckung ist teuer, Überdeckung billig. Weil u\[d,t\] jede Lücke auffängt, ist das Modell immer zulässig, solange (N3) mit avail vereinbar ist.

Zielfunktion (Z1):

```latex
\min \; \sum_{d \in D} \sum_{t \in T} \left( c_u \, u_{d,t} + c_o \, o_{d,t} \right)
```

Nebenbedingungen:

```latex
\begin{aligned}
& \sum_{s \in S} x_{k,d,s} \le \mathit{avail}_{k,d} && \forall k \in K,\ d \in D && \text{(N1) max. eine Schicht pro Tag} \\
& \sum_{k \in K} \sum_{s \in S} \mathit{cov}_{s,t} \, x_{k,d,s} + u_{d,t} - o_{d,t} = r_{d,t} && \forall d \in D,\ t \in T && \text{(N2) Bedarfsdeckung} \\
& n^{\min}_k \le \sum_{d \in D} \sum_{s \in S} x_{k,d,s} \le n^{\max}_k && \forall k \in K && \text{(N3) Vertrag, A4} \\
& \sum_{d \in \{6,7\}} \sum_{s \in S} x_{k,d,s} \le 1 && \forall k \in K && \text{(N4) Wochenende, optional} \\
& x_{k,d,s} \in \{0,1\}, \quad u_{d,t},\, o_{d,t} \ge 0
\end{aligned}
```

(N4) verteilt die Wochenenddienste fair: rund 3 Kräfte pro Wochenendtag (Daten) ergeben 6 Dienste, die 10 Kräfte mit je höchstens einem Dienst abdecken können. Eine Ruhezeit-Restriktion entfällt (A3).

```text
ALGORITHMUS 1: SCHICHTPLANUNG
Eingabe : r[d,t], cov[s,t], avail[k,d], n_min[k], n_max[k], c_u, c_o, Zeitlimit
Ausgabe : x*[k,d,s]; für jeden Tag d: K_d und Schichtfenster e[k], l[k]

 1  model <- neues MILP (z. B. PuLP)
 2  Variablen x[k,d,s] binär; u[d,t] >= 0; o[d,t] >= 0
 3  Zielfunktion (Z1); Nebenbedingungen (N1) bis (N4)
 4  löse model mit CBC oder Gurobi und Zeitlimit
 5  WENN unzulässig: (N4) entfernen bzw. n_min senken, protokollieren
 6  FÜR JEDES d in D:
 7      K_d <- { k : Summe_s x*[k,d,s] = 1 }
 8      FÜR JEDES k in K_d mit x*[k,d,s] = 1:
 9          e[k] <- Beginn(s);  l[k] <- Ende(s)       // F: 0 bis 480, S: 240 bis 720
10  Unterdeckung U <- Summe u*[d,t]                  // KPI: reicht das Personal?
11  RETURN x*, {K_d, e, l}, U
```

## Schritt 2: Tägliche Tourenplanung mit Multi-Neighborhood SA

Schritt 2 übernimmt Repräsentation (Pi, Theta), Decoder, die Nachbarschaften MovePatient (MP), SwapPatients (SP), InRouteSwap (IRS) und die SA-Steuerung aus Ceschia et al. (2024) und ergänzt vier Elemente für APOIO. Er läuft für jeden Tag d unabhängig.

| Element | Ceschia et al. (2024) | Unsere Anpassung |
| --- | --- | --- |
| Knoten | 1 Patient = 1 Zeitfenster | 1 Job = 1 Besuch; mehrere Jobs pro Patient (A6) |
| Start der Kräfte | alle bei t = 0 am Depot | Schichtbeginn e\[k\] aus Schritt 1 (A14) |
| Tourende | offen | Schichtende l\[k\], Überstunden OT\[k\] bestraft (A14) |
| Zulässigkeit | Skill-Kompatibilität | Elig(j) über Schicht und Zeitfenster (A15) |
| Verkehrsmittel | nur eine Reisezeitmatrix | mu\[k\] in {car, walk}, höchstens V Autos (A12, A13) |
| Nachbarschaften | MP, SP, IRS | zusätzlich ChangeMode (A20) |
| Zielfunktion | Reisezeit, Summe und Maximum Verspätung | zusätzlich Überstunden (A16) |

Zielfunktion für Tag d:

```latex
f(\Pi,\Theta,\mu) = w_1 \sum_{k \in K_d} TT_k \;+\; w_2 \sum_{j \in J_d} \sum_{k \in \Theta_j} \mathit{tard}_{j,k} \;+\; w_3 \max_{j,k} \mathit{tard}_{j,k} \;+\; w_4 \sum_{k \in K_d} OT_k
```

```latex
\mathit{tard}_{j,k} = \max\{0,\; s_{j,k} - b_j\}, \qquad OT_k = \max\{0,\; \mathit{ret}_k - l_k\}, \qquad \mathit{Elig}(j) = \{ k \in K_d : e_k \le b_j,\; a_j + p_j \le l_k \}
```

### 2a Decoder (Scheduling-Prozedur)

Der Decoder baut aus (Pi, Theta, mu) deterministisch alle Routen und Startzeiten, wie in Ceschia Abschnitt 4.1, mit Schichtbeginn, Modus und Überstunden.

```text
FUNKTION DECODE(Pi, Theta, mu)
 1  FÜR JEDES k in K_d: time[k] <- e[k]; pos[k] <- 0 (Depot); TT[k] <- 0; R[k] <- []
 2  FÜR i <- 1 BIS |J_d|:
 3      j <- Pi[i];  (c1, c2) <- Theta[j]
 4      arr1 <- time[c1] + tau_mu[c1][pos[c1], loc[j]]
 5      s1 <- max(a[j], arr1)                       // Warten erlaubt, früher Beginn nicht
 6      WENN q[j] = 2:
 7          arr2 <- time[c2] + tau_mu[c2][pos[c2], loc[j]]
 8          s2 <- max(s1 + dmin[j], arr2)
 9          WENN s2 > s1 + dmax[j]: s1 <- s2 - dmax[j]   // c1 wartet; bei dmin = dmax = 0 gilt s1 = s2
10      FÜR JEDES (c, s) in {(c1, s1), (c2, s2)}   (nur c1, falls q[j] = 1):
11          TT[c] <- TT[c] + tau_mu[c][pos[c], loc[j]]
12          tard[j,c] <- max(0, s - b[j])
13          time[c] <- s + p[j];  pos[c] <- loc[j];  R[c].append((j, s))
14  FÜR JEDES k in K_d:                            // Rückfahrt zum Depot
15      TT[k] <- TT[k] + tau_mu[k][pos[k], 0]
16      ret[k] <- time[k] + tau_mu[k][pos[k], 0]
17      OT[k] <- max(0, ret[k] - l[k])              // leere Route: ret = e[k], OT = 0
18  cost <- w1*Summe(TT) + w2*Summe(tard) + w3*Max(tard) + w4*Summe(OT)
19  RETURN cost, R, s, KPIs
```

### 2b Startlösung

```text
FUNKTION INITIAL()
 1  Pi <- zufällige Permutation von J_d             // wie Ceschia; Variante: nach a[j] sortiert
 2  FÜR JEDES j in J_d:
 3      WENN |Elig(j)| < q[j]: Elig(j) <- K_d; markiere j als kritisch   // Signal für Schritt 3
 4      Theta[j] <- q[j] verschiedene zufällige Kräfte aus Elig(j)
 5  mu[k] <- car für min(V, |K_d|) zufällige k, sonst walk
 6  RETURN (Pi, Theta, mu)
```

### 2c Zufälliger Zug aus MP, SP, IRS und CM

```text
FUNKTION RANDOM_MOVE(Pi, Theta, mu)
 1  z <- Zufallszahl in [0, 1)
 2  WENN z < sigma_SP:                                         // SwapPatients
 3      wähle j1 != j2 mit q[j1] = q[j2];  CS <- zufällig in {F, T}
 4      tausche Positionen von j1 und j2 in Pi und ihre Kräfte in Theta (CS = T: über Kreuz)
 5      verwerfen, falls eine Kraft nicht in Elig ihres neuen Jobs liegt
 6  SONST WENN z < sigma_SP + sigma_IRS:                       // InRouteSwap
 7      wähle k mit |R[k]| >= 2 und Routenpositionen p1 < p2
 8      tausche die globalen Positionen der beiden Jobs in Pi (Theta bleibt)
 9  SONST WENN z < sigma_SP + sigma_IRS + sigma_CM UND |K_d| > V:   // ChangeMode (neu)
10      wähle k1 mit mu[k1] = car und k2 mit mu[k2] = walk; tausche mu[k1] und mu[k2]
11  SONST:                                                     // MovePatient (Hauptnachbarschaft)
12      wähle j, neue Position i in {1..|J_d|}, c1 in Elig(j), c2 in Elig(j) ohne c1 (falls q[j] = 2)
13      verschiebe j in Pi an Position i; Theta[j] <- (c1, c2)
14      verwerfen, falls Nullzug (i, c1, c2 unverändert)
15  RETURN Nachbarlösung
```

### 2d Simulated Annealing

Parameter nach Ceschia Tabelle 3: T0 = 6,11; Tf = 0,13; alpha = 0,9863; rho = 0,063; sigma\_SP = sigma\_IRS = 0,04. Die Anzahl Samples je Temperaturstufe folgt aus der festen Gesamtzahl I:

```latex
N_s = \frac{I}{\log(T_f / T_0) \,/\, \log \alpha}
```

```text
ALGORITHMUS 2: MULTI-NEIGHBORHOOD SA FÜR TAG d
Eingabe : J_d, K_d, e, l, tau_car, tau_walk, V, w1..w4, T0, Tf, alpha, rho, I, sigma_SP, sigma_IRS, sigma_CM, seed
Ausgabe : beste Lösung (Pi*, Theta*, mu*), Routen R*, Startzeiten s*, KPIs

 1  phi <- tau_bar_d / 18;  T0 <- phi * T0;  Tf <- phi * Tf      // Skalierung, A19
 2  Ns <- I / (log(Tf / T0) / log(alpha))
 3  sol <- INITIAL();  f <- DECODE(sol);  best <- sol;  fbest <- f
 4  T <- T0;  it <- 0
 5  SOLANGE it < I:
 6      sampled <- 0;  accepted <- 0
 7      SOLANGE sampled < Ns UND accepted < rho * Ns UND it < I:   // Cut-off
 8          neu <- RANDOM_MOVE(sol);  fneu <- DECODE(neu)
 9          Delta <- fneu - f
10          WENN Delta <= 0 ODER Zufall() < exp(-Delta / T):          // Metropolis
11              sol <- neu;  f <- fneu;  accepted <- accepted + 1
12              WENN f < fbest: best <- sol;  fbest <- f
13          sampled <- sampled + 1;  it <- it + 1
14      T <- alpha * T                                             // geometrische Abkühlung
15      L_rest <- max(1, log(Tf / T) / log(alpha))
16      Ns <- (I - it) / L_rest              // gesparte Iterationen auf restliche Stufen verteilen
17  RETURN best, DECODE(best)
```

Implementierungshinweis: Ceschia nutzt eine inkrementelle Delta-Bewertung. Bei rund 65 Jobs reicht in Python zunächst ein vollständiger DECODE je Zug; für 10^6 Iterationen kann numba helfen.

## Schritt 3: Rückkopplung und Hauptprogramm

Das Hauptprogramm verbindet alle Schritte; mit maxIter = 1 ist es ein reines Sequenzverfahren ohne Rückkopplung. Mit Rückkopplung erhöht es den Bedarf r\[d,t\] in den Slots, in denen Schritt 2 Probleme meldet, und plant die Schichten neu. Bleibt danach Unterdeckung in Schritt 1, reichen 10 Kräfte nicht aus: das ist selbst ein Ergebnis für APOIO.

```text
ALGORITHMUS 3: GESAMTABLAUF
Eingabe : Rohdaten, Ressourcen (K, V), Parameter aller Stufen,
          Schwellen theta_tard (z. B. max. Verspätung 15 min), theta_OT (z. B. 30 min je Kraft),
          maxIter (z. B. 5), Anzahl SA-Läufe R (z. B. 10, wie bei Ceschia)
Ausgabe : Wochenplan = Schichtplan x* + Routen je Tag, KPI-Bericht

 1  (J, tau_car, tau_walk, r) <- DATENAUFBEREITUNG()                    // Schritt 0
 2  FÜR iter <- 1 BIS maxIter:
 3      (x*, {K_d, e, l}, U) <- SCHICHTPLANUNG(r)                       // Schritt 1
 4      FÜR JEDES d in D:                                              // Schritt 2, parallelisierbar
 5          FÜR seed <- 1 BIS R:  Lösung_seed <- SA(J_d, K_d, e, l, tau, seed)
 6          (best_d, R_d, KPI_d) <- beste der R Lösungen
 7      kritisch <- {}
 8      FÜR JEDES d in D, j in J_d:                                    // Schritt 3
 9          WENN max_k tard[j,k] > theta_tard ODER j als kritisch markiert:
10              kritisch <- kritisch + {(d, t) : t überdeckt [a[j], b[j]]}
11      FÜR JEDES d in D, k in K_d mit OT[k] > theta_OT:
12          kritisch <- kritisch + {(d, t) : t im letzten Slot der Schicht von k}
13      WENN kritisch leer: STOPP
14      FÜR JEDES (d, t) in kritisch: r[d,t] <- r[d,t] + 1
15  RETURN x*, {R_d}, {KPI_d}, U
```

KPIs für Bericht und Präsentation: Reisezeit gesamt und je Kraft, Summe und Maximum der Verspätung, Überstunden, Auslastung je Kraft (Service plus Reise geteilt durch Schichtlänge), Wartezeit, Anteil Autofahrten, Unterdeckung U aus Schritt 1. Als Benchmark eignet sich der beobachtete Plan aus den Daten (gleicher Wochentag).

## Ausblick Challenge 2 und offene Fragen

Für den Monatsplan bleibt die Struktur gleich: der Wochenplan wird zur Basislösung, jede Störung ändert nur die Eingaben eines Tages, und SA startet warm aus der Basislösung statt zufällig.

| Störung | Änderung der Eingabe |
| --- | --- |
| Ausfall einer Kraft am Morgen | k aus K\_d entfernen; nur Schritt 2 für Tag d neu |
| Arzttermin (Vorwoche bekannt) | Job j verschieben (neues Zeitfenster) oder entfernen |
| Absage am Morgen | Job j aus J\_d entfernen |
| Zustand verschlechtert | q\[j\] <- 2 |
| Fahrzeugpanne | V <- V - 1 |

Planstabilität kommt als zusätzlicher Term in die Zielfunktion von Schritt 2 (und analog in Schritt 1 gegenüber x^base):

```latex
w_5 \sum_{j \in J_d} \mathbb{1}\!\left[\Theta_j \ne \Theta_j^{\text{base}}\right]
```

Offene Fragen an das Team bzw. die Professorinnen (die Antworten ersetzen die genannten Annahmen):

1. Gibt es echte Zeitfenster und Pflegestufen (autonom, semi-abhängig, abhängig, bettlägerig) je Patient? Dann entfallen A8 und A10.
2. Fahren die Kräfte in festen Zweierteams mit einem Auto? Dann wären in Schritt 2 Teams statt Einzelpersonen die Ressourcen (ändert A13).
3. Wo liegt der Sitz von APOIO, und beginnt jede Schicht dort? (A11, A14)
4. Haben alle Kräfte 40-h-Verträge, und gibt es Regeln für Wochenenden und Pausen? (A4, A5, N4)
5. Sind alle Kräfte gleich qualifiziert? (A2)

## Quellen

- Ceschia, S., Di Gaspero, L., Rosati, R. M., Schaerf, A. (2024): Multi-Neighborhood Simulated Annealing for the Home Healthcare Routing and Scheduling Problem. Preprint, [doi:10.21203/rs.3.rs-4086164/v1](https://doi.org/10.21203/rs.3.rs-4086164/v1); Code und Instanzen: [github.com/iolab-uniud/hhcrsp](https://github.com/iolab-uniud/hhcrsp)
- Ramos, T., Marques, I. (2026): MEGI POL Project 2026/2027 (Aufgabenstellung APOIO), Projektdatei
- registos seniorbiz\_anonimizado.xlsx (Februar bis Mai 2026), Projektdatei
