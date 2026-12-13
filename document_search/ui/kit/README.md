# UI-Baukasten `document_search/ui/kit/`

Ziel: Alle Fenster entstehen aus denselben Bausteinen. Abweichungen von den
Vorlagen (abgenommene Entwürfe, die der Maintainer bereitstellt) sollen technisch
nicht mehr möglich sein, statt nachträglich gesucht zu werden.

**Zuständigkeit** (Übergabe 05.11.2026): Das Paket gehört Claude. Codex stellt
die Fenster darauf um und ändert `ui/kit/` nur mit Auftrag. Fehlt ein Baustein,
wird er hier ergänzt, nicht im Fenster nachgebaut.

## Regeln

1. Außerhalb von `ui/kit/` keine Hex-Farben, kein `setStyleSheet`, keine
   Textsymbole `● ○ ◀ ▶ ▲ ▼`, keine `QTableWidget`/`QTableView` ohne
   Voreinstellung, keine direkt erzeugten Qt-Bedienelemente (Regel `widget`,
   Zuordnung in der Tabelle „Bausteine“, Spalte „Ersetzt“); jedes Modul mit
   eigener `QDialog`/`QMainWindow`-Klasse importiert den Baukasten. `tests/test_ui_kit_guard.py` prüft das. Bestehende Stellen
   stehen in `tests/ui_kit_guard_baseline.json`. Die Liste darf nur
   schrumpfen: Nach dem Abbau `python -m tests.test_ui_kit_guard --update`.
2. Maße kommen aus `tokens.py`: Abstände 4/6/8/12/16, Höhen 28 (Bedienelement),
   32 (Tabellenzeile und -kopf), 40 (Bereichskopf), Radius 4, Schrift 12/13/18.
3. Hell/dunkel folgt der Fensterpalette. `set_theme(widget, 'dark')` erzwingt
   den Modus für einen Teilbaum (Galerie, Tests). Jeder Baustein berechnet
   sein eigenes Stylesheet bei Anzeige und Palettenwechsel neu. Das eigene
   Stylesheet hat Vorrang vor dem Fenster-Stylesheet aus `theme.py`; Bausteine
   sehen deshalb auch in noch nicht umgestellten Fenstern richtig aus.
4. Höchstens ein Hauptknopf je Knopfzeile (`ButtonRow` erzwingt es).
5. Jede Tabelle nennt ihre Füllspalte (`fill=`), sonst `TypeError`.

## Bausteine

