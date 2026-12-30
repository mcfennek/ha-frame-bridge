# Changelog

## 0.9.0

- Zeitplan: Bild zu einer festen Zeit anzeigen (Uhr-Knopf an jedem gespeicherten Bild, Liste „Geplant“ mit Abbrechen). Das Bild wird beim Planen schon auf den Fernseher übertragen; zur Zeit wird es nur noch ausgewählt. Eine Minute vorher wird die Verbindung aufgebaut. Antwortet der Fernseher nicht, neuer Versuch alle 20 s für 15 min. Übersteht Neustarts; Zeiten gelten in der Zeitzone von Home Assistant.
- API: `POST /api/images/{id}/schedule`, `GET /api/schedules`, `DELETE /api/schedules/{id}`.
- Kartenknöpfe kürzer („Anzeigen“ / „Läuft gerade“), Karten laufen nicht mehr ineinander.

## 0.8.4

- Neue Version eines Listenbildes (neuer Eintrag, andere Überschrift, anderes Layout): Erledigte Einträge der bisherigen Liste bleiben erledigt, wenn sie in derselben Kategorie gleich heißen; die Haken malt das Add-on ins neue Bild.
- ChatGPT bekommt eine Anleitung dafür: Bild im Chat neu erzeugen, alle Kästchen leer, mit `import_todo_image` übergeben.

## 0.8.3

- Behoben: Bei einem Listenbild, in dem schon Einträge abgehakt waren, landeten Haken im falschen Kästchen. Kästchen werden jetzt der Karte zugeordnet, in der sie liegen (erkannte Rahmen), und Einträge Karte für Karte; bereits abgehakte Einträge und ganz erledigte Karten verschieben nichts mehr.
- Bestehende Listen werden beim Start einmal neu zugeordnet.

## 0.8.2

- Protokoll: Aufrufe der MCP-Werkzeuge (Name, Argumente ohne Inhalte), abgelehnte Aufrufe mit Grund und das Abrufen der Werkzeugliste werden mitgeschrieben – hilft, wenn ChatGPT nicht das erwartete Werkzeug nimmt.

## 0.8.1

- Galerie „Gespeichert“: Knopf zum Herunterladen (3840×2160 JPEG, Dateiname aus dem Titel). Bei Bildern nur auf dem Fernseher gibt es keinen Knopf, der Fernseher liefert dort nur Vorschaubilder.

## 0.8.0

- **Eigenes Listenbild ohne KI abhaken.** Beim Übernehmen eines Bildes findet das Add-on die Kästchen selbst (Bildanalyse, keine KI) und malt beim Abhaken einen Haken hinein. Das Original bleibt gespeichert, „wieder offen“ entfernt den Haken.
- Welcher Eintrag zu welchem Kästchen gehört: ChatGPT gibt die gelesene Liste bei `import_todo_image` als `categories` mit (kostenlos), oder in der Weboberfläche ins Textfeld schreiben; sonst liest die KI des Add-ons (`openai_api_key`). Ohne beides: Kästchen in der Vorschau antippen.
- Neue Endpunkte `POST /api/todo/boxes/{index}` und `GET /api/todo/canvas`.
- Einträge hinzufügen oder entfernen auf einem eigenen Bild macht weiterhin die KI; sie lässt dabei alle Kästchen leer, die Haken setzt danach wieder das Add-on.
- Neue Abhängigkeit: opencv-python-headless.

## 0.7.2

- Datenschutz: Beim Auslesen eines Listenbildes wird `store: false` gesendet, OpenAI legt kein abrufbares Antwortobjekt an. (Missbrauchsprotokolle bis 30 Tage bleiben, Training ist bei API-Daten standardmäßig aus.)

## 0.7.1

- KI-Fehler werden in der Weboberfläche mit Text angezeigt statt nur „Fehler 502“, häufige OpenAI-Fehler (kein Guthaben, ungültiger Schlüssel, Verifizierung, unbekanntes Modell) auf Deutsch erklärt.

