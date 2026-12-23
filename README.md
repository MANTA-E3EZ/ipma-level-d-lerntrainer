# IPMA Level D – Desktop-Lerntrainer

Eigenständige Python-/Tkinter-App, offline nutzbar. Die Fragenbank aus `index.html` enthält 506 Fragen in 14 ausgewählten Themen. Jeder Lern- und Prüfungsdurchlauf umfasst maximal 60 Fragen; Thema-/Fragetypfilter und Schwachstellenrunden können kürzere Runden ergeben. Fragen der übrigen Kompetenzthemen sind vollständig aus der Hauptfragenbank entfernt. Gespeicherte Fortschrittsdaten bleiben erhalten; Schwachstellen- und Wiederholungsansichten ignorieren IDs, die nicht mehr in der aktiven Bank enthalten sind.

Aktive Themen und Fragezahlen: Strategie (37), Governance, Strukturen & Prozesse (39; intern „Governance Strukturen Prozesse“), Macht & Interessen (29; „Macht Interessen“), Persönliche Kommunikation (34), Projektdesign (44), Anforderungen & Ziele (37; „Anforderungen Ziele“), Leistungsumfang & Lieferobjekte (34; „Leistungsumfang Lieferobjekte“), Ablauf & Termine (30; „Ablauf Termine“), Organisation, Information & Dokumentation (36; „Organisation Information Dokumentation“), Kosten & Finanzierung (37; „Kosten Finanzierung“), Ressourcen (36), Planung & Steuerung (44; „Planung Steuerung“), Chancen & Risiken (36; „Chancen Risiken“), Stakeholder (33).

## PM-Prüfungsfragen-Katalog

Die zusätzliche Datei `pm_katalog.py` lädt den eigenständigen Katalog ausschließlich aus `pm_loesungen.json`, nicht aus der HTML-Fragenbank. Die JSON-Datei ist die maßgebliche Quelle für IDs, Kategorien, Fragen, Musterlösungen und Erklärungen. Die App-Auswahl bietet eine Prüfung mit allen 81 Fragen oder mit 60 zufälligen Fragen und das Üben einer Kategorie. Antworten werden nicht gewertet; Notiz und Selbsteinschätzung bleiben lokal in `pm_progress.json`. Keine PM-Frage wird einer bestehenden Lern- oder Prüfungsrunde beigemischt.

## Funktionen

- Dunkles Dashboard mit vier Hauptkacheln (Lernen, Prüfung, Schwachstellen und Lerngruppe) sowie einer breiten fünften PM-Katalog-Kachel
- Lernmodus ohne Zeitlimit; sofortige MC-Auswertung und Musterlösungen/Selbsteinschätzung bei offenen Aufgaben; gewichtete, deterministische Auswahl in 60er-Runden
- Bei jeder Multiple-Choice-Frage wird auffällig angezeigt, wie viele Antworten auszuwählen sind; offene Fragen haben kein Badge
- Prüfungssimulation: 60 Fragen, 90 Minuten, Bestehensgrenze 55 %
- Separater PM-Prüfungsfragen-Katalog: 81 offene Fragen in 12 Kategorien; Prüfung mit allen 81 oder 60 zufällig, alternativ Kategorie-Übung
- Im PM-Katalog blendet der Button „Musterlösung anzeigen“ je Frage Lösung und Erklärung direkt in einem dunklen, scrollbar angelegten Panel im Programmfenster ein; erneutes Anklicken blendet es aus. Beim Wechsel zur nächsten/vorherigen Frage wird das Panel mit der neuen Frage zurückgesetzt. Selbsteinschätzung (wusste ich / teilweise / nicht gewusst) und Freitextnotiz bleiben erhalten; eigener Speicher `~/.ipma_trainer/pm_progress.json` getrennt vom Fortschritt der Hauptbank
- Schwachstellen-Übungen sind auf maximal 60 Fragen begrenzt
- Nach einem Durchlauf kann eine neue 60-Fragen-Runde gestartet werden
- Persistente Schwachstellenhistorie und Sitzungsverlauf (JSON unter `~/.ipma_trainer/progress.json`)
- Lokale Thema-/Fragetypfilter; weniger passende Fragen ergeben eine entsprechend kürzere Runde
- Fünfstelliger Gruppencode im gut lesbaren Alphabet `ABCDEFGHJKMNPQRSTUVWXYZ23456789` (ohne `0/O/1/I/L`), im Bildschirm markier- und kopierbar
- Optionaler TCP-Live-Raum für Teilnehmendenliste und aggregierten Fortschritt

## Online-Gruppenmodus und Einschränkungen

Der Desktop-Trainer ist vollständig offline nutzbar; Prüfung, Schwachstellen und Lernfortschritt benötigen weder GitHub noch Render. Ein Online-Raum benötigt einen eigenen, erreichbaren Relay-Server, den du selbst betreibst oder bei einem Hosting-Anbieter bereitstellst. Ohne Online-Server ist der LAN-Raum im selben lokalen Netzwerk verfügbar. Die App kontaktiert keinen voreingestellten Platzhalter-Server; trage die Relay-URL erst ein, wenn du tatsächlich einen Server eingerichtet hast.

Ein fünfstelliger Code teilt ausschließlich den Seed. Im ungefilterten Lernmodus erhalten Teilnehmende damit dieselben 60 Fragen in derselben deterministischen Reihenfolge. Filter, Schwachstellen und Antworten werden nicht geteilt. Die Live-Anzeige übermittelt Name, Beitrittszeit, Anzahl beantwortet/richtig und Zeitverlauf an den Relay-Server. Schwachstellenrunden beruhen auf der lokalen Historie und sind nicht Teil der geteilten Fragenkonfiguration.

