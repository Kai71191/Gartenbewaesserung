# Gartenbewässerung für Home Assistant

Custom Integration für bis zu drei Bewässerungskreise: Zeitplan, Wetterfreigabe, Verbrauchsmessung, Warteschlange und Störungsspeicher. Dazu kommen zwei Wasserbehälter, auf Wunsch ein dritter, mit eigener Füllstandsrechnung und das Umpumpen zwischen ihnen. Alles wird über die Oberfläche eingerichtet, läuft lokal und braucht keine zusätzlichen YAML-Automatisierungen oder Helfer.

Benötigt Home Assistant 2026.10 oder neuer. Getestet mit 2026.10.4 und 2026.12.3.

> **Es gibt keinen Trockenlaufschutz über den Füllstand.** Auch bei leerem Fass laufen Bewässerung und Umpumpen weiter. Sichere die Pumpe am Gerät ab. Mit einem Verbrauchssensor hilft zusätzlich „Störung ohne Durchfluss nach“: Kommt kein Wasser mehr, stoppt die Pumpe nach der eingestellten Zeit.
>
> **Fällt der Server aus, kann niemand mehr eine laufende Pumpe ausschalten.** Stelle am Pumpenschalter selbst eine maximale Einschaltdauer ein (bei Shelly zum Beispiel „Auto-Off“), etwas länger als die maximale Sicherheitslaufzeit des Kreises oder die längste Dauer des Umpumpens.

## Installation

### Über den Marketplace

1. **Einstellungen > Marketplace** öffnen und oben rechts **Über Link hinzufügen** wählen.
2. `https://github.com/Kai71191/Gartenbewaesserung` einfügen und hinzufügen. Dafür muss der Marketplace mit GitHub verbunden sein.
3. „Gartenbewässerung“ installieren und Home Assistant neu starten.
4. **Einstellungen > Geräte & Dienste > Integration hinzufügen** öffnen und „Gartenbewässerung“ auswählen.

Neue Versionen erscheinen im Marketplace als Update. Bei selbst hinzugefügten Repositorys sucht er nur etwa alle zwei Tage danach. Sofort geht es im Menü des Eintrags mit **Informationen aktualisieren**. Nach einem Update Home Assistant neu starten.

In Home Assistant 2026.10 heißt der Marketplace noch HACS.

### Von Hand

Den Ordner `custom_components/gartenbewaesserung` nach `/config/custom_components/` kopieren und Home Assistant neu starten. Für ein Update den Ordner ersetzen.

Einstellungen und Verbrauchswerte bleiben bei jedem Update erhalten. Das eingebaute Dashboard erneuert sich mit, ein selbst eingefügtes nicht.

### Vorhandene Automationen ablösen

Schalten bisher eigene Automationen dieselben Pumpen und Ventile, schalte sie vor der Nutzung ab. Sonst steuern beide dieselben Geräte.

## Konfiguration

Die Einrichtung führt durch elf Seiten. Später erreichst du jede Seite einzeln über **Einstellungen > Geräte & Dienste > Gartenbewässerung > Zahnrad**. Beim Speichern lädt die Integration neu und beendet dabei laufende Vorgänge kontrolliert.