## 0.7.0

- **Todo-Liste auf dem Frame.** Eine Liste mit Kategorien und Einträgen (offen/erledigt) wird als Bild angezeigt und bei jeder Änderung aktualisiert.
  - Immer derselbe Galerie-Eintrag „Todo-Liste“; nach jedem Update wird die vorige Kopie auf dem Fernseher gelöscht. Ist der Fernseher aus, wird das beim nächsten Mal nachgeholt.
  - Darstellung `hybrid` (Standard): Die KI malt nur den Hintergrund, die Liste schreibt das Add-on gestochen scharf darauf – Abhaken geht sofort und kostet nichts. `ai`: Die KI malt das ganze Bild; Änderungen werden als Bearbeitung des vorigen Bildes ausgeführt.
  - Bild einer Liste übernehmen (Foto, Zettel, Grafik): Die KI liest Kategorien und Einträge aus, das Bild wird so angezeigt und bei späteren Änderungen von der KI weiterbearbeitet.
  - Änderungen, die eintreffen, während ein Bild entsteht, werden zu einem Bild zusammengefasst. Dauert die KI länger als 25 s, antwortet der Aufruf sofort und das Bild folgt.
  - Pro Aufruf wählbar, ob die Liste sofort gezeigt wird; läuft sie schon, wird sie immer aufgefrischt. Das Zufallsbild wählt die Liste nie.
  - REST: `GET/PUT/PATCH/DELETE /api/todo`, `POST /api/todo/image`, `/api/todo/image/import`, `/api/todo/restyle`, `/api/todo/display`, `GET /api/todo/picture`.
  - MCP-Werkzeuge: `get_todo_list`, `set_todo_list`, `update_todo_list`, `import_todo_image`, `restyle_todo_list`, `show_todo_list`, `clear_todo_list`.
  - Neue Optionen: `openai_api_key`, `todo_render_mode`, `todo_style`, `ai_image_model`, `ai_text_model`, `ai_image_size`, `ai_image_quality`. Ohne API-Schlüssel funktioniert die Liste mit einem Standard-Hintergrund.
- Weboberfläche: neuer Bereich **Todo-Liste** – Vorschau, Einträge abhaken/hinzufügen/entfernen, Kategorien, neue Liste aus Text, Bild einer Liste übernehmen, neu gestalten, löschen.
- Schrift Inter (SIL Open Font License) wird mitgeliefert.
- Behoben: ungültiges YAML in den Übersetzungen der Option `ai_matte`.

## 0.6.0

- MCP-Server unter `/mcp` für ChatGPT-Plugins und Claude-Connectors (Streamable HTTP).
- Anmeldung per OAuth 2.1 (PKCE, automatische Client-Registrierung): Freigabe auf einer Seite des Add-ons mit dem API-Token; Zugriffstoken 1 h, rotierende Refresh-Token 90 Tage, nur als Prüfsumme gespeichert; Sperre nach 5 Fehlversuchen.
- Werkzeuge: Status, Galerie, Bilder auf dem Fernseher, Passepartouts, Bild übernehmen (inkl. `openai/fileParams`), anzeigen, Zufallsbild, Passepartout mit/ohne, Art Mode. Kein Löschen.
- Einstellungen zeigen verbundene Assistenten; „Alle Assistenten abmelden“. Ein neues API-Token meldet ebenfalls alle ab.
- Getestet mit dem offiziellen MCP-Client inkl. kompletter OAuth-Anmeldung.

## 0.5.1

- Im Tab „Auf dem Fernseher“ hat jedes eigene Bild einen Löschen-Knopf. Gelöscht wird erst nach Bestätigung; der Dialog sagt, ob das Original in der Galerie erhalten bleibt oder das Bild endgültig weg ist.

## 0.5.0