| Baustein | Zweck | Ersetzt |
| --- | --- | --- |
| `tokens` | Farben hell/dunkel (auch `mark`/`mark_text`, `danger`, `pdf_canvas`, `find_match`/`find_active`/`find_selection`, `file_line`/`file_paper`/`pdf_line`, `label_fallback`), Maße, `qpalette(dark)` | Werte in `theme.colors`, `apply_theme` |
| `Button(text, primary=False, icon=None, danger=False)` | Haupt- oder Nebenknopf, 28 px; `danger` für Löschen/Entfernen | `QPushButton` + `primary`-Eigenschaft, `destructive`-Farbe |
| `Button.set_attention(bool)`, `is_attention()` | Hauptknopf in der Hinweisfarbe (`tokens.ATTENTION`, hell und dunkel gleich, Weiß darauf 5,6:1), z. B. „Suche aktualisieren“; nur für `primary=True` | `QPushButton#searchButton[dirty="true"]` |
| `SplitButton(icon, text, menu, primary=False)` | geteilter Knopf, `primary=True` in Akzentfarbe als Hauptaktion: Hauptteil (Symbol, Text) führt die Standardaktion aus (Signal `triggered`), Pfeil öffnet das Menü aller Wege; `set_main_enabled(False, grund)` sperrt nur den Hauptteil; `set_compact(True)` nur Symbol (Vorlage `vorschau-oeffnen-0400`) | zwei Einzelknöpfe, `QToolButton` mit `MenuButtonPopup` |
| `StatusButton(state, text)` | Nebenknopf mit Zustandspunkt, Wort und Pfeil für ein Menü; `set_status(state, text)` | zusammengesetzte Statusknöpfe (Verbunden) |
| `AccountButton(name, color, state)` | Kontoanzeige in Statuszeile/Kopf: Punkt in Kontofarbe, Name, Pfeil für das Konto-Menü; `set_account(name, color)`, `set_status(state)` zeigt zweiten Zustandspunkt, solange nicht `ready` (abgemeldet, Fehler) | Kontoname als Text, eigene Farbpunkte, `StatusButton` mit Kontonamen |
| `ColorChoice(value, taken=())` | Kontofarbe wählen: 8 runde Felder aus `tokens.ACCOUNT_COLORS`, Wert ist der Schlüssel (`blau`, `gruen` …), `changed(str)`; `taken` dämpft Farben anderer Konten; Tastatur mit Pfeilen | `QColorDialog`, freie Hex-Farben (in dunkel unlesbar) |
| `Link(text)` | Textverweis an eine andere Stelle der App, Signal `clicked`, Tastatur | Rich-Text-Labels mit `<a>`, Knöpfe als Verweis |
| `ChoiceLink(text, menu=None)` | Wort mit Auswahlmenü: fett, kursiv, gepunktet unterstrichen, ▾; Klick, Leertaste, Eingabe öffnet `menu` darunter, vorher Signal `menu_requested` (Entwurf 0446) | `Link` mit eigenem Kontextmenü, Rich-Text-Wörter |
| `SearchField(text='')` | Suchfeld (Entwurf 0452c): `set_marks([(start, end)])` unterstreicht Wörter wellig in Warnfarbe (nur solange der Text dort gleich bleibt); `word_finished(start, end, text)` nach Trennzeichen oder `PAUSE_MS` (600) Pause, je Wort einmal, erneut nach Änderung, `setText` oder `clear`; `finish_all()`; `reset_words()`; `word_at(pos)`; `word_menu_provider(start, end)` liefert das Menü des Wortes für den Rechtsklick, darunter hängt das Feld die Bearbeiten-Einträge; `extend_context_menu(menu)` für eigene Einträge; Ersetzen (0452e): `replace_word(start, end, text, typed=None)` als Bearbeitung (Strg+Z wirkt, Cursor bleibt, Wort gilt als fertig), Rücktaste als nächste Taste stellt das Getippte her (`replacement_reverted`), `word_replaced(start, end, text, typed)`; `set_changed_marks([(start, end, getippt)])` unterstreicht ersetzte Wörter gepunktet mit Tooltip `CHANGED_TIP`, `changed_marks()`, `changed_at(point)`; `locate(start, word)` findet ein Wort wieder, das sich seit der Meldung verschoben hat (verspätete Prüfung); weitere Markierungsarten (Auftrag 44 O2): `set_highlights(kind, ranges)` mit `error` (Wellenlinie in Fehlerfarbe), `pair` (Zeichenpaar hinterlegt), `operator` (alte Schreibweise hinterlegt und unterstrichen), `placeholder` (gedämpft hinterlegt, gestrichelt), `function` (Funktionsname fett in `warning`, Entwurf 0500d Bild 1; Qt setzt den Text selbst fett, Cursor und Klick passen), leere Liste löscht die Art, gilt nur bei unverändertem Text; `highlights(kind)`, `highlight_at(point)`; schwebendes Kästchen am Cursor (Entwurf 0500d Bild 11, 12; über dem Inhalt, kein Layout): `set_hint(html, anchor=None)` Hinweis als Rich Text an der Textstelle `anchor` (sonst Cursor), `set_completions(namen, start, end, suffix='')` Liste zum angefangenen Wort, ↑ ↓ wählen, Enter, Tab oder Klick setzen `name + suffix` als Bearbeitung ein (Strg+Z wirkt) und senden `completion_chosen(name)`, Esc schließt bis zur nächsten Textänderung; diese Tasten gehören bei offenem Kästchen dem Feld (vor `keyPressEvent` von Unterklassen und Fensterkürzeln); nur mit Fokus sichtbar (`popup_needs_focus = False` auch ohne, z. B. Galerie), folgt Verschieben und Größenänderung der Vorfahren (Maximieren, Bildlauf, Trennleisten) selbst, Textfarbe aus dem Thema des Feldes, `refresh_popup()` für Sonderfälle; `completions()`, `current_completion()`, `select_completion(i)`, `accept_completion(i=None)`, `dismiss_popup()`, `popup_state()` (sichtbar, Hinweis als Klartext, Liste, gewählt, Lage im Fenster); eingefügte Platzhalter: `mark_inserted(start, end)`, `inserted_spans()`, `clear_inserted()`, Signal `inserted_changed` (wandern mit Änderungen davor und danach, entfallen bei einer Änderung in ihnen oder direkt daneben) | eigene Unterstreichung, eigene Pausen-Timer, eigenes Rechtsklick-Menü im Suchfeld |
| `CheckMenu()` | Menü mit selbst gezeichneten Kästchen (`add_check`) und runden Auswahlknöpfen (`add_choice(text, key, group, checked=False, note='')`, genau einer je Gruppe, `choice(group)`, Signal `choice_changed(group, key)` sofort bei Wahl, `choice_confirmed(group, key)` bei Klick, Leertaste oder Enter auf die schon gewählte Wahl); Klick und Leertaste lassen offen, Enter wählt und schließt; `addSection`, `add_caption`, `add_more`; `set_tail(anchor, fill)` ersetzt alles nach `anchor` auch bei offenem Menü; `committed(dict)` beim Schließen | eigene Häkchen- oder Radio-Menüs, natives `setCheckable` in Menüs (Windows 11 zeichnet ✓ ohne Kästchen) |
| `WordLine(label='Gesucht wird:')` | Zeile mit klickbaren Wörtern und gedämpftem Rest (Entwurf 0452c): `set_words([{text, key, kind, extra, tooltip}])`, `kind` `plain`/`typo`/`choice`/`changed`; `link(key)` (ChoiceLink, `set_menu`), Signal `menu_requested(key)`; `set_scope(text)` wird als Einziges gekürzt, Wörter brechen um; `set_empty(text)`; Höhe mindestens eine Zeile; Formeln (Auftrag 44 O2): `kind='syntax'` für nicht klickbare Stücke (`ODER(`, `;`, `)`; ohne Abstand nach „(“ und vor „,“, „;“, „)“), `WordLine(separator='·', max_lines=None)`, `set_separator(None)` ohne automatische Trennzeichen, `set_max_lines(n)` mit sichtbarem „…“ und ganzem Text als Tooltip (`set_full_text`), `elided()`, `visible_items()`; Funktionen und Meldungen (Auftrag 44 Nacharbeit): `kind='function'` Funktionsname fett in Textfarbe (ein „(“ am Ende normal, ein folgendes `syntax`-„(“ ohne Abstand), `kind='notice'` grün (z. B. „Klammer ergänzt“), `kind='error'` rot (Fehlermeldung statt Formel), Meldungen klein mit Abstand 8, zu lange enden mit „…“, Meldungen am Ende bleiben bei gekürzter Formel hinter deren „…“ sichtbar; gekürzter Umfang zeigt sein „…“ immer am rechten Rand, `scope_state()` für Messungen; `set_tooltip(text)` fester Tooltip der Zeile (Label, freie Fläche, Umfang, „…“; gekürzte Formel davor), `tooltip()` | Satz mit Links (`InterpretationLine`), eigene Wortzeilen aus Hint und ChoiceLink |
| `IconButton(icon, label)` | Symbolknopf 28 × 28, Liniensymbol 16 px, Beschriftung Pflicht | `glyph_icon`, Textsymbole |
| `SegmentedGroup(options, icons=None, compact=False)` | verbundene Knöpfe, aktiv gefüllt, Schnittstelle wie `QComboBox`; Symbolsegmente über `icons={Wert: (Symbol, Beschriftung)}`; `setItemText`; `compact=True` für Werkzeugleisten (Innenabstand 8 statt 12); Breite nach fetter Schrift | `theme.Segmented`, Werkzeug Hand/Text |
| `ToolGroup(items)` | gemischte Gruppe in einem Rahmen: `IconButton`, Zahlen- und Textfeld, `str` (gedämpfte Beschriftung ohne Linie), `QLabel` (Zähler mit Linie) | Zoom, Seite, Suche der Vorschauleiste |
| `TextField`, `NumberField` (90 px), `DecimalField`, `DateField`, `DateTimeField`, `Choice`, `CheckBox` | Eingaben 28 px; `Choice(optionen, editable=True, placeholder=…)` für eigene Eingabe mit Vorschlägen, Wert über `currentText()`; `set_option_enabled(wert, False, hinweis)` sperrt einen Eintrag mit Grund; `CheckBox` mit `setTristate(True)` zeigt den Teilzustand als gefülltes Quadrat | eigene Höhen und Stylesheets, `QDoubleSpinBox`, `QDateEdit`, `QDateTimeEdit` | `NumberField(…, grouped=True)` mit Tausendertrennzeichen nach der Region (Mengen wie Treffer; nicht für Ports oder Jahre).
| `LimitField(value, maximum=100000, unlimited=False)` | Größengrenze in MB (90 px); `unlimited=True` erlaubt über dem Höchstwert „unbegrenzt“ (`limit()` → `None`, `set_limit(None)`); `cap_by(anderes_feld)` hält den Wert nie über dem anderen Feld (Sperre Vorschau ≤ Öffnen) | `NumberField` mit Suffix „ MB“ und eigener Prüfung | Zeigt Tausendertrennzeichen nach der Region („16.384 MB“) und nimmt sie bei der Eingabe an.
| `InfoMark(tooltip)` | Info-Symbol 14 px, gedämpft, Erklärung als Tooltip | Erklärtexte in Klammern hinter Bezeichnungen |
| `MatrixForm(columns)` | Formular mit Wertespalten (z. B. Heimnetz/Extern): Kopfzeile gedämpft, `add_group(titel)` fett, `add_row(bezeichnung, [zellen], tip=)` eingerückt mit Trennlinien wie `Form`, Zelle Widget, `str` (gedämpft, z. B. „(gleich)“) oder `None`; `tip` hängt ein `InfoMark` an, die Bezeichnung bleibt einzeilig; `add_note` unter den Spalten | mehrere `Form` mit gleichen Zeilen, Umbrüche in Bezeichnungen |
| `SizeField(unit='MB')` | Dateigröße: Dezimalzahl und Einheit KB/MB/GB (Zehnerpotenzen wie die Größenspalte); `bytes()`, `set_bytes()`, `text()`, Signal `changed` | `QSpinBox` mit festem Suffix „KiB“ |
| `Swatch(color)` | Farbfeld für Farben aus Daten (Kennzeichnungen); ungültig → `label_fallback` | `theme.badge_style` |
| `Rating(value, editable=False, maximum=5)` | Bewertung in Sternen (Synology Photos `rating`): Anzeige 20 px oder Auswahl 28 px; Klick setzt, Klick auf den gewählten Stern setzt 0, Vorschau unter der Maus, Pfeiltasten und Ziffern; Signal `changed(int)`; gefüllt `warning`, leer Umriss `muted`; `Rating.star_path(rect)` für Delegates | Sternzeichen als Text, eigene Zeichnungen |
| `StatusDot(state)` | Punkt 8 px in Zustandsfarbe | `state_label`, „● “-Text |
| `icons.account_dot(color, widget)` | Punkt in Kontofarbe als `QIcon` für Menüeinträge (Kontowechsel) und Tabellenzellen (Spalte „Konto“, `DecorationRole`); `tokens.account_color(widget, key)`, `account_color_name(key)`, `next_account_color(used)` | eigene Farbkreise, Farbwerte im App-Code |
| `StatusLine(state, word, detail)` | Punkt, Wort fett, Detail gedämpft; `set_detail_tone(tone)` färbt das Detail in Zustandsfarbe (reiner Text, kein HTML) | `theme.StatusDot`, HTML im Detail |
| `menu_row(menu, widget)` | Infozeile (`StatusLine`, `Hint`) als Menüeintrag: Mindestbreite `MENU_INFO_WIDTH`, Ränder wie Menüeinträge, Detail ungekürzt, Umbruch erst an dieser Breite; gibt die `QWidgetAction` zurück | eigene `QWidgetAction` mit Handbreiten |
| `web_css(widget)` | Baukasten-Werte als CSS-Variablen `:root{--kit-…}` (alle Farbrollen hell/dunkel, Abstände, Höhen, Radius, Schriftgrößen) für eingebettete Webinhalte wie die Karte; bei Themenwechsel neu einsetzen | feste Farben in `map.css` |
| `Chip(text, removable, selected, tone='default'\|'warning')` | Pille 20 px mit Entfernen-Symbol; `tone='warning'` (Fläche `banner_warning`, Rand und Text `warning`) für Hinweise wie „vermutlich“, „aus Name“; `set_tone()` | `nasChip`-Stil, „✕“-Text, farbige Labels für Hinweise |
| `KitDelegate(view)` an `TreeWidget`/`Tree` | Zustandspunkt und Zustandsfarbe per `STATE_ROLE` auch im Baum: `tree.setItemDelegateForColumn(1, KitDelegate(tree))` | Text ohne Punkt, eigene Delegaten |
| `CheckRow(text, count=, icon=, expandable=, level=, tristate=)` | Zeile einer Auswahlliste (Trefferfilter): immer 28 px hoch, Zähler rechts bündig, Pfeilplatz immer reserviert, Einrückung je Stufe 20 px; Signale `toggled`, `expanded`; `tristate=True` für Teilzustand (gefülltes Quadrat) | eigene Zeilen aus `CheckBox` + `Hint` + `IconButton` |
| `CodeLabel(text)` | Muster oder Eingabe als Code (Festbreite, hinterlegt, gerahmt) | `PathLabel` für Suchmuster |
| `HelpList()` | dichte Hilfeliste: `add_section`, `add_row(muster, bedeutung, hinweis, action=…, warning=…)`, `add_note`, `height_for_width(breite)` für die Fensterhöhe vor dem Zeigen; Zeilen oben bündig, ein senkrechter Bildlauf, unter 560 px Hinweis unter der Bedeutung (Vorlage `suchhilfe-0400`) | eigene `QScrollArea` mit `QGridLayout` je Zeile |
| `ExampleBox(text)` | hinterlegte Beispielzeile | `path_display.ExamplePath` |
| `PathLabel(path, wrap=False)` | mittig gekürzt mit Tooltip oder umbrochen an `\ / _`; Kopieren liefert den vollen Pfad | `path_display.PathLabel` |
| `Heading(text, level=1)`, `Hint(text)` | Titel 18 px, Hinweis 12 px gedämpft | `relative_font`, `role(..., 'muted')` |
| `Section(title, collapsible, expanded, summary, actions, summary_wrap, grouped, sub)` | Abschnitt so hoch wie sein Inhalt (Mindesthöhe ist die Höhe bei aktueller Breite, auch bei umbrechendem Fremdinhalt); eingeklappt mit Zusammenfassung; `summary_wrap=True` stellt sie in schmalen Spalten umbrechend unter den Titel; `grouped=True` Abschnitt mit Unterabschnitten: Kopf bündig, keine Fläche, Inhalt eingerückt an Führungslinie (`tinted` = alter Name), `sub=True` Unterabschnitt mit kleiner Kopfzeile, `set_badge(text)` Marke hinter dem Titel (nicht für Facetten-Auswahl; kürzt ab etwa 28 Zeichen mit „…“, voller Text im Tooltip), `set_footer(buttons, note, warning)` Knopfzeile unten, `checkable=True` Kästchen vor dem Titel mit Teilzustand (`set_check_state`, Signal `check_clicked(bool)`; leer/Teil → alle, alle → keine) | `theme.Section`, `QGroupBox` |
| `StepCard(number, title, subtitle)` | Nummer im Kreis, Titel, Untertitel, Inhalt, `set_footer([...])` | `StepCardHeader` |
| `Form` / `FormRow` | Raster „Bezeichnung 200 px \| Feld \| Aktion“, Trennlinien, Hilfetext unter dem Feld (Bezeichnung bleibt auf Feldhöhe); `insert_row`, `take_row`, `move_row`, `row_of`, `row_count` | `theme.Form`, `QFormLayout` (`insertRow`, `takeRow`, `getWidgetPosition`) |
| `ButtonRow(buttons, note, warning)` | Knopfzeile rechtsbündig, Hauptknopf zuletzt; `note` grau, `warning` in Warnfarbe darunter (`set_note`, `set_warning`; Fundstelle Zustand C, Entwurf 0550) | `theme.ButtonRow` |
| `CheckGroup(boxes, vertical=False)` | Mehrere `CheckBox` mit eigenem Text nebeneinander, linksbündig, als Wert einer Formularzeile (z. B. Bereiche je Konto, Abschnitte der linken Leiste); `vertical=True` untereinander unter einer Beschriftung (Schreibweisen im Dateinamen und im Inhalt) | `ButtonRow` mit Kästchen (rechtsbündig), Kästchen ohne Text neben langer Bezeichnung |
| `PaneHeader(title, detail, actions)` | Bereichskopf 40 px | eigene Kopfzeilen |
| `DragFrame(content)` | Rahmen mit Greiffeld um eine verschiebbare Gruppe (Werkzeugleiste anpassen, Vorlage `werkzeugleiste-anpassen-0399`); `set_active`, `set_lifted`; aus = unsichtbar ohne Ränder | Ziehen ohne sichtbare Gruppengrenzen |
| `Splitter(orientation, key)` / `SplitterHandle` | Griff 6 px, Pfeiltasten, gespeicherte Größen auf den Platz begrenzt | `theme.Splitter`, `KeyboardSplitter` |
| `EmptyState(title, text, icon, action)` | leerer Bereich; `set_followup(question, action, note)` für ein Folgeangebot unter dem Text: Frage in normaler Schrift, Aktion (Knopf) mittig, Anmerkung als Hinweis (Entwurf 0452g G) | einzelne Hinweislabels, eigene Zeilen aus Hint und Link im leeren Bereich |
| `Banner(kind, text, action, closable)` | Hinweisband info/warning/error/ready | `connectionNotice`, farbige Labels |
| `Table`, `TableWidget`, `configure_table(view, fill=...)` | Tabellen-Voreinstellung; der Kopf (`KitHeader`) zeichnet Text und Sortierpfeil selbst, der Pfeil hat einen eigenen Platz rechts, der Text endet davor mit „…“ | `interactive_table`, `ThemeItemDelegate` |
| `ActionDelegate(view, label, danger=False)` | Knopf in einer Zelle ohne Zellwidget, Signal `triggered(index)`, Leertaste/Eingabe; `label` darf je Zelle `(Text, 'action'\|'danger'\|'plain')` liefern | Zellwidgets mit `Button`, eigene Aktionsdelegates |
| `ChipDelegate(view)` | Text mit Pillen in einer Zelle, optional fette Titelzeile (`CHIPS_ROLE`, `TITLE_ROLE`); je Pille auch `(text, 'warning')` für die Hinweisfarbe | Zellwidgets mit `Chip` (verdecken Trennlinien, bleiben beim Gruppieren stehen) |
| `RadioDelegate(view, label=…)` | Auswahlpunkt je Zeile, genau einer gewählt (`CheckStateRole`), Signal `chosen(index)` | `QRadioButton` als Zellwidget (Hot-Folder „Standard“) |
| `Tree`, `TreeWidget` | Baumansicht mit Tabellen-Voreinstellung, Pfeile als Liniensymbole | `QTreeView`, `QTreeWidget` |
| `icons.icon(name, widget)` / `icons.NAMES` | Liniensymbole | `glyph_icon` |
| `ProgressBar(busy=False, text=False)` | Fortschritt 6 px, Akzentfüllung; `set_busy(True)` oder `setRange(0, 0)` unbestimmt (wandernder Abschnitt, läuft nur sichtbar); `text=True` zeigt `setFormat` gedämpft rechts | `QProgressBar` mit Fenster-Stylesheet |
| `Tabs(frame=True)` | Reiter 32 px, gewählt in Kartenfarbe mit Akzentlinie oben (wie „Meine Suchen“); `frame=False` Seiten ohne Rahmen | `QTabWidget`, `QTabWidget#mySearches` in `theme.py` |
| `TabStrip()` | Reiterleiste ohne eigene Seitenfläche, Knöpfe des Reiters linksbündig daneben und mit dem Reiter wechselnd: `add(titel, seite=None, knöpfe=())`, `stack` (Seiten, vom Fenster platziert), `currentChanged`, `setTabText`, `trailing(widget)`. Fett gesetzter gewählter Reiter wird nie gekürzt, keine Pfeile. Für Ansichten, deren Inhalt neben anderen Bereichen liegt (PDF-Prüfung Abschnitt 2) | `Tabs` über nur einem Teil eines Splitters (Inhalt sitzt tiefer als die Nachbarn); `QTabBar` mit eigener Knopfzeile |
| `List`, `ListWidget(row_height=28\|32, multi=False, dividers=False)` | einfache Liste, Auswahl wie Tabelle (Fläche und Balken links), Text gekürzt, `rows_height(n)`; eigene Delegaten weiter möglich | `QListView`, `QListWidget` |
| `StepList(steps)` | Schrittleiste links in Assistenten (Einrichtungshilfe, „Konto hinzufügen“): Kreis mit Nummer, Haken bei `fertig`, Warnzeichen bei `warnung`, „optional“ rechts, gesperrte Schritte gedämpft; `set_state(i, 'offen'\|'fertig'\|'warnung')`, `set_optional(i, bool)`, `set_step_enabled(i, bool)`, `select(i)`, Signal `step_chosen(int)`; Breite `tokens.STEP_LIST_WIDTH` | eigener Schritt-Delegate im Fenster (wie bisher `StepDelegate` in `setup_assistant.py`) |
| `TextView(text, rich=True, mono=False, wrap=True, links=True, max_lines=None)` | Text nur lesen mit Verweisen (Änderungshinweise, Paketdetails, Ausschnitt); Verweisfarbe folgt hell/dunkel; `max_lines=n`: so hoch wie der Text, höchstens n Zeilen, dann Rollbalken (Fundstelle, Entwurf 0550) | `QTextBrowser` |
| `TextArea(text, placeholder=, read_only=False, mono=False, wrap=True, lines=4)` | Klartext: Eingabe oder mit `read_only=True` große Texte (Lizenz, Protokoll, Textvorschau); Mindesthöhe in Zeilen | `QPlainTextEdit`, `QTextEdit` |
| `RadioButton(text, checked=False)` | Auswahlpunkt 14 px, gewählt mit Akzentpunkt | `QRadioButton` |
| `RadioGroup(options, details_follow=True)` | senkrechte Gruppe, genau einer gewählt: `value()`, `set_value()`, Signal `changed(wert)`; `add_detail(wert, widget)` hängt eingerückte Felder darunter, gesperrt solange nicht gewählt | `QButtonGroup` + `QRadioButton` (OCR-Ablage) |
| `Frame(tone='plain'\|'accent')` | Rahmen ohne eigene Fläche, Radius 4: `plain` 1 px Randfarbe, `accent` 2 px Hervorhebung; `set_tone()`; Stil nur auf dem Rahmen, `objectName` frei | `QFrame#conditionRow`, `#specialConditionRow`, `#orGroup` |
| `InsertionLine()` | Einfügelinie beim Ziehen, 3 px, Hervorhebungsfarbe, verborgen, Maus geht durch; `show_at(x, y, breite)` | `QFrame#criteriaInsertionLine` |
| `Hint(text, wrap=True, tone='muted')` | Erklärtext 12 px; `tone` `muted`, `warning`, `error`, `info`, `ready` (grün); `set_tone()` | `QLabel[uiRole="muted"\|"reason"\|"warning"\|"error"\|"info"]`, `#mutedHint`, `#slowHelpRow` |
| `ElidedLabel(text, tone=None)` | Einzeilig, endet bei Platzmangel mit „…“, voller Text im Tooltip; `tone` wie `Hint` (z. B. `muted` für den Zustand rechts in der Fußzeile, Runde L), `set_tone()`; das „…“ steht immer sichtbar am rechten Rand, gemessen mit Spielraum (2 %, `sizeHint` schließt ihn ein); `shown_text()` | eigenes Kürzen mit `elidedText` |
| `ScrollPane(widget, surface='card'\|'window', horizontal=False, resizable=True)` | Bildlauffläche; `surface='window'` für Seiten mit Abschnitten, `horizontal=True` für breite Inhalte | `QScrollArea` |
| `DecisionDialog(titel, text, parent, accept=, reject='Abbrechen', width=640)` | Rückfrage mit Abschnitten vor einem Vorgang; `section(titel, text)` → `DecisionSection` mit `choice(key, [(wert, text, vorteile, nachteile, empfohlen)])` (+/− eingerückt, „(empfohlen)“ vorgewählt), `check(key, text)`, `password(key, platzhalter)`, `details(titel, zeilen)` (eingeklappte Liste), `note(text, tone)`; `values()` als `dict` (Passwörter danach gelöscht), `set_accept_enabled(ok, grund)`; höchstens 80 % Bildschirmhöhe, Knöpfe immer sichtbar. Abschnitte ohne Anlass nicht anlegen; eine Rückfrage je Vorgang | mehrere `MessageBox`-Fragen hintereinander; eigene `QDialog` je Entscheidung (z. B. „Geschützte PDF freigeben“) |
| `message_dialog.MessageBox` (außerhalb `kit/`, aus Bausteinen gebaut) | Frage, Hinweis, Fehler mit Rückgabe wie Qt; `MessageDialog(..., checkbox_text=, captions=)` für Kästchen und eigene Knopftexte | `QMessageBox` (statisch und als Objekt) |

## Tabellen

`Table(fill=0, align={3: 'right'}, key='pdf-pruefung')`:

- keine Gitterlinien, Trennlinie unter jeder Zeile, Zeilen und Kopf 32 px
- Ausrichtung je Spalte für Kopf und Zellen
- Auswahlbalken 3 px links
- Gruppenzeilen: `GROUP_ROLE` an Spalte 0 setzen; die Zeile läuft über alle Spalten
- Zusatz einer Gruppenzeile (Anzahl, „· Bedeutung 1“): `GROUP_DETAIL_ROLE` oder
  `TableWidget.set_group_row(row, text, detail)`; der Titel bleibt halbfett, der Zusatz
  steht normal und gedämpft dahinter (Auftrag 44 B, Entwurf 0510b)
- Kennt das Modell seine Gruppenzeilen, stellt es `group_rows(first, last)` bereit
  (Zeilennummern im Bereich, einschließlich); die Tabelle fragt dann nicht jede
  Zeile nach `GROUP_ROLE` ab (große Listen). Keine Unterklasse von `Table` dafür
- Zustandszellen: `STATE_ROLE` (gleicher Wert wie `theme.STATE_ROLE`) mit
  einem Zustand aus `tokens.STATES`; gezeichnet als Punkt und Text
- Pfade werden mittig gekürzt, anderer Text rechts

Spaltenbreiten (21a Teil 2, 21c 9.0):

- Nicht-Füllspalten erhalten ihre Inhaltsbreite (Kopf und längster Wert der
  ersten 200 Zeilen, höchstens 240 px), die Füllspalte den Rest.
- Ziehen eines Randes ändert nur diese Spalte. Reicht der Platz nicht,
  erscheint die waagerechte Bildlaufleiste.
- Die Füllspalte gleicht nur bei Größenänderung der Tabelle aus.
- Doppelklick auf einen Rand passt die Spalte ohne Obergrenze an den Inhalt an.
- Kontextmenü des Kopfs: „Spaltenbreiten zurücksetzen“.
- Mit `key=` werden Nutzerbreiten unter `tables/<key>` gespeichert.
- `caps={Spalte: px}`: eigene Obergrenze je Spalte (z. B. Speicherort 180).
- `widths={Spalte: px}`: feste Ausgangsbreite ohne Messung (Aktionsspalten,
  Zellwidgets; `ActionDelegate.width_for(view, 'Entfernen')`).
- `fill_min=px`: Mindestbreite der Füllspalte. Reicht der Platz nicht, geben
  zuerst die anderen Spalten bis auf ihre Kopfbreite ab; erst dann erscheint
  die waagerechte Bildlaufleiste.

## Galerie und Abnahme

```bash
python -m document_search.ui.kit.gallery
```

```bash
QT_QPA_PLATFORM=offscreen python -m document_search.ui.kit.gallery --out docs/screenshots/kit
```

Die Galerie zeigt alle Bausteine hell und dunkel nebeneinander. Mit `--out`
speichert sie `kit-hell.png`, `kit-dunkel.png` und `kit-galerie.png`
(Gerätefaktor 2).

## Tests

```bash
QT_QPA_PLATFORM=offscreen python -m unittest tests.test_ui_kit tests.test_ui_kit_guard
```

`test_ui_kit.py` prüft unter anderem, dass die Farben mit `theme.colors`
übereinstimmen, solange `theme.py` existiert.

## Umstellung eines Fensters (Vorgehen für 21c)

1. Bausteine einsetzen, eigene Stylesheets, Farben und Textsymbole entfernen.
2. Tabellen auf `Table`/`TableWidget` oder `configure_table` umstellen.
   Die Voreinstellung setzt `ownColumns` und `_header_actions`, damit
   `theme.apply_layouts` keine zweite Spaltenregel darüberlegt (Test vorhanden).
3. `python -m tests.test_ui_kit_guard --update` und die gesenkte Liste mit
   committen.
4. Bildschirmfoto neben der Vorlage, hell und dunkel.

## Keine Zellwidgets

`setIndexWidget`/`setCellWidget` nur noch für Eingaben, die in der Zelle
bearbeitet werden (z. B. Zugriffsart in „Speicherorte“). Anzeigen und
Aktionen zeichnen Delegates: `ActionDelegate`, `ChipDelegate`,
`RadioDelegate`, `KitDelegate` mit `STATE_ROLE`. Zellwidgets liegen über
der Zeile, verdecken Trennlinien und Zeilenhintergrund und bleiben beim
Gruppieren oder Filtern an alter Stelle stehen.

## Fenster ohne Vorlage (Auftrag 21d)

Für Fenster ohne abgenommenen Entwurf gilt dasselbe Muster wie für
die Einstellungsseiten:

1. Fensterrand 16 px, zwischen Abschnitten 12 px.
2. Inhalt in `Section` (einfache Dialoge) oder `StepCard` (Abläufe mit
   Schritten). Kein `QGroupBox`, keine Rahmen um einzelne Felder.
3. Eingaben in `Form`; Bezeichnungsspalte 200 px, Hilfetext unter dem Feld.
4. Unten genau eine `ButtonRow`; Hauptknopf rechts, Abbrechen links daneben.
5. Zustände als `StatusLine` oder `Banner`, nie als farbiger Text.
6. Pfade als `PathLabel`, Tabellen als `Table`/`TableWidget`.
7. Leere Listen zeigen `EmptyState` statt einer leeren Tabelle.
8. Fundstellen in Rich Text mit `tokens.palette(widget).mark`/`mark_text`;
   Module ohne Widget erhalten die Farben als Parameter vom Aufrufer.

## Änderungen

- 05.11.2026: Erste Fassung (Tokens, Bausteine, Tabelle, Galerie, Wächter).
- 06.11.2026: Tokens für 9 Rollen, Symbole, `ToolGroup`, Symbolsegmente,
  `Button(danger)`, `Link`, Datums-/Dezimalfelder, `Swatch`, `Tree`,
  `ActionDelegate`, `ChipDelegate`, `RadioDelegate`, Tabellen `caps`/`widths`/
  `fill_min`, `Form.insert_row`/`take_row`/`move_row`.
- 07.11.2026: Symbole `page-single`, `page-continuous`, `page-double`, `page-cover`,
  `actual-size`; `SegmentedGroup(compact)`, `StatusButton`, Bezeichnung auf
  Feldhöhe trotz Hilfetext, `Section(summary_wrap)`, Arten je Zelle in
  `ActionDelegate`, Rahmen der `ToolGroup`.
- 07.11.2026 (Sichtung 0.39.6): Zustandswort in `KitDelegate` immer in
  Zustandsfarbe, auch markiert und ohne Vordergrundfarbe des Modells;
  `Splitter` wendet gespeicherte Größen an, sobald die endgültige Fläche
  feststeht; `Form` blendet entfernte Trennlinien sofort aus.
- 07.11.2026 (Sichtung 0.39.6, zweiter Teil): `Splitter.set_default_sizes`;
  `setSizes` vor dem ersten Anzeigen gilt als Ausgangsgröße; Mehr- oder
  Minderplatz geht nur an Bereiche mit Dehnfaktor. Füllspalte schrumpft nie
  unter ihre Grundbreite (gezogen oder gespeichert), darunter waagerechte
  Bildlaufleiste. `IconButton` nimmt per Maus keinen Fokus; Fokus als Rahmen,
  nicht als Fläche. `MenuButton` (Text plus gezeichneter Pfeil; Pfeil im
  Text wird abgelehnt). `Form`: Bezeichnung mehrzeiliger Textwerte auf Höhe
  der ersten Zeile. `PathLabel(wrap=True)` bricht auch nach Leerzeichen und
  Bindestrich um; Kopieren der Auswahl behält Leerzeichen.
- 07.11.2026: `kit.file_icons` mit 16 Dateiarten (`file_kind`, `file_pixmap`,
  `file_icon`), freigegeben.
- 07.11.2026: `ScrollPane` (weiße Fläche mit Bildlauf für Seitenleisten und
  Detailbereiche), `Section(flat=True)` für Gruppen darin (kein Rahmen,
  Trennlinie oben). Bei Platzmangel geben nur gekappte Spalten (lange,
  ohnehin gekürzte Texte) Platz ab, Zahl- und Datumsspalten nie.

Regeln für Erweiterungen: `docs/ui-regeln.md`.
- 08.11.2026 (Abnahme 21g): `Splitter` achtet Höchstgrößen der Bereiche und
  wendet vorgemerkte Größen nach den Größenhandlern der App erneut an
  (Meldung Codex). `Section(fill=True)` für Abschnitte, die mit dem Fenster
  wachsen (Tabellen). `MenuButton` mit Spielraum gegen gekürzten Text.
- 08.11.2026 (Sichtung 0.39.7): Füllspalte ohne Nutzerbreite behält ihre
  Inhaltsbreite bis 420 px (`FILL_BASE_MAX`), darunter Bildlaufleiste.
  `IconButton` gesperrt und eingeschaltet zeigt nie „an“.
- 08.11.2026 (Abnahme 21h): Bei Platzmangel gibt keine Spalte mehr Platz
  ab; es erscheint die Bildlaufleiste (vorher wurden gekappte Spalten wie
  „Speicherort“ dauerhaft verkürzt). Gruppen-Spannen beim Anhängen nur für
  die neuen Zeilen (10.000 Zeilen in 101 Paketen: 0,1 s statt 17 s).
- 09.11.2026 (Sichtung 0.39.8): `SizeField` (Größe mit Einheit, Standard MB).
  Spaltenköpfe mit dezentem Trennstrich (halbe Höhe, nicht nach der letzten
  Spalte). Füllspalte: Inhaltsbreite wird zwischengespeichert und nur bei
  Modelländerungen neu gemessen (vorher bei jeder Größenänderung bis zu 200
  Zeilen, Trennleiste der Vorschau ruckelte); Breitenänderungen der
  Füllspalte zählen nur beim Ziehen mit der Maus als Nutzerbreite; eine
  gespeicherte Füllspaltenbreite gilt höchstens bis `FILL_BASE_MAX` als
  Untergrenze (vorher erzwang eine im breiten Fenster gespeicherte Breite
  dauerhaft eine Bildlaufleiste). `Splitter` wendet vorgemerkte Größen nicht
  mehr an, sobald der Nutzer zieht (innere Trennleisten sprangen verzögert).
- 09.11.2026: `set_layout_settings(settings)`: Ablage für Breiten und
  Trennergrößen aller Bausteine ohne eigenes `settings=`. Vorher lagen sie
  in der Windows-Registrierung (`QSettings('SynologyDocumentSearch',
  'Layout')`) und überdauerten Neuinstallation und Zurücksetzen.
- 09.11.2026: `DragFrame` nach Vorlage `werkzeugleiste-anpassen-0399` (abgenommen).
- 10.11.2026: `SizeField` verlustfrei: `bytes()` liefert nach `set_bytes` genau
  den gesetzten Wert, bis der Nutzer Zahl oder Einheit ändert (Meldung Codex
  0.39.9).
- 10.11.2026: Stil wird bei Anzeigen, Umhängen und Palettenwechsel nur neu
  angewendet, wenn sich hell/dunkel geändert hat; ausdrückliche
  `refresh()`-Aufrufe wirken weiter immer. Einstellungen öffnen offscreen in
  1,1 statt 1,8 s (Sichtung 0.39.9).
- 14.11.2026 (Schritt 1 „Baukasten vervollständigen“): `ProgressBar`, `Tabs`,
  `List`/`ListWidget`, `TextView`, `TextArea`, `RadioButton`, `RadioGroup`;
  `ScrollPane(surface, horizontal, resizable)`; `KitDelegate` liest
  `kit_row_height` und `kit_dividers` der Ansicht (Listen). Abgedeckt sind
  damit alle Qt-Bedienelemente der Wächter-Regel `widget`: `QGroupBox` →
  `Section`, `QSpinBox` → `NumberField` (Größen: `SizeField`), `QMessageBox` →
  `ui/message_dialog.MessageBox`, `QToolButton` → `IconButton`/`SplitButton`/
  `MenuButton`, `QPushButton` → `Button`/`Link`, `QComboBox` → `Choice`,
  `QLineEdit` → `TextField`, `QCheckBox` → `CheckBox`/`CheckRow`.
- 15.11.2026 (Schritt 1b, Auftrag 26): `Button.set_attention`/`is_attention`
  (Tokens `ATTENTION`, `ATTENTION_HOVER`, `ATTENTION_PRESSED`), `Frame`,
  `InsertionLine` (Token `INSERTION_LINE`), `Hint(tone)`/`set_tone`. Damit
  hängt keine Darstellung mehr an `theme.py`-Regeln ohne Baustein (21m Teil 4).
- 15.11.2026 (Schritt 1c, fehlende Bausteine aus 21m): `ScrollPane(surface='pdf_canvas')`
  für Bild- und PDF-Vorschau; Symbole `edit` (Stift, Suchfilterchips) und
  `grip` (Greifpunkte, Verschiebegriffe).
- 20.11.2026 (Auftrag 37): `LimitField`, `InfoMark`, `MatrixForm` für die
  Größengrenzen Heimnetz/Extern.
- 21.11.2026 (vor Auftrag 39): `TabStrip` (Reiter mit wechselnden Knöpfen in
  einer Zeile) und `DecisionDialog`/`DecisionSection` (eine Rückfrage mit
  Abschnitten). Tests `tests/test_ui_kit_0421.py`.
- 24.11.2026 (Prüfung #226): `SplitButton(..., primary=True)` als Hauptaktion;
  `DecisionDialog` bricht lange Häkchen- und Erklärtexte um (Höhe folgt der
  Breite, kein waagerechter Bildlauf), Dateilisten zeigen die Anzahl.
- 24.11.2026 (Prüfung #226): `Form` gibt umbrechendem Text als Feld die
  freie Breite der Feldspalte (vorher bekam bei festen Feldern die
  Aktionsspalte den Platz); Mindesthöhe folgt bei bekannter Breite der Höhe
  für diese Breite (kein leerer Raum unten in Bildlaufbereichen).
- 26.11.2026 (Vorarbeit Auftrag 42, Teil F): `Rating` (Sterne, anzeigen und
  wählen), `Chip(tone='warning')` und Hinweis-Pillen in `ChipDelegate` für
  „vermutlich“ und „aus Name“. Für den Ortsbaum der Trefferfilter reicht
  `CheckRow(level=, expandable=)`, für den Ortsvorschlag `Choice(editable=True)`.
  Tests `tests/test_ui_kit_0440.py`.
- 28.11.2026: Symbole `map` (Kartenansicht), `detach` (Karte auskoppeln), `fit`
  (Ausschnitt auf alle Fotos); Vorarbeit Auftrag 42 Nachtrag G.
- 01.12.2026 (nach Runde 0461b): Gesperrte, angehakte Kästchen grau statt Akzent
  (`CheckBox`, Kästchen und Auswahlknöpfe in `CheckMenu`, auch nach
  `setEnabled`). Tabellen messen die Spalten außer der Füllspalte neu, wenn sich
  Zeilen oder Werte ändern, solange keine Breite gezogen ist und beim letzten
  Messen weniger als `MEASURE_ROWS` Zeilen da waren; ein eigener
  `column_layout().schedule()` nach dem Füllen ist nicht mehr nötig.
- 03.12.2026 (Teil Z): `KitDelegate` rechnet Palette, Farben, Trennlinie und
  `kit_dividers` einmal je Bild (`frame()`, neu bei jedem `Paint` des Viewports),
  kürzt Texte über einen Zwischenspeicher (`elided`) und fragt die Ausrichtung nur
  einmal ab. Eigene Delegaten auf `KitDelegate` können `frame()` mitnutzen. Tests
  `tests/test_ui_kit_0540.py`.
  Nachtrag (Testlauf 0500b): `Section.set_summary` und `ElidedLabel.setText` tun
  bei unverändertem Text nichts (kein Tooltip-Ereignis, keine Sichtbarkeit, kein
  Layout).
- 03.12.2026 (Runde S-c3, #250): `CheckMenu.choice_confirmed(group, key)`: Klick,
  Leertaste oder Enter auf den schon gewählten Auswahlknopf melden die Bestätigung
  (vorher kam kein Signal; ein vorgewähltes „wie getippt“ ließ sich so nicht
  entscheiden). Tests `tests/test_ui_kit_0470.py`.
- 02.12.2026 (Entwurf 0452g): `EmptyState.set_followup(question, action, note)` für
  „Meinten Sie“ ohne Treffer (Frage, Knopf, Anmerkung). Mit Treffern genügt `Banner`
  mit einer zusammengesetzten Aktion (`Button`, `Hint`, `Link`). Nachtrag 20:55: Stelle
  des Knopfs wird beim Aufruf bestimmt (eingefügte Knöpfe der Anwendung verschoben sie).
- 02.12.2026 (Testlauf 0470): Menüpfeil von `ChoiceLink` und `WordLine` ist ein
  eingebettetes Bild (`menu_mark`, Symbol `chevron-down`) statt „▾“. Zeichen ohne
  Glyphe in Segoe UI (`FALLBACK_GLYPHS`: ▾ ▸ ▴ ↳ ⋯ ✎ ⚠ ✓ ✕ ✖ ⌄) kosten unter Windows
  beim ersten Gebrauch rund 400 ms im GUI-Thread (Labor `wortzeile_probe.py`); im
  Baukasten verboten (Test `test_ui_kit_0471`).
- 10.12.2026 (Auftrag 44 O2, Claude): `SearchField.set_highlights(kind, ranges)` mit den Arten `error`,
  `pair`, `operator`, `placeholder` neben `set_marks`; `WordLine` mit Formelstücken (`kind='syntax'`),
  wählbarem oder abgeschaltetem Trennzeichen und `max_lines` mit „…“ und vollem Tooltip. Bestehende
  Aufrufe unverändert. Galerie: Abschnitt „Formel und Markierungen“.
- 10.12.2026 (Auftrag 44 O2, Meldung in #277): `WordLine` setzt auch vor einem `syntax`-Stück auf „;“
  keinen Abstand (Trennzeichen der Operatoren); `full_text()` ohne `set_full_text` übernimmt dieselben
  Abstände. Galerie zeigt „;“.
- 10.12.2026 (Auftrag 44 Nacharbeit nach der Sichtprüfung, Claude): `SearchField` mit schwebendem
  Kästchen am Cursor (`set_hint`, `set_completions`, `completion_chosen`, `popup_state`) und Markierungsart
  `function`; `WordLine` mit `kind='function'`, `notice` und `error`, `scope_state()`; `ElidedLabel` zeigt
  das „…“ immer am rechten Rand und misst mit Spielraum (gekürzter Umfang endete unter Windows ohne „…“);
  `Hint`/`ElidedLabel` Ton `ready`. Tests `tests/test_ui_kit_0600.py`, Galerie „Funktionen, Meldungen,
  Kästchen“. Hinweis: Die fette Schrift der Funktionsnamen kommt über die Formate der Eingabemethode
  (`QInputMethodEvent`), das Kästchen ist ein Kind des Fensters ohne Fokus.
- 10.12.2026, Nachtrag nach der Galerie auf Windows (14:46): Kästchen folgt den Vorfahren des Feldes
  (blieb nach dem Maximieren stehen) und nimmt die Textfarbe aus dem Thema des Feldes (im dunklen Teil der
  Galerie war der Hinweis unsichtbar). Ist das Feld weggescrollt oder verdeckt, bleibt das Kästchen aus.
  Tests in `tests/test_ui_kit_0600.py`.
- 10.12.2026, Runde 3 (aus PR #279 gemeldet, vorgezogen): `WordLine.set_tooltip`/`tooltip()` und
  `SearchField.mark_inserted`/`inserted_spans`/`clear_inserted`/`inserted_changed`. Ein Feld fester Breite für
  Knopfgruppen entfällt (Fußzeile ohne Platzreserve seit Runde 2). Tests in `tests/test_ui_kit_0600.py`.