| Seite | Was du brauchst |
|:--|:--|
| Allgemein | Verwendete Kreise, Warteschlange, Schaltverzögerungen. Die übrigen Vorgaben passen meistens. |
| Wetter | Entitäten für Höchsttemperatur, Regen heute, Regen morgen und optional Regen der letzten 24 Stunden. Sensoren und Zahlen-Helfer (`input_number`) funktionieren. |
| Wasserautomatik | Nur im Zahnrad-Menü, zuerst ausgeschaltet. Dauer nach Temperatur und Sonnenstunden. |
| Wasserbehälter 1 und 2 | Kapazität, aktueller Inhalt, Warnschwelle, Füllstandssensoren mit Schaltpunkt in Litern und Geräte, die bei vollem Fass ausgehen. Optional ein echter Füllstandsmesser (l, m³ oder %). |
| Weiterer Wasserbehälter | Nur im Zahnrad-Menü. Fass ohne Sensoren mit eigener Pumpe, siehe [Umpumpen](#umpumpen). |
| Tanks füllen durch Regen | Nur im Zahnrad-Menü, zuerst ausgeschaltet. Regenmesser und Dachfläche je Fass. |
| Kreis 1 bis 3 | Pumpe, bis zu drei Ventile, Fass, aus dem das Wasser stammt, Zeitplan, Verbrauchssensor, Sicherheitsgrenzen, eigene Wettergrenzwerte. |
| Umpumpen 1 und 2 | Richtung, Pumpe, bis zu drei Ventile, längste Dauer, Verbrauchssensor, automatischer Start. Ohne Pumpe bleibt die Funktion ungenutzt. |
| Tageszähler auffrischen | Uhrzeit und Ventile, nur für Zähler mit verzögertem Zurücksetzen. |
| Benachrichtigungen | Empfänger und Ereignisse für Push, Durchsage und Meldung in Home Assistant. |

Nach der Einrichtung stehen alle Kreise auf **Manuell**. Teste zuerst Start und Stopp von Hand und stelle danach auf **Automatik** um.

Diese Werte lassen sich auch direkt über Entitäten ändern, ohne einen laufenden Vorgang zu beenden: Freigabe, Betriebsart, Bewässerungsdauer, Mindestzeit, Etappen und ihre Pause, Wasserautomatik, Regen und Dachfläche, Bewässerungstage je Kreis, Wetterprüfungen und ihre Grenzwerte, Füllstandswarnung, längste Dauer und automatischer Start des Umpumpens. Eine neue Dauer gilt ab dem nächsten Start.

### Verbrauchssensor

| Messverfahren | Passende Entität |
|:--|:--|
| Wasserzähler | Fortlaufender Zähler in l oder m³ |
| Tageszähler | Menge des Tages, die um Mitternacht wieder bei null beginnt |
| Durchflusssensor | Momentanwert in l/min, l/h oder m³/h |
| Impulszähler | Zahl der Impulse, dazu „Liter pro Impuls“ |

Meldet dein Zähler nur alle 60 Sekunden, stelle „Störung ohne Durchfluss nach“ deutlich höher ein, zum Beispiel auf 150 Sekunden. Sonst entsteht eine Störung, obwohl Wasser fließt.

Beim Tageszähler merkt sich die Integration den Stand beim Start und rechnet daraus die Liter dieses Vorgangs. Springt der Zähler mittendrin auf null, zählt die Menge ab dort weiter. Zeigt er beim Start noch den Stand von gestern, zählt der erste neue Wert ganz, sofern so viel Wasser in der Zeit überhaupt fließen kann. Helfer sind dafür nicht nötig.

**Tageszähler auffrischen:** Manche Ventile melden den zurückgesetzten Zähler erst beim nächsten Schalten. Die Integration öffnet sie deshalb nachts kurz, ohne eine Pumpe einzuschalten. Ventile, die gerade offen oder in Benutzung sind, lässt sie aus. Schließt eines nicht, wiederholt sie den Befehl alle 30 Sekunden und meldet es, auch über einen Neustart hinweg.

### Benachrichtigungen

| Weg | Besonderheit |
|:--|:--|
| Push | Vollständiger Text an Smartphones oder andere Empfänger |
| Durchsage | Ein Satz an Lautsprecher, nur im eingestellten Zeitraum |
| Meldung in Home Assistant | Unter Benachrichtigungen in der Seitenleiste |

Jeder Weg hat eine eigene Auswahl an Ereignissen.

### Kreise abwählen und zuschalten

Unter **Allgemeine Einstellungen > Verwendete Kreise** legst du fest, welche Kreise es gibt. Ein abgewählter Kreis startet nie und verschwindet aus dem Dashboard, dem Zahnrad-Menü und den Geräten. Läuft er gerade, wird er vorher beendet. Seine Angaben und Verbrauchswerte bleiben gespeichert, sein bisheriger Verbrauch zählt weiter zur Gesamtsumme.

Schaltest du einen Kreis zum ersten Mal zu, richte danach im Zahnrad-Menü seine Seite ein.

Beim Update von einer Version vor 1.5 sind alle Kreise ausgewählt, bei denen eine Pumpe eingetragen ist.

### Bild je Kreis

Auf der Seite eines Kreises wählst du unter **Bild für das Dashboard** ein JPG, PNG oder GIF aus. Danach öffnet sich derselbe Dialog wie beim Bild einer Person: Rahmen verschieben und an den Ecken größer oder kleiner ziehen, mit dem Mausrad oder zwei Fingern zoomen, dann zuschneiden. Der Rahmen hat das Format des Banners, du siehst also genau, was im Dashboard erscheint.

Bleibt das Feld nach der Installation oder einem Update leer, lade die Seite oder App einmal neu.

Die Integration speichert eine verkleinerte Kopie im Ordner `gartenbewaesserung_bilder` der Konfiguration. Ersetzte Bilder löscht sie.

## Dashboard

Die Integration legt ihr Dashboard selbst an. Nach der Einrichtung steht es in der Seitenleiste, unter dem Namen aus den allgemeinen Einstellungen, und wird bei Updates mit erneuert. Es nutzt nur native Karten.

- **Nicht gewünscht:** In den allgemeinen Einstellungen „Dashboard in der Seitenleiste“ ausschalten.
- **Karten ändern:** Das eingebaute Dashboard lässt sich nicht bearbeiten. Lege dafür ein eigenes an:

1. **Einstellungen > Dashboards > Dashboard hinzufügen > Neues Dashboard von Grund auf**.
2. Dashboard öffnen, Stift antippen, im Drei-Punkte-Menü den **Raw-Konfigurationseditor** öffnen.
3. Inhalt durch den Text aus `dashboard/gartenbewaesserung.yaml` ersetzen und speichern.

Die Entity-IDs sind bei jeder Einrichtung gleich, egal wie deine Kreise heißen. Überschriften und Fassnamen kommen aus der Integration. Die Fässer erscheinen in der Übersicht als schmale Zeile mit Balken, bei niedrigem Füllstand rot. Darunter steht je Umpumpvorgang ein Schalter mit Restzeit und Menge. Der „Wasserweg“ zeigt, welche Pumpe läuft und welche Ventile offen sind. Er liest den gemeldeten Zustand der Geräte und zeigt deshalb auch, was von Hand oder durch andere Automationen eingeschaltet ist, soweit das Gerät in der Integration eingetragen ist.

**Einstellungen.** Die zweite Seite enthält alles aus dem Zahnrad-Menü: Kreise, Fässer und Umpumpen, Automatik (Wetter, Wasserautomatik, Regen) und System (Allgemein, Tageszähler, Benachrichtigungen). Jede Kachel nennt kurz den Stand, ein Tipp öffnet alle Werte zum Ändern.

- Neu Eingerichtetes erscheint von selbst, nicht Eingerichtetes bleibt weg. Einen optionalen Grenzwert trägst du zum ersten Mal im Zahnrad-Menü ein.
- Änderungen wirken sofort und beenden, anders als im Zahnrad-Menü, keinen laufenden Vorgang. Unpassende Werte werden abgelehnt, etwa eine Sicherheitslaufzeit unter der Bewässerungsdauer.
- Mehrere Startzeiten trennst du durch Komma: `05:15, 19:00`. Ein leeres Feld heißt: kein geplanter Start.
- Geräte, Sensoren, Namen, Bilder und Empfänger änderst du nur im Zahnrad-Menü. Die Seiten zeigen, was dort ausgewählt ist, samt aktuellem Wert. Die Schaltfläche „Einstellungen der Integration“ führt direkt dorthin.

## Betriebsarten

| Betriebsart | Zeitplan | Start von Hand |
|:--|:-:|:-:|
| Automatik | ja | ja |
| Manuell | nein | ja |
| Aus | nein | nein |

- Der Wechsel auf „Aus“ beendet jede laufende Bewässerung des Kreises.
- Der Wechsel von „Automatik“ auf „Manuell“ beendet eine automatisch gestartete, aber keine von Hand gestartete Bewässerung.

## Freigabelogik

Ein automatischer Start braucht alle aktivierten Kriterien. Sie werden zum geplanten Zeitpunkt geprüft und noch einmal unmittelbar vor dem Öffnen der Ventile, auch nach einer Wartezeit in der Warteschlange.

| Kriterium | Erfüllt, wenn | Von Hand übergehbar |
|:--|:--|:-:|
| Globale Freigabe | Hauptschalter an | nein |
| Betriebsart | „Automatik“, von Hand auch „Manuell“ | nein |
| Wochentag | im Kreis ausgewählt | ja |
| Temperatur | Prognose **über** dem Grenzwert | ja |
| Niederschlag heute, morgen, letzte 24 h | Wert **unter** dem Grenzwert | ja |
| Keine Störung | keine gespeicherte Störung | nein |
| Pumpe und Ventile bereit | alle erreichbar, Pumpe nicht schon eingeschaltet | nein |

- Fehlt der Wert einer aktivierten Prüfung, startet nichts. Deaktivierte Prüfungen blockieren nie und erscheinen als „Nicht berücksichtigt“.
- Der Sensor **Sperrgrund** zeigt alle zutreffenden Gründe. Das Attribut `kriterien` enthält jedes Kriterium mit Bewertung, Wert und Grenzwert.
- **Nächster Start** zeigt den geplanten Termin, unabhängig vom Wetter.
- Ein ausgefallener Termin wird nicht nachgeholt.

## Ablauf und Sicherheit

**Einschalten:** Freigabe prüfen, Ventile öffnen, Bestätigung abwarten, 1 Sekunde warten, Pumpe einschalten, Laufzeit und Verbrauch starten.

**Ausschalten:** Pumpe aus, 1 Sekunde warten, Ventile schließen, Werte speichern. Diese Reihenfolge gilt bei jedem Ende: Zeitablauf, Stopp, Störung, Betriebsartwechsel, Neuladen und Beenden von Home Assistant.

| Ereignis während der Bewässerung | Reaktion |
|:--|:--|
| Pumpe oder Ventil nicht erreichbar | Nach der Toleranzzeit beenden, Störung |
| Ventil schließt unerwartet | Sofort beenden, Störung |
| Pumpe wird außerhalb der Integration ausgeschaltet | Ventile schließen, Vorgang abgebrochen |
| Kein, zu hoher oder zu niedriger Durchfluss | Nach Anlauf- und Toleranzzeit beenden, Störung |
| Maximale Wassermenge oder Laufzeit überschritten | Beenden, Störung |
| Verbrauchssensor fällt aus | Beenden und Störung nur, wenn eine Grenze davon abhängt, sonst Messung als unvollständig markieren |

**Störungen** bleiben auch über Neustarts gespeichert, bis du sie quittierst oder die eingestellte Zeit für die automatische Rücksetzung abläuft.

**Lässt sich die Pumpe nicht ausschalten,** meldet die Integration eine Störung, schließt die Ventile und wiederholt den Ausschaltbefehl alle 30 Sekunden. Quittieren geht erst, wenn das Ausschalten bestätigt ist.

**Nach einem Neustart** prüft die Integration zuerst alle Pumpen, dann alle Ventile und schaltet ab, was noch läuft. Auf Geräte, die später laden, wartet sie nach dem Start bis zu zwei Minuten. Danach entsteht eine Störung. Bis zum Ende der Prüfung startet nichts. Unterbrochene Vorgänge gelten als abgebrochen und werden nicht fortgesetzt.

## In Etappen gießen

Mit **In Etappen gießen** steht die Pumpe nach jeder Minute, damit das Wasser einsickert. Voreingestellt sind 30 Sekunden Pause, möglich sind 5 Sekunden bis 10 Minuten. Der Schalter gilt je Kreis und ab dem nächsten Start.

- Nur die Pumpe schaltet. Die Ventile bleiben während der Pausen offen.
- Die Pausen kommen zur Dauer dazu: 15 Minuten mit 30 Sekunden Pause dauern insgesamt 22 Minuten. Restzeit und Ende rechnen sie mit ein.
- Nach der letzten Etappe folgt keine Pause.
- Sicherheitslaufzeit, „Dauer letzter Vorgang“ und die Wartezeit bei fehlendem Durchfluss zählen nur die Zeit, in der die Pumpe laufen soll.
- Geht die Pumpe zur Pause nicht aus oder schließt ein Ventil, endet der Vorgang mit einer Störung.
- Mit Leitungswasser läuft es ohne Pausen, weil dafür die Ventile schließen müssten.

## Wasserautomatik

Verlängert oder verkürzt die eingestellte Dauer nach Temperatur und Sonnenstunden. Beides hat einen eigenen Schalter und ist zuerst aus. Die Einstellungen gelten für alle Kreise und stehen im Dashboard unter „Einstellungen“ und im Zahnrad-Menü.

| Einfluss | Normale Dauer bei | Änderung |
|:--|:--|:--|
| Temperatur | 20 °C | 5 % je Grad |
| Sonnenstunden | 8 Stunden | 5 % je Stunde |

Beispiel mit 10 Minuten eingestellter Dauer:

| Tag | Rechnung | Dauer |
|:--|:--|:--|
| 30 °C, 12 h Sonne | +50 % und +20 % | 17 Minuten |
| 20 °C, 8 h Sonne | unverändert | 10 Minuten |
| 16 °C, 4 h Sonne | −20 % und −20 % | 6 Minuten |

- **Mindestzeit:** Je Kreis einstellbar, voreingestellt 3 Minuten. Kürzer wird es nie, außer die eingestellte Dauer ist selbst kürzer.
- **Obergrenze** ist die maximale Sicherheitslaufzeit des Kreises. Ist eine maximale Wassermenge eingestellt, muss sie auch für die längste Dauer reichen, sonst entsteht eine Störung.
- **Nur geplante Starts** werden angepasst. Von Hand läuft es so lange wie eingestellt.
- **Fehlt ein Messwert,** ändert er nichts.
- Die Mindesttemperatur der Wetterfreigabe gilt weiter: Liegt sie bei 20 °C, startet an kühleren Tagen nichts automatisch, auch nicht verkürzt.

Die Temperatur kommt aus dem Bereich „Wetter“. Für die Sonnenstunden eignet sich die Vorhersage für heute in h, min oder s.

**Sinkt der Wert im Laufe des Tages,** weil der Wetterdienst nur die verbleibenden Stunden meldet, stört das nicht: Der Wert von 7 Uhr gilt bis Mitternacht, auch nach einem Neustart. Die Uhrzeit ist im Zahnrad-Menü einstellbar. Startet eine Bewässerung früher, zählt der Wert zum Zeitpunkt des Starts. Fehlt der Sensor um 7 Uhr, gilt der erste Wert innerhalb von zwei Stunden, danach ändern die Sonnenstunden an diesem Tag nichts.

Nicht geeignet ist ein Sensor, der die Stunden des Tages erst mitzählt. Er steht morgens bei null und würde die Dauer verkürzen.

## Warteschlange

Standardmäßig läuft immer nur ein Kreis. Überschneiden sich Termine, warten die anderen: höhere Priorität zuerst, sonst in der Reihenfolge der Anforderung. Nach der maximalen Wartezeit verfällt eine Anforderung.

Im gleichzeitigen Betrieb laufen Kreise mit gemeinsamem Zähler, gemeinsamer Pumpe oder gemeinsamem Ventil trotzdem nacheinander.

Eine Bewässerung hat Vorrang vor dem Umpumpen: Braucht sie dieselben Geräte, endet das Umpumpen zuerst. Ohne gemeinsame Geräte läuft beides nebeneinander.

## Fässer

Die Fässer beeinflussen keine Bewässerung. Weder ein leeres oder volles Fass noch ein ausgefallener oder widersprüchlicher Sensor sperrt oder stoppt einen Kreis.

**Eigene Füllstandsrechnung.** Ohne Füllstandsmesser rechnet die Integration vom eingetragenen Startwert aus weiter:

- Bewässerung verringert den Inhalt des Fasses, das beim Kreis unter „Wasser stammt aus“ steht.
- Umpumpen verringert das eine Fass und erhöht das andere um dieselbe Menge.
- Die Füllstandssensoren berichtigen den Wert, siehe unten.
- Regen erhöht den Inhalt, wenn du das einschaltest, siehe unten.
- Entnahmen mit der Gießkanne kennt die Rechnung nicht. Den Wert stellst du mit „Inhalt richtigstellen“ von Hand nach.

Ein Vorgang ohne Verbrauchssensor verändert den Inhalt nicht.

| Korrektur durch Sensoren | Wirkung am Beispiel eines Schaltpunkts bei 1250 l |
|:--|:--|
| Mindestens | Meldet der Sensor Wasser, sind es mindestens 1250 l |
| Mindestens und höchstens | Zusätzlich: Meldet er kein Wasser, sind es höchstens 1250 l |
| Keine Korrektur | Sensoren werden nur angezeigt |

**Regen einrechnen.** Im Zahnrad-Menü unter „Tanks füllen durch Regen“ wählst du den Regenmesser und je Fass die Dachfläche. Steigt der Regenmesser, steigt sofort auch der Füllstand: 1 mm auf 1 m² ist 1 Liter, bei 40 m² bringen 5 mm also 200 Liter.

- Schalter und Dachfläche gibt es je Fass, auch im Dashboard unter „Einstellungen“. Zuerst ist alles aus.
- Der Regenmesser muss die Menge des Tages in mm zählen. Wann er auf null springt, ist egal.
- Es zählt nur Regen ab dem Einrichten. Regen während eines Neustarts wird nachgeholt.
- Über die Kapazität hinaus steigt der Inhalt nicht, der Rest ist übergelaufen.
- Kommt weniger Wasser an als berechnet, etwa weil ein Teil verdunstet oder am Filter vorbeiläuft, trage eine kleinere Fläche ein.
- Für ein Fass mit echtem Füllstandsmesser gibt es die Funktion nicht, dort steckt der Regen schon im Messwert.

**Fass voll.** Meldet der oberste Sensor länger als die Wartezeit Wasser, gilt das Fass als voll. Dann endet das Umpumpen in dieses Fass, die Meldung geht hinaus, und die unter „Zusätzlich ausschalten“ eingetragenen Geräte gehen aus. Geräte, die eine laufende Bewässerung gerade braucht, bleiben an.

- **Füllstandswarnung:** Unter der Warnschwelle schaltet „Füllstand niedrig“ ein. Auf Wunsch kommt eine Benachrichtigung, erneut erst nach deutlichem Anstieg.
- **Plausibilität:** Gemeldet wird, wenn ein oberer Sensor Wasser erkennt, ein tieferer aber nicht, oder wenn ein gemessener Inhalt nicht zum Schaltpunkt passt. Der Widerspruch muss eine Minute bestehen.

## Umpumpen

Start und Stopp erfolgen über den Schalter `switch.gartenbewaesserung_umpumpen_1_aktiv` oder `_2_aktiv`. Mit „Automatisch starten“ beginnt der Vorgang von selbst, sobald das Ausgangsfass voll wird.

Es gilt dieselbe Reihenfolge wie bei der Bewässerung: Ventile vor Pumpe, beim Beenden Pumpe vor Ventilen. Das Umpumpen endet, wenn

- das Zielfass voll meldet,
- die längste Dauer erreicht ist,
- du den Schalter ausschaltest,
- eine Bewässerung dieselben Geräte braucht oder
- eine Störung auftritt.

Nicht möglich ist ein Start, wenn das Zielfass voll ist, sein Vollsensor keinen Wert liefert, Umpumpen in Gegenrichtung oder mit denselben Geräten läuft oder eine Störung gespeichert ist. Hat das Zielfass keinen Vollsensor, begrenzt nur die längste Dauer die Menge. Wetter, Wochentage und die globale Freigabe spielen keine Rolle.

**Fass bleibt voll.** Läuft bei Starkregen Wasser nach oder war der automatische Start gerade gesperrt, versucht es die Integration erneut: sofort, wenn die Sperre wegfällt, und fünf Minuten nach jedem Umpumpen. Nach sechs Versuchen ist Schluss, damit die Pumpe bei einem verklemmten Sensor nicht dauernd trocken läuft. Hast du das Umpumpen von Hand beendet, beginnt es erst wieder, wenn das Fass neu voll wird.

**Weiterer Wasserbehälter.** Für ein Fass ohne Sensoren, zum Beispiel an der Dachrinne, dessen Pumpe nur in ein anderes Fass fördert. Hinzufügen im Zahnrad-Menü mit „Weiteren Wasserbehälter hinzufügen“, danach folgt gleich die Pumpe. Im Dashboard erscheinen Füllstand und Schalter.

- Umgepumpt wird nur von Hand. Ein automatischer Start ist nicht möglich, weil kein Sensor „voll“ meldet.
- Das Umpumpen endet, wenn das Zielfass voll meldet, die längste Dauer erreicht ist oder du ausschaltest. Es darf neben dem übrigen Umpumpen und der Bewässerung laufen.
- Mit einer **Fördermenge** in l/min schätzt die Integration die Liter und ändert beide Füllstände. Sie zählt höchstens so viel, wie laut Rechnung im Fass ist. Ohne Fördermenge bleiben die Füllstände beim Umpumpen gleich.
- Einen Schwimmerschalter in der Pumpe kann die Integration nicht sehen. Schaltet er ab, bleibt der Schalter bis zum Ende der längsten Dauer an.

Nach dem Ausschalten wartet die Integration noch auf den letzten Zählerstand, voreingestellt 30 Sekunden. So lange steht „Aus, wartet auf Zählerstand“ im Dashboard. Kürzer stellst du das unter „Nachlauf der Messung“ ein.

## Leitungswasser

Sind die Fässer leer, bewässerst du mit Leitungsdruck: Handhahn umstellen und in der Übersicht **Leitungswasser** einschalten. Der Schalter bleibt auch nach einem Neustart an, bis du ihn ausschaltest.

Solange er an ist:

- Kreise laufen wie gewohnt, von Hand oder nach Zeitplan, öffnen aber nur ihre Ventile. Die Pumpe bleibt aus.
- Umpumpen ist gesperrt, auch der automatische Start bei vollem Fass.
- Läuft eine bei einem Kreis oder beim Umpumpen eingetragene Pumpe trotzdem an, etwa von Hand oder durch eine andere Automation, schaltet die Integration sie sofort wieder aus.
- Der Verbrauch zählt für den Kreis, der Inhalt der Fässer ändert sich nicht.
- Tageszähler werden nachts nicht aufgefrischt, weil dabei Wasser fließen würde.

Beim Umschalten in beide Richtungen endet alles, was gerade läuft. Ein Kreis ohne Ventil lässt sich mit Leitungswasser nicht starten. Die Dauer ist dieselbe wie im Fassbetrieb, obwohl der Durchfluss anders sein kann.

> **Leitungswasser geht nicht aus.** Fällt der Server während der Bewässerung aus, bleiben die Ventile offen. Stelle deshalb auch an den Ventilen eine maximale Öffnungsdauer ein, sofern sie das können.

## Entitäten

Muster: `sensor.gartenbewaesserung_<name>`, bei Kreisen `sensor.gartenbewaesserung_kreis_1_<name>`, bei Fässern `sensor.gartenbewaesserung_fass_1_<name>`, beim Umpumpen `sensor.gartenbewaesserung_umpumpen_1_<name>`.

### Je Kreis

| Entität | Bedeutung |
|:--|:--|
| `select…_betriebsart` | Aus, Automatik, Manuell |
| `number…_dauer` | Bewässerungsdauer in Minuten, in Schritten von 30 Sekunden, begrenzt durch die Sicherheitslaufzeit |
| `number…_mindestdauer` | Mindestzeit für die Wasserautomatik in Minuten |
| `switch…_wochentag_mo` bis `_so` | Bewässerungstage dieses Kreises |
| `switch…_etappen`, `number…_etappen_pause` | In Etappen gießen, Pause in Sekunden |
| `sensor…_naechste_dauer` | Dauer der nächsten Bewässerung nach den aktuellen Wetterwerten, Text im Attribut `anzeige` |
| `button…_starten`, `_stoppen`, `_verlaengern`, `_quittieren` | Bedienung |
| `sensor…_status` | Zustand der Ablaufsteuerung |
| `sensor…_sperrgrund` | Alle Sperrgründe, Einzelheiten in den Attributen |
| `sensor…_restzeit`, `_fortschritt`, `_ende` | Laufender Vorgang, Restzeit und Ende mit Pausen, alle 10 Sekunden aktualisiert, bei mehr als 10 Minuten Restzeit jede Minute |
| `sensor…_naechster_start` | Nächster geplanter Termin |
| `sensor…_verbrauch_aktuell`, `_verbrauch_letzter` | Aktueller und letzter Vorgang |
| `sensor…_verbrauch_heute`, `_verbrauch_monat`, `_verbrauch_jahr`, `_verbrauch_gesamt` | Summen, geeignet für das Energie-Dashboard |
| `sensor…_durchfluss`, `_durchfluss_mittel` | Aktuell und Durchschnitt in l/min |
| `sensor…_letzter_start`, `_letzter_abschluss`, `_letzte_dauer`, `_letztes_ergebnis` | Letzter Vorgang mit Grund, Datum und Uhrzeit als Text im Attribut `anzeige` |
| `binary_sensor…_laeuft`, `_freigabe`, `_stoerung` | Läuft, Automatik freigegeben, Störung |

### Zentral

| Entität | Bedeutung |
|:--|:--|
| `switch…_freigabe` | Globale Bewässerungsfreigabe |
| `switch…_leitungswasser` | Mit Leitungsdruck bewässern, alle Pumpen gesperrt |
| `switch…_temperatur_pruefen`, `_regen_heute_pruefen`, `_regen_morgen_pruefen`, `_regen_24h_pruefen` | Wetterprüfungen |
| `number…_temperatur_min`, `_regen_heute_max`, `_regen_morgen_max`, `_regen_24h_max` | Grenzwerte |
| `switch…_temperatur_anpassen`, `_sonne_anpassen` | Wasserautomatik ein- und ausschalten |
| `number…_temperatur_normal`, `_temperatur_schritt`, `_sonne_normal`, `_sonne_schritt` | Normalwert und Änderung in Prozent |
| `binary_sensor…_temperatur_erfuellt`, `_niederschlag_heute_erfuellt`, `_niederschlag_morgen_erfuellt`, `_niederschlag_24h_erfuellt` | Einzelne Kriterien, Bewertung im Attribut |
| `binary_sensor…_wetterfreigabe`, `_gesamtfreigabe` | Zusammenfassungen |
| `binary_sensor…_sammelstoerung` | Störung in mindestens einem Kreis oder beim Umpumpen |
| `sensor…_verwendete_kreise` | Nummern der verwendeten Kreise, zum Beispiel `2, 3` |
| `sensor…_wasserweg` | Laufende Pumpe und offene Ventile, Text für Karten im Attribut `anzeige` |
| `sensor…_sperrgrund`, `_laufender_kreis`, `_wartende_kreise`, `_naechster_start` | Übersicht |
| `sensor…_temperaturprognose`, `_niederschlag_heute`, `_niederschlag_morgen`, `_niederschlag_24h` | Eingelesene Wetterwerte |
| `sensor…_verbrauch_heute`, `_verbrauch_monat`, `_verbrauch_jahr`, `_verbrauch_gesamt` | Verbrauch aller Kreise |
| `sensor…_wasserinhalt_gesamt`, `_kapazitaet_gesamt`, `_fuellstand_gesamt` | Alle Fässer zusammen |
| `button…_alle_stoppen`, `_alle_quittieren` | Zentrale Bedienung |

### Je Fass

| Entität | Bedeutung |
|:--|:--|
| `sensor…_inhalt`, `_fuellstand`, `_frei`, `_kapazitaet` | Liter, Prozent, freie Kapazität, Kapazität |
| `number…_warnschwelle` | Schwelle für die Füllstandswarnung in Litern |
| `number…_inhalt` | Berechneten Inhalt richtigstellen, nicht mit Füllstandsmesser |
| `switch…_regen`, `number…_dachflaeche`, `sensor…_regen_heute` | Regen einrechnen, Dachfläche in m², heute dazugekommene Liter. Nur mit ausgewähltem Regenmesser |
| `binary_sensor…_fuellstand_niedrig`, `_unplausibel` | Warnungen, nur zur Anzeige |
| `binary_sensor…_sensor_oben`, `_sensor_mitte`, `_sensor_unten`, `_sensor_voll` | Eingerichtete Füllstandssensoren |

### Je Umpumpvorgang

Die Entitäten erscheinen, sobald eine Pumpe eingerichtet ist.

| Entität | Bedeutung |
|:--|:--|
| `switch…_aktiv` | Starten und stoppen |
| `switch…_autostart` | Automatisch starten, wenn das Ausgangsfass voll ist |
| `number…_dauer` | Längste Dauer in Minuten |
| `sensor…_status`, `_restzeit`, `_ende` | Laufender Vorgang |
| `sensor…_menge_aktuell`, `_menge_letzter` | Liter des laufenden und des letzten Vorgangs |
| `sensor…_menge_heute`, `_menge_monat`, `_menge_jahr`, `_menge_gesamt` | Summen |
| `sensor…_letzter_start`, `_letzte_dauer`, `_letztes_ergebnis` | Letzter Vorgang mit Grund, Datum und Uhrzeit als Text im Attribut `anzeige` |
| `binary_sensor…_stoerung`, `button…_quittieren` | Störung und Quittierung |

**Einstellungen aus dem Zahnrad-Menü** gibt es zusätzlich als `number`, `switch`, `select`, `time` oder `text`. Der Name entspricht dem Feld im Formular, zum Beispiel `number.gartenbewaesserung_kreis_1_max_laufzeit` oder `text.gartenbewaesserung_kreis_1_startzeiten`. Die Kurzinfo steht in `sensor…_einstellungen`.

### Schreibzugriffe

Jede Änderung einer Entität ist eine Zeile in der Datenbank von Home Assistant. Deshalb schreibt die Integration sparsam:

- Ohne laufenden Vorgang nur dann, wenn sich etwas ändert, zum Beispiel ein Wetterwert.
- Bei laufender Pumpe die Restzeit alle 10 Sekunden, Mengen und Füllstände alle 30 Sekunden. Solange mehr als 10 Minuten übrig sind, beides nur jede Minute. Am Ende stehen immer die genauen Werte.

Gerechnet und überwacht wird unabhängig davon weiterhin jede Sekunde.

## Testen ohne Wasser

`docs/simulation.yaml` legt simulierte Pumpen, Ventile, Füllstandssensoren, Wetterwerte, einen Wasserzähler und zwei Tageszähler an. Die Anleitung zum Einbinden steht am Anfang der Datei. Wähle danach in der Einrichtung die Entitäten mit „Sim“ im Namen.

| Test | Vorgehen | Erwartung |
|:--|:--|:--|
| Reihenfolge | Kreis von Hand starten und stoppen, Verlauf ansehen | Ventile vor Pumpe, Pumpe vor Ventilen, je 1 Sekunde Abstand |
| Automatik | Startzeit auf in 2 Minuten, Betriebsart Automatik | Start zur eingestellten Zeit |
| Wetter | „Sim Regen morgen“ auf 12 mm | Kein Start, Sperrgrund sichtbar |
| Manuell trotz Regen | Bei 12 mm „Starten“ antippen | Bewässerung läuft |
| Etappen | Dauer 2 Minuten, „In Etappen gießen“ einschalten, starten | Nach einer Minute steht nur die Pumpe, nach 30 Sekunden läuft sie weiter |
| Wasserautomatik | Beide Anpassungen einschalten, „Sim Höchsttemperatur“ und „Sim Sonnenstunden“ ändern | „Nächste Dauer“ ändert sich |
| Tanks füllen durch Regen | „Sim Regenmesser“ und eine Dachfläche eintragen, dann den Wert erhöhen | Inhalt steigt um mm × Fläche |
| Leeres Fass | Während der Bewässerung „Inhalt richtigstellen“ auf 0 l | Warnung am Fass, Bewässerung läuft weiter |
| Umpumpen | Schalter IBC nach Fass einschalten, nach einer Minute aus | Menge erscheint, ein Fass sinkt, das andere steigt |
| Fass voll | Beim Umpumpen „Sim Fass voll“ einschalten | Umpumpen endet, Fass steht auf seiner Kapazität |
| Kein Durchfluss | Grenze setzen, „Sim Durchfluss“ auf 0 | Störung nach Anlauf- und Wartezeit |
| Warteschlange | Zwei Kreise direkt nacheinander starten | Der zweite wartet |
| Neustart | Während der Bewässerung neu starten | Pumpe und Ventile aus, Vorgang abgebrochen |

Automatische Tests, Python 3.14 nötig:

```bash
pip install "pytest-homeassistant[bluetooth]==2026.12.3"
pytest
```

## Neue Version veröffentlichen

Der Marketplace bietet jeden neuen Commit auf `main` als Update an und zeigt statt einer Versionsnummer dessen Kennung. Deshalb nur fertige und getestete Stände auf `main` hochladen und vorher `version` in `manifest.json` erhöhen.

Sobald es ein Release gibt, zählen nur noch Releases. Dann braucht jede weitere Version ebenfalls eines.

## Erweitern

Weitere Kreise oder Fässer brauchen Einträge in `CIRCUIT_IDS` beziehungsweise `TANK_IDS` und `TANK_LEVEL_SENSORS` (`const.py`), einen Schritt mit Vorgaben in `config_flow.py` und den Text in `tools/build_translations.py`. Ablaufsteuerung, Freigabe, Warteschlange und Entitäten arbeiten mit beliebig vielen.

| Datei | Aufgabe |
|:--|:--|
| `runner.py` | Gemeinsame Zustandsmaschine für Pumpe und Ventile, Überwachung, Neustartprüfung |
| `circuit.py`, `transfer.py` | Regeln für Bewässerungskreis und Umpumpen |
| `refresh.py` | Nächtliches Auffrischen der Tageszähler |
| `manager.py` | Zeitplan, Warteschlange, volles Fass, Aktualisierung der Entitäten |
| `release.py` | Freigabekriterien und Sperrgründe |
| `adjustment.py` | Laufzeit nach Wetter, Etappen und Pausen |
| `rain.py` | Regen über die Dachfläche in die Fässer rechnen |
| `sun.py` | Sonnenstunden zur eingestellten Uhrzeit festhalten |
| `settings.py` | Einstellungen aus den Formularen als Entitäten und Kurzinfos |
| `metering.py` | Verbrauch und Durchfluss |
| `tanks.py` | Füllstandsrechnung, Plausibilität |
| `waterway.py` | Anzeige des Wasserwegs |
| `pictures.py`, `image.py` | Bannerbilder der Kreise |
| `resources.py`, `frontend/bildfeld.js` | Bildfeld mit Zuschneiden im Formular eines Kreises |
| `switching.py` | Schalten mit Rückmeldung |
| `storage.py` | Gespeicherte Betriebsdaten |
| `config_flow.py` | Einrichtung und Optionen |
| `dashboard.py`, `dashboard.yaml` | Eingebautes Dashboard, erzeugt mit `tools/build_dashboard.py` |