Die App nutzt einen per HTTP/JSON erreichbaren Relay (kein Zusatzpaket in der Desktop-EXE), der mit `server.py` gestartet wird. Die App-Einstellung wird lokal unter `~/.ipma_trainer/relay_url.txt` abgelegt. Für Aufbau/Hosting siehe `SERVER_ANLEITUNG.md`. Render-Free kann einschlafen; erster Zugriff kann etwa 30–60 Sekunden brauchen. Räume liegen im Arbeitsspeicher und gehen bei Neustart/Deploy verloren; nach sechs Stunden Inaktivität werden sie gelöscht.

Der Code ist **kein Passwort**. Das Relay setzt Basisschranken, bietet aber keinen umfassenden Missbrauchsschutz. Keine sensiblen Namen nutzen. Free-Tier-Angebote und Preise können sich ändern und sind nicht garantiert. Der LAN-Modus funktioniert ohne GitHub/Render im selben Netzwerk: Host startet den Raum und teilt Host-IP, Port und Lerncode; beitretende Geräte geben diese Angaben im Gruppenmenü ein. Gegebenenfalls muss die Firewall den Port freigeben.

## Start

Python 3.10+ inklusive Tkinter; `python main.py`. Keine Python-Pakete zur Laufzeit erforderlich.

## Windows-EXE

`build.bat` installiert PyInstaller, bindet `pm_katalog.py` als versteckten Import sowie `index.html` und `pm_loesungen.json` ein und erstellt `dist\IPMA_Level_D_Lerntrainer\IPMA_Level_D_Lerntrainer.exe` (onedir/windowed, HTML-Fragenbank und PM-Lösungskatalog beigelegt). Windows-Build benötigt Windows und gegebenenfalls Internetzugang für PyInstaller.

## Quelle und Bewertung

Die beigefügte HTML-Fassung nutzt browserlokale Konten und Fortschrittsdaten; Desktop-Daten werden lokal gespeichert. MC wird nur bei exakt passender Antwortmenge gewertet. Offene Fragen werden selbst eingeschätzt (auch in der Prüfung durch Einblenden der Musterlösung). Die Wertung ist eine Lernhilfe, keine offizielle IPMA-Bewertung.

## Themenauswahl und Anzeige (IPMA-Gruppen)

Die 14 verbleibenden Kompetenzelemente werden in der Oberfläche nach IPMA-Bereichen gruppiert und mit Originalnummern angezeigt:

- **4.3 Perspective (blau)**: 4.3 1. Strategie · 4.3 2. Governance, Strukturen & Prozesse · 4.3 4. Macht & Interessen
- **4.4 People (lila)**: 4.4 3. Persönliche Kommunikation
- **4.5 Practice (grün)**: 4.5 1. Projektdesign · 2. Anforderungen & Ziele · 3. Leistungsumfang & Lieferobjekte · 4. Ablauf & Termine · 5. Organisation, Information & Dokumentation · 7. Kosten & Finanzen · 8. Ressourcen · 10. Planung & Steuerung · 11. Chancen & Risiken · 12. Stakeholder

Der Thema-Filter auf der Startseite öffnet eine Auswahl mit Gruppenbuttons (z. B. „Gruppe 4.5 wählen“) und Einzelthemen inklusive Fragezahl. Die Anzeige in Fragekopf, Schwachstellenliste, Ergebnissen und Gruppenmodus nutzt dieselben Bezeichnungen. Die internen Themenschlüssel (`q["topic"]`), IDs, der Gruppencode-Seed und gespeicherter Fortschritt bleiben unverändert; nur die Anzeige ändert sich. Der separate 81-Fragen-PM-Katalog ist davon nicht betroffen. Die Web-Version `index.html` verwendet dieselben Bezeichnungen in ihren Themenfiltern und Anzeigen.

## Fragen-Navigator und gemerkte Fragen

- **Fragen-Navigator** (Start und im Lernmodus): alle 506 Fragen als nummerierte Kacheln (Nummer `<Kompetenzelement>.<laufende Nr>`), gefiltert nach Thema; Farbe zeigt den Stand aus der bisherigen Antwort-Historie (Grün ≥ 75 %, Gelb 50–74,9 %, Rot < 50 %, Grau = noch nicht beantwortet). Ein Klick öffnet Frage, Optionen, Lösung und Erläuterung mit Vorherige/Nächste.
- **Merken**: Lesezeichen per Schaltfläche in der Detailansicht und im Lernmodus. Gemerkte Fragen erscheinen mit roter Ecke und unter **Gemerkte Fragen**. Gespeichert in `progress.json` im Feld `bookmarks`; ältere Fortschrittsdateien werden ohne Verlust ergänzt.
- Das Ansehen des Navigators verändert keine Statistiken. Während einer laufenden Prüfungssimulation und eines Gruppenlaufs ist der Navigator gesperrt (die Prüfungssperre endet mit der Prüfungszeit); im Lernmodus kehrt **Zurück** zur laufenden Runde (gleiche Frage, Antworten und Reihenfolge) zurück.
- Tests: `python -m unittest test_main test_navigator`. Die Datei `navigator.py` wird normal importiert und von PyInstaller (`build.bat`) automatisch eingebunden; Relay/Docker (`server.py`) ist davon nicht betroffen.