- Passepartout ändern lädt nicht mehr unnötig neu hoch: Eine Kopie mit dem gewünschten Passepartout, die schon auf dem Fernseher liegt, wird wiederverwendet. Das Add-on führt dazu Buch über alle seine Kopien auf dem Fernseher.
- Direktes Ändern wird ohne Hochformat-Passepartout versucht; ein neuer Upload erfolgt nur, wenn der Fernseher die Änderung ablehnt.
- ChatGPT: Option `passepartout` (mit/ohne) beim Import und beim Ändern. „Mit“ nutzt die neue Option `ai_matte` (Standard `modernthin_warm`).

## 0.4.0

- ChatGPT-Anbindung: eigener GPT mit Aktion. Neues Schema unter `/gpt/openapi.json` (ohne Token abrufbar, nur die für den Chat nötigen Funktionen, kein Löschen).
- `POST /api/images/import` übernimmt Bilder per Download-Link, wie ChatGPT sie als `openaiFileIdRefs` sendet – auch selbst erzeugte Bilder. Geladen wird nur von öffentlichen https-Adressen, nie aus dem Heimnetz.
- Neue Option `public_url` für die öffentliche Adresse der API.
- Anleitung: `docs/chatgpt.md`.

## 0.3.0

- Passepartout auch für Bilder in voller 4K-Auflösung: Der Frame lehnt dort Passepartouts ab (Fehler −7). Das Add-on lädt dann automatisch eine Version in 1920×1080 mit Passepartout hoch; bei „Ohne“ kommt wieder die 4K-Version. Das Original bleibt in voller Auflösung gespeichert.
- Die vorherige Version bleibt auf dem Fernseher, bis du ihr Löschen ausdrücklich bestätigst (nur in der Weboberfläche, nie über die externe API, nur eigene Bilder).
- Verständliche Meldung bei 4K-Bildern, die nur auf dem Fernseher liegen.

## 0.2.2

- Bilder auf dem Fernseher werden nicht mehr doppelt angezeigt (der Fernseher führt jedes eigene Bild in zwei Kategorien).
- Programmlogik und Gestaltung sind direkt in die Seite eingebettet – nach einem Update kann der Browser keine veraltete Version mehr verwenden.
- Versionsnummer unten auf der Seite.

## 0.2.1

- Nach einem Update lädt die Oberfläche immer die neuen Programmdateien (vorher konnte der Browser die alte Version weiterverwenden – der Passepartout-Knopf reagierte dann nicht).
- Eigene Bilder auf dem Fernseher werden an ihrer Kennung (MY_…) erkannt statt an der Kategorie, die der 2025er Frame nicht immer gleich meldet.

## 0.2.0

- Passepartout pro Bild wählbar (Stil und Farbe aus der Liste des Fernsehers, oder „Ohne“) – für gespeicherte Bilder, für Bilder, die nur auf dem Fernseher liegen, und schon beim Upload.
- Die Änderung wird am Fernseher nachgeprüft; übernimmt er ein Passepartout nicht, kommt eine klare Meldung.
- Die Galerie zeigt das echte Passepartout: randlos ohne, farbig mit.

## 0.1.2

- „Zufälliges Bild anzeigen“ wählt jetzt aus allen eigenen Bildern auf dem Fernseher und in der Galerie, nie das gerade angezeigte. Gibt es keine Alternative, kommt eine klare Meldung.

## 0.1.1

- iPhone- und Kamerafotos (JPEG mit Zusatzbild, „MPO“) werden jetzt angenommen; verwendet wird das Hauptbild.

## 0.1.0

- Erste Version: Weboberfläche über Ingress (Status, Upload, Galerie lokal und auf dem Fernseher, Einstellungen mit Kopplung und Diagnose)
- Bildvorbereitung auf 3840×2160 mit „Einpassen“ oder „Zuschneiden“
- REST-API mit Bearer-Token, standardmäßig ausgeschaltet
- Samsung-Art-Kanal über `samsungframetv` 4.1.4 mit eigenem Client „FrameBridge“
