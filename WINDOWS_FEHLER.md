# Windows: „Kann nicht ausgeführt werden“

1. **SmartScreen:** Wenn Windows „Der Computer wurde durch Windows geschützt“ anzeigt, klicken Sie auf **Weitere Informationen** und – nur wenn Sie der Quelle vertrauen – auf **Trotzdem ausführen**.
2. **Mark of the Web:** Rechtsklick auf die heruntergeladene ZIP-Datei oder EXE → **Eigenschaften** → unten **Zulassen/Blockierung aufheben** aktivieren → **Übernehmen**. ZIP anschließend neu entpacken.
3. **ZIP vollständig entpacken:** Projekt vor dem Build in einen normalen Ordner entpacken. `build.bat` nicht direkt aus dem ZIP starten.
4. **Antivirus:** Prüfen Sie Quarantäne/Schutzverlauf. Nur wenn die Herkunft geprüft und vertrauenswürdig ist, eine gezielte Ausnahme für den Projekt-/Build-Ordner setzen; Schutz nicht pauschal deaktivieren.
5. **64-bit Python:** Installieren Sie Python 3 für Windows (64-bit) und stellen Sie sicher, dass `py` oder `python` verfügbar ist. Das Build-Skript zeigt die erkannte Architektur.
6. **Nicht aus dem ZIP starten:** Nach dem Build den gesamten Ordner `dist\IPMA_Level_D_Lerntrainer` an einen lokalen, beschreibbaren Ort kopieren und die EXE daraus starten. Bei `--onedir` gehören die beigefügten Dateien dazu.
7. **Fehlerprotokoll:** Bei einem Startfehler zeigt die Anwendung den Speicherort von `~/.ipma_trainer/error.log` an (Fallback im temporären Benutzerordner). Diesen Loginhalt bei Supportanfragen mitsenden.
