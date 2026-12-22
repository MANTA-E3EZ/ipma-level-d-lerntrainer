# Online-Relay bereitstellen (Render Free)

Diese Anleitung beschreibt eine optionale Online-Variante und setzt für das hier gezeigte Render-Deployment einen GitHub-Account voraus. GitHub/Render sind für die Desktop-App selbst nicht nötig: Lernen, Prüfung, Schwachstellen und lokaler LAN-Modus funktionieren offline. Ein Online-Raum erfordert einen selbst betriebenen/erreichbaren Relay-Server. Das Relay benötigt nur Python-Standardbibliothek, speichert Räume ausschließlich im Arbeitsspeicher und nutzt für Clientanfragen HTTP/JSON.

## 1. GitHub-Repository anlegen

1. Erstelle auf GitHub ein neues Repository (z. B. `ipma-level-d-lerntrainer`).
2. Lade die Projektdateien einschließlich `server.py`, `render.yaml`, `Dockerfile` und `Procfile` in das Repository hoch. Nicht benötigte Desktop-Fragen-/App-Dateien können mitgeführt werden; das Render-Startkommando startet nur `server.py`.
3. Stelle sicher, dass `render.yaml` im Wurzelverzeichnis liegt.

## 2. Render Free Web Service

1. Melde dich bei Render an und verbinde GitHub.
2. Wähle **New + → Blueprint** (oder erstelle einen Web Service manuell) und importiere das Repository.
3. Prüfe die Einstellungen: Runtime Python, Build Command leer, Start Command `python server.py`, Health Check Path `/health`, Plan `Free`.
4. Erstelle/warte auf den Service. Render stellt eine HTTPS-URL bereit, etwa `https://<dienstname>.onrender.com`.
5. Rufe `<URL>/health` auf; erwartet wird `{"ok":true}`.

## 3. App verbinden

Die App hat standardmäßig keine Relay-URL konfiguriert und versucht nicht, einen Platzhalter-Server aufzurufen. Erst nach erfolgreichem Deployment eine echte, erreichbare URL eintragen. Bei leerer oder ungültiger URL erscheint eine verständliche Meldung; Offline- und LAN-Funktionen bleiben unabhängig davon nutzbar.

Öffne in der Desktop-App **Gemeinsam lernen** und trage die Render-URL im Feld **Relay-Server-URL** ein (ohne abschließenden Pfad, mit `https://`), dann **Speichern**. Die Einstellung bleibt lokal unter `~/.ipma_trainer/relay_url.txt` gespeichert. Der änderbare Default steht als `DEFAULT_RELAY_URL` in `main.py`. Danach online Raum erstellen und den 5-stelligen Code mit Teilnehmenden teilen. Alle nutzen dieselbe Server-URL.

## Free-Tier und Sicherheitsgrenzen

- Free-Tier-Verfügbarkeit, Konditionen und Preise können sich ändern; es gibt keine Garantie für kostenlosen oder unterbrechungsfreien Betrieb.
- Der Dienst kann nach etwa 15 Minuten Inaktivität schlafen. Der erste Zugriff danach kann ungefähr 30–60 Sekunden dauern; die App nutzt großzügige HTTP-Timeouts und zeigt einen Hinweis bei Verbindungsproblemen.
- Räume/Teilnehmer liegen nur im RAM und gehen bei Neustart, Redeploy oder Prozessabsturz verloren. Räume werden zudem nach sechs Stunden Inaktivität gelöscht.
- Der Code ist **kein Passwortschutz** und bietet keine Ende-zu-Ende-Vertraulichkeit. Jeder, der den Code kennt, kann beitreten. Keine sensiblen Namen verwenden.
- Es werden Name, Beitrittszeit, Zahl beantworteter/richtiger Fragen und Zeitpunkte des Fortschritts im flüchtigen Raumzustand gespeichert. Der Server unterdrückt Request-Logs mit personenbezogenen Inhalten.
- Die Limits (32 Teilnehmende/Raum, 32 Zeichen im Namen, 8 KiB Request-Größe, einfache IP-Rate-Limits) sind ein Basisschutz, kein DoS-Schutz. Bei einem öffentlich erreichbaren Dienst sorgfältig abwägen.

Optional kann ein externer UptimeRobot-Ping den `/health`-Endpunkt regelmäßig abrufen. Das kann Schlafen beeinflussen, ist aber von Anbieterregeln abhängig und wird nicht garantiert oder vorausgesetzt.

## Andere Hosts

`Dockerfile` ist für Containerdienste wie Fly.io oder Koyeb vorbereitet. Die Laufzeit muss `PORT` setzen und HTTP auf `0.0.0.0:$PORT` erlauben. Kostenlose Stufen, Verfügbarkeit und Deployment-Menüs dieser Anbieter ändern sich; bitte aktuelle Konditionen direkt beim Anbieter prüfen.
