"""Galerie aller Bausteine, hell und dunkel nebeneinander.

    python -m document_search.ui.kit.gallery              # Fenster zeigen
    python -m document_search.ui.kit.gallery --out DIR    # Bilder speichern
    QT_QPA_PLATFORM=offscreen python -m document_search.ui.kit.gallery --out DIR

Gespeichert werden ``kit-hell.png``, ``kit-dunkel.png`` und ``kit-galerie.png``
(beide nebeneinander), jeweils mit Gerätefaktor 2.
"""

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout, QLabel, QLineEdit,
                               QScrollArea, QVBoxLayout, QWidget)

from . import icons, tokens
from .layout import Banner, DragFrame, EmptyState, Form, MatrixForm, PaneHeader, Section, Splitter, StepCard
from .style import protect_layouts, set_theme
from .table import CHIPS_ROLE, GROUP_ROLE, STATE_ROLE, TITLE_ROLE, ActionDelegate, ChipDelegate, RadioDelegate, Table, TableWidget, TreeWidget
from .widgets import (Button, CheckBox, Chip, Choice, Link, SplitButton, StatusButton, DateField, DateTimeField, DecimalField, NumberField, SizeField, TextField,
                      ExampleBox, Heading, Hint, IconButton, PathLabel, SegmentedGroup, StatusDot, StatusLine, Swatch,
                      ToolGroup)

LONG_PATH = r'C:\Users\Beispiel\Downloads\Rechnungen und Belege\2019\Haushalt\Handwerker\Beispielrechnung-2019-03_final.pdf'


def _row(*widgets, stretch=True):
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(tokens.SPACE_M)
    for widget in widgets:
        row.addWidget(widget)
    if stretch:
        row.addStretch(1)
    protect_layouts(box)
    return box


def _field(text='', width=None):
    return TextField(text, width=width)


def _results_model():
    model = QStandardItemModel(0, 4)
    model.setHorizontalHeaderLabels(['Datei', 'Ordner', 'Ergebnis', 'Seiten'])
    rows = [
        ('group', 'Downloads'),
        ('Telefax_Beispiel.pdf', r'C:\Users\Beispiel\Downloads', ('error', 'Kein Text'), '1'),
        ('Bedienungsanleitung Beispielgerät.pdf', r'C:\Users\Beispiel\Downloads', ('ready', 'Durchsuchbar'), '80'),
        ('group', 'Rechnungen und Belege'),
        ('Beispielrechnung-2019-03.pdf', r'C:\Users\Beispiel\Downloads\Rechnungen und Belege\2019\Haushalt\Handwerker', ('warning', 'Teilweise'), '84'),
        ('Beispielheft-1.pdf', r'C:\Users\Beispiel\Downloads\Beispielordner', ('neutral', 'Nicht geprüft'), '16'),
    ]
    for entry in rows:
        if entry[0] == 'group':
            item = QStandardItem(entry[1])
            item.setData(True, GROUP_ROLE)
            model.appendRow([item, QStandardItem(), QStandardItem(), QStandardItem()])
            continue
        name, folder, (state, word), pages = entry
        status = QStandardItem(word)
        status.setData(state, STATE_ROLE)
        model.appendRow([QStandardItem(name), QStandardItem(folder), status, QStandardItem(pages)])
    return model


def build(mode='light'):
    """Galerie-Widget für ``'light'`` oder ``'dark'``."""
    root = QWidget()
    set_theme(root, mode)
    root.setPalette(tokens.qpalette(mode == 'dark'))
    root.setAutoFillBackground(True)
    root.setObjectName(f'kitGallery_{mode}')
    column = QVBoxLayout(root)
    column.setContentsMargins(tokens.SPACE_XL, tokens.SPACE_XL, tokens.SPACE_XL, tokens.SPACE_XL)
    column.setSpacing(tokens.SPACE_L)
    column.addWidget(Heading('Baukasten ' + ('dunkel' if mode == 'dark' else 'hell')))
    column.addWidget(Hint('Alle Bausteine aus document_search/ui/kit. Werte aus tokens.py.'))

    buttons = Section('Knöpfe')
    buttons.add(_row(Button('Speichern', primary=True), Button('Abbrechen'), Button('Ordner wählen …', icon='folder'),
                     _disabled(Button('Deaktiviert'))))
    icon_row = [IconButton(name, name) for name in ('zoom-out', 'zoom-in', 'fit-width', 'fit-page', 'rotate',
                                                    'chevron-left', 'chevron-right', 'search', 'refresh', 'more')]
    checked = IconButton('text-view', 'Textansicht', checkable=True)
    checked.setChecked(True)
    buttons.add(_row(*icon_row, checked))
    segmented = SegmentedGroup(['Bild', 'Text', 'Beides'])
    segmented.setCurrentIndex(2)
    buttons.add(_row(segmented, SegmentedGroup([('Gespeichert', 'saved'), ('Verlauf', 'history')])))
    column.addWidget(buttons)

    column.addWidget(_toolbar_section())
    column.addWidget(_additions_section(mode))
    column.addWidget(_step_one_section())
    column.addWidget(_step_one_b_section())
    column.addWidget(_formula_section())
    column.addWidget(_function_section())

    states = Section('Zustand, Chips, Beispiel, Pfad')
    states.add(StatusLine('ready', 'Angemeldet', 'als Beispiel · zuletzt bestätigt 05.11.2026 08:29'))
    states.add(StatusLine('warning', 'Update verfügbar', 'LibreOffice 25.8.2'))
    states.add(StatusLine('error', 'Fehlt', 'Ghostscript wird für PDF/A benötigt'))
    states.add(StatusLine('neutral', 'Nicht geprüft'))
    states.add(_row(*[StatusDot(state) for state in tokens.STATES]))
    selected = Chip('Markierung: Alle', selected=True)
    states.add(_row(Chip('Ergebnis: Ohne Text oder teilweise'), selected, Chip('Nur Anzeige', removable=False)))
    states.add(ExampleBox(r'Rechnung.pdf → Rechnung_OCR.pdf'))
    states.add(PathLabel(LONG_PATH))
    wrapped = PathLabel(LONG_PATH, wrap=True)
    wrapped.setMaximumWidth(360)
    states.add(wrapped)
    column.addWidget(states)

    form_section = Section('Verbindung')
    form = Form()
    form.add_row('DSM-Adresse (HTTPS, mit Port)', _field('https://nas.example:5001'))
    form.add_row('Anmeldung', StatusLine('ready', 'Angemeldet', 'als Beispiel'), [Button('Abmelden')])
    form.add_row('Benutzerkonto', _field('Beispiel', 320), help_text='Konto mit Zugriff auf Universal Search.')
    form.add_row('Netzwerk-Timeout', NumberField(1, 600, 30, suffix=' s'))
    form.add_row('OCR-Engine', Choice(['Automatisch (PaddleOCR bevorzugt)', 'Tesseract']), [Button('Sprachen verwalten …')])
    form_section.add(form)
    column.addWidget(form_section)

    from .widgets import LimitField
    limits = Section('Größengrenzen', actions=[Button('Standard wiederherstellen')])
    matrix = MatrixForm(('Heimnetz', 'Extern'))
    matrix.add_group('Vorschau automatisch bis')
    matrix.add_row('Auf diesem PC', [LimitField(50), '(gleich)'], tip='Lokal, Dauerhaft lokal, Zwischenspeicher.')
    preview_home, preview_away = LimitField(20), LimitField(2)
    matrix.add_row('Nur online', [preview_home, preview_away])
    matrix.add_group('Ohne Rückfrage öffnen bis')
    open_home, open_away = LimitField(None, unlimited=True), LimitField(10, unlimited=True)
    matrix.add_row('Nur online', [open_home, open_away])
    matrix.add_note('0 MB: immer fragen.')
    preview_home.cap_by(open_home)
    preview_away.cap_by(open_away)
    limits.add(matrix)
    column.addWidget(limits)

    advanced = Section('Erweitert', collapsible=True, expanded=False,
                       summary='CA-Datei, Drive-Webadresse, Netzwerk-Timeout')
    advanced.add(QLabel('Inhalt'))
    column.addWidget(advanced)

    step = StepCard(3, 'Ablage wählen', 'Wohin die fertigen PDFs geschrieben werden.')
    step.add(CheckBox('Fertige automatisch ablegen', checked=True))
    step.add(ExampleBox(r'C:\Users\Beispiel\Downloads\Rechnung.pdf → Rechnung_OCR.pdf'))
    step.set_footer([Button('Zurück'), Button('Übergeben', primary=True)], note='Hot-Folder-Aufgabe: Standard')
    column.addWidget(step)
    column.addWidget(StepCard(1, 'PDF-Dateien auswählen und prüfen', collapsible=True, expanded=False,
                              summary='Downloads · 131 PDFs · geprüft 01.11.2026 18:53'))

    pane = QWidget()
    pane_column = QVBoxLayout(pane)
    pane_column.setContentsMargins(0, 0, 0, 0)
    pane_column.setSpacing(0)
    pane_column.addWidget(PaneHeader('Treffer', detail='6 Dateien · 2 Ordner',
                                     actions=[IconButton('list', 'Liste'), IconButton('tiles', 'Kacheln'),
                                              IconButton('map', 'Karte'), IconButton('fit', 'Alle Fotos zeigen'),
                                              IconButton('detach', 'Auskoppeln'), IconButton('columns', 'Spalten')]))
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, 'kit-gallery', mode)
    settings.clear()
    table = Table(fill=0, align={3: 'right'}, settings=settings)
    table.setModel(_results_model())
    table.setMinimumHeight(tokens.HEIGHT_ROW * 7 + 2)
    pane_column.addWidget(table)
    splitter = Splitter(Qt.Orientation.Horizontal)
    splitter.addWidget(pane)
    preview = QWidget()
    preview_column = QVBoxLayout(preview)
    preview_column.setContentsMargins(0, 0, 0, 0)
    preview_column.setSpacing(0)
    preview_column.addWidget(PaneHeader('Vorschau', actions=[IconButton('zoom-out', 'Verkleinern'),
                                                             IconButton('zoom-in', 'Vergrößern')]))
    preview_column.addWidget(EmptyState('Keine Datei gewählt', 'Treffer anklicken, um die Vorschau zu sehen.',
                                        icon='file'), 1)
    splitter.addWidget(preview)
    splitter.setMinimumHeight(tokens.HEIGHT_PANE_HEADER + tokens.HEIGHT_ROW * 7 + 4)
    splitter.setSizes([560, 280])
    column.addWidget(splitter)

    widget_table = TableWidget(3, 3, fill=1, align={2: 'center'})
    widget_table.setHorizontalHeaderLabels(['Programm', 'Version', 'Status'])
    from PySide6.QtWidgets import QTableWidgetItem
    widget_table.set_group_row(0, 'Zusatzprogramme')
    for row, (name, version, state, word) in enumerate([('Ghostscript', '10.06.0', 'error', 'Fehlt'),
                                                        ('LibreOffice', '25.8.1', 'warning', 'Update verfügbar')], 1):
        widget_table.setItem(row, 0, QTableWidgetItem(name))
        widget_table.setItem(row, 1, QTableWidgetItem(version))
        status = QTableWidgetItem(word)
        status.setData(STATE_ROLE, state)
        widget_table.setItem(row, 2, status)
    widget_table.setFixedHeight(tokens.HEIGHT_ROW * 4 + 2)
    column.addWidget(widget_table)

    column.addWidget(Banner('info', 'Die Suche läuft weiter, während die Verbindung geprüft wird.'))
    column.addWidget(Banner('warning', 'Ghostscript fehlt. PDF/A ist erst nach der Installation möglich.',
                            action=Button('Installieren', primary=True)))
    column.addWidget(Banner('error', 'Signatur nicht lesbar. Installation abgebrochen.', closable=True))
    column.addWidget(Banner('ready', 'Ghostscript 10.06.0 ist bereit.'))

    symbols = Section('Liniensymbole')
    grid = QWidget()
    from PySide6.QtWidgets import QGridLayout
    layout = QGridLayout(grid)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(tokens.SPACE_L)
    layout.setVerticalSpacing(tokens.SPACE_S)
    for number, name in enumerate(icons.NAMES):
        label = QLabel()
        label.setPixmap(icons.pixmap(name, tokens.palette(root).text))
        caption = Hint(name, wrap=False)
        layout.addWidget(label, number // 6, (number % 6) * 2)
        layout.addWidget(caption, number // 6, (number % 6) * 2 + 1)
    symbols.add(grid)
    column.addWidget(symbols)
    column.addStretch(1)
    set_theme(root, mode)
    return root


def _toolbar_section():
    """Vorschau-Werkzeugleiste nach Vorlage ``vorschau-werkzeugleiste-0393``."""
    section = Section('Werkzeugleiste (Vorlage 0393)')
    view = SegmentedGroup(['Bild', 'Text', 'Beides'], compact=True)
    view.setCurrentIndex(2)
    zoom_value = NumberField(5, 1600, 53, suffix=' %')
    zoom_value.setFixedWidth(56)
    zoom = ToolGroup([IconButton('minus', 'Verkleinern'), zoom_value, IconButton('plus', 'Vergrößern')])
    mode = Choice(['Seitenbreite', 'Ganze Seite', '100 %'])
    mode.setFixedWidth(120)
    tool = SegmentedGroup((('', 'hand'), ('', 'text')),
                          icons={'hand': ('hand', 'Handwerkzeug'), 'text': ('text-cursor', 'Textauswahl')})
    page_value = NumberField(1, 2, 1)
    page_value.setFixedWidth(44)
    page = ToolGroup([IconButton('chevron-left', 'Vorherige Seite'), page_value, 'von 2',
                      IconButton('chevron-right', 'Nächste Seite')])
    search_field = TextField('schreibtisch', width=150)
    search_field.addAction(icons.icon('search', search_field), search_field.ActionPosition.LeadingPosition)
    search = ToolGroup([search_field, IconButton('chevron-up', 'Vorherige Fundstelle'), QLabel('2 / 6'),
                        IconButton('chevron-down', 'Nächste Fundstelle')])
    section.add(_row(view, zoom, mode, tool, page, search, IconButton('more', 'Weitere Aktionen'), stretch=False))
    # Anpassen (Vorlage werkzeugleiste-anpassen-0399): Rahmen mit Greiffeld, eine Gruppe beim Ziehen
    frames = []
    for widget in (SegmentedGroup(['Bild', 'Text', 'Beides'], compact=True),
                   ToolGroup([IconButton('minus', 'Verkleinern'), 'Zoom', IconButton('plus', 'Vergrößern')]),
                   SegmentedGroup((('', 'hand'), ('', 'text')),
                                  icons={'hand': ('hand', 'Handwerkzeug'), 'text': ('text-cursor', 'Textauswahl')})):
        frame = DragFrame(widget)
        frame.set_active(True)
        frames.append(frame)
    frames[2].set_lifted(True)
    section.add(_row(Hint('Anpassen:', wrap=False), *frames, stretch=False))
    return section


def _additions_section(mode):
    """Bausteine aus den Rückmeldungen zu 21c/21d."""
    section = Section('Eingaben, Baum, Aktionszellen')
    number = DecimalField(decimals=6, suffix=' MiB', width=120)
    number.setValue(1.25)
    stamp = DateTimeField()
    from PySide6.QtCore import QDate, QDateTime, QTime
    stamp.setDateTime(QDateTime(QDate(2026, 11, 6), QTime(21, 35)))
    day = DateField()
    day.setDate(QDate(2026, 11, 6))
    size = SizeField()
    size.set_bytes(2_600_000)
    section.add(_row(number, size, day, stamp, Button('Entfernen', danger=True, icon='delete'),
                     IconButton('undo', 'Rückgängig'), IconButton('redo', 'Wiederholen')))
    swatches = [Swatch(color) for color in ('#d93f3f', '#e8a33d', '#3d8be8', 'kein-wert')]
    section.add(_row(Hint('Verweis:', wrap=False), Link('Programme und Updates'), _disabled(Button('Speichern', primary=True)),
                     StatusButton('ready', 'Verbunden'), StatusButton('warning', 'Wird geprüft')))
    section.add(_row(*[_labelled(sw, text) for sw, text in zip(swatches, ('Rot', 'Orange', 'Blau', 'ohne Farbe'))]))
    from .widgets import AccountButton, ColorChoice
    section.add(_row(AccountButton('Privat', 'blau'), AccountButton('Büro', 'orange', 'warning'),
                     ColorChoice('gruen', taken=('blau', 'orange'))))
    from .widgets import Chip, Rating
    section.add(_row(Rating(4), Rating(2, editable=True), Chip('vermutlich', removable=False, tone='warning'),
                     Chip('aus Name', removable=False, tone='warning'), Chip('Urlaub 2026', removable=False)))
    from PySide6.QtWidgets import QMenu
    open_menu = QMenu()
    open_menu.addAction('Öffnen')
    open_menu.addAction('Im Browser (Drive)')
    blocked = SplitButton('folder', 'Ordner', QMenu())
    blocked.set_main_enabled(False, 'Datei liegt nur auf der NAS')
    compact = SplitButton('open-external', 'Öffnen', QMenu())
    compact.set_compact(True)
    section.add(_row(Hint('Geteilt:', wrap=False), SplitButton('open-external', 'Öffnen', open_menu), blocked, compact,
                     Choice(['nas.example', '192.0.2.20'], editable=True, placeholder='Adresse der NAS')))
    from PySide6.QtWidgets import QTreeWidgetItem
    tree = TreeWidget()
    tree.setHeaderLabels(['NAS-Ordner'])
    home = QTreeWidgetItem(['home'])
    for name in ('Dokumente', 'Downloads'):
        home.addChild(QTreeWidgetItem([name]))
    home.child(0).addChild(QTreeWidgetItem(['Rechnungen']))
    shared = QTreeWidgetItem(['Für mich freigegeben'])
    shared.addChild(QTreeWidgetItem(['Aufklappen zum Laden …']))
    tree.addTopLevelItems([home, shared])
    home.setExpanded(True)
    tree.setCurrentItem(home.child(1))
    tree.setFixedHeight(tokens.HEIGHT_ROW * 6)
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, 'kit-gallery-actions', mode)
    settings.clear()
    actions = Table(fill=0, settings=settings,
                    widths={2: ActionDelegate.width_for(tree, 'Entfernen')})
    model = QStandardItemModel(0, 3)
    model.setHorizontalHeaderLabels(['Modell', 'Status', ''])
    for name, state, word in (('PaddleOCR Deutsch', 'ready', 'Installiert'), ('Tesseract Englisch', 'neutral', 'Nicht installiert')):
        status = QStandardItem(word)
        status.setData(state, STATE_ROLE)
        model.appendRow([QStandardItem(name), status, QStandardItem()])
    actions.setModel(model)
    actions.setItemDelegateForColumn(2, ActionDelegate(actions, lambda index: 'Entfernen' if index.row() == 0 else 'Installieren',
                                                       danger=False))
    actions.setFixedHeight(tokens.HEIGHT_ROW * 3 + 2)
    section.add(_row(tree, actions, stretch=False))
    history = Table(fill=0, settings=settings, align={1: 'right'})
    data = QStandardItemModel(0, 3)
    data.setHorizontalHeaderLabels(['Suche', 'Verwendet', 'Standard'])
    for title, text, chips, used, default in ((None, 'schreibtisch', ('Ähnliche Begriffe',), '4 ×', True),
                                              (None, 'urlaub', ('Speicherort: photo', 'Treffertyp: Dateien'), '1 ×', False),
                                              ('test', 'Urlaub', ('Trefferquelle: Dateiname',), '1 ×', False)):
        cell = QStandardItem(text)
        cell.setData(chips, CHIPS_ROLE)
        if title:
            cell.setData(title, TITLE_ROLE)
        choice = QStandardItem()
        choice.setCheckState(Qt.CheckState.Checked if default else Qt.CheckState.Unchecked)
        data.appendRow([cell, QStandardItem(used), choice])
    history.setModel(data)
    history.setItemDelegateForColumn(0, ChipDelegate(history))
    history.setItemDelegateForColumn(2, RadioDelegate(history))
    history.resizeRowsToContents()
    history.setFixedHeight(tokens.HEIGHT_ROW * 5)
    section.add(history)
    return section


def _step_one_section():
    """Baukasten Schritt 1: Fortschritt, Reiter, Listen, Textflächen, Auswahlpunkte."""
    from .views import ListWidget, ProgressBar, RadioGroup, Tabs, TextArea, TextView
    section = Section('Fortschritt, Reiter, Listen, Text, Auswahlpunkte')
    counted = ProgressBar(text=True)
    counted.setRange(0, 12)
    counted.setValue(7)
    counted.setFormat('%v / %m Dateien geprüft')
    plain = ProgressBar()
    plain.setValue(40)
    busy = ProgressBar(busy=True)
    busy._phase = 0.45
    for bar in (counted, plain, busy):
        bar.setFixedWidth(220)
    section.add(_row(counted, plain, busy))
    tabs = Tabs()
    tabs.addTab(Hint('Gespeicherte Suchen'), 'Gespeichert (3)')
    tabs.addTab(Hint('Verlauf'), 'Verlauf (12)')
    tabs.setFixedSize(260, 96)
    listing = ListWidget()
    for name in ('Dokumente', 'Bilder', 'Tabellen', 'Präsentationen'):
        listing.addItem(name)
    listing.item(0).setFlags(listing.item(0).flags() | Qt.ItemFlag.ItemIsUserCheckable)
    listing.item(0).setCheckState(Qt.CheckState.Checked)
    listing.setCurrentRow(1)
    listing.setFixedSize(180, listing.rows_height(4))
    placement = RadioGroup([('Neben dem Original', 'adjacent'), ('In Unterordner', 'subfolder'), ('Original ersetzen', 'replace')])
    placement.add_detail('subfolder', TextField('OCR', width=160))
    placement.set_value('subfolder')
    from .views import StepList
    steps = StepList(('Konto', 'Anmeldung', 'Speicherorte'))
    steps.set_state(0, 'fertig')
    steps.set_state(1, 'warnung')
    steps.set_optional(2, True)
    steps.set_step_enabled(2, False)
    steps.select(1)
    steps.setFixedHeight(steps.rows_height(3))
    section.add(_row(tabs, listing, placement, steps))
    from .views import TabStrip
    strip = TabStrip()
    strip.add('Prüfergebnisse (5)', buttons=[Button('Gewählte markieren'), Button('Markierung entfernen')])
    strip.add('OCR-Ergebnisse · letzter Lauf (4)', buttons=[Button('Im Ordner zeigen'), Button('Öffnen')])
    section.add(strip)
    notes = TextView('<b>Version 2.1</b>: Neue Sprachmodelle. <a href="https://example.invalid">Änderungen</a>')
    notes.setFixedSize(300, 72)
    log = TextArea('12:01 Anmeldung\n12:02 Suche „Rechnung“ (41 Treffer)', read_only=True, mono=True, wrap=False, lines=3)
    log.setFixedWidth(300)
    section.add(_row(notes, log))
    section.add(TextArea(placeholder='Notiz zur Suche', lines=2))
    return section


def _step_one_b_section():
    """Baukasten Schritt 1b: Hervorhebung, Rahmen, Einfügelinie, Hinweis mit Ton."""
    from .layout import Frame, InsertionLine
    section = Section('Hervorhebung, Rahmen, Einfügelinie, Hinweise')
    search = Button('Suchen', primary=True)
    dirty = Button('Suche aktualisieren', primary=True)
    dirty.set_attention(True)
    blocked = _disabled(Button('Suche aktualisieren', primary=True))
    blocked.set_attention(True)
    section.add(_row(search, dirty, blocked))
    condition = Frame()
    condition_row = QHBoxLayout(condition)
    condition_row.setContentsMargins(8, 6, 8, 6)
    condition_row.addWidget(QLabel('Dateityp ist PDF'))
    group = Frame(tone='accent')
    group_column = QVBoxLayout(group)
    group_column.setContentsMargins(8, 8, 8, 8)
    for text in ('Name enthält „Rechnung“', 'Name enthält „Beleg“'):
        row = Frame()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(8, 6, 8, 6)
        row_layout.addWidget(QLabel(text))
        group_column.addWidget(row)
    line = InsertionLine(group)
    group.setFixedWidth(300)
    group.adjustSize()
    line.show_at(8, group.sizeHint().height() // 2 - 1, 284)
    section.add(_row(condition, group))
    hints = QWidget()
    hints_column = QVBoxLayout(hints)
    hints_column.setContentsMargins(0, 0, 0, 0)
    for tone, text in (('muted', 'Gedämpft: ergänzende Erklärung'), ('info', 'Info: Ergebnis aus dem Zwischenspeicher'),
                       ('warning', 'Hinweis: Suche dauert ungewöhnlich lange'), ('error', 'Fehler: Ausdruck unvollständig')):
        hints_column.addWidget(Hint(text, tone=tone))
    section.add(hints)
    return section


def _formula_section():
    """Auftrag 44 O2: Formel in der Wortzeile (eigene Trennzeichen, zwei Zeilen mit „…“) und
    Markierungsarten im Suchfeld."""
    from .widgets import SearchField, WordLine
    section = Section('Formel und Markierungen (Auftrag 44 O2)')
    formula = WordLine(separator=None, max_lines=2)
    syntax = lambda text: {'text': text, 'kind': 'syntax'}
    word = lambda text, kind='plain': {'text': text, 'key': f'w:{text}', 'kind': kind, 'tooltip': text}
    items = [syntax('ODER('), word('rechnung', 'choice'), syntax(';'), word('quittung'), syntax(')'),
             syntax('·'), syntax('NICHT('), word('entwurf'), syntax(')')]
    items += [item for index in range(6) for item in (syntax('·'), word(f'beleg{index}'))]
    formula.set_words(items)
    formula.setFixedWidth(360)
    section.add(formula)
    field = SearchField('ODER(rechnung; quittung) and Wort1 ODER(beleg')
    field.setFixedWidth(360)
    text = field.text()
    field.set_highlights('pair', [(4, 5), (23, 24)])
    field.set_highlights('operator', [(text.index(' and') + 1, text.index(' and') + 4)])
    field.set_highlights('placeholder', [(text.index('Wort1'), text.index('Wort1') + 5)])
    field.set_highlights('error', [(text.rindex('ODER('), len(text))])
    section.add(field)
    return section


def _function_section():
    """Auftrag 44 Nacharbeit (Entwurf 0500d): Funktionen, Meldungen, Kästchen am Cursor."""
    from .widgets import Hint, SearchField, WordLine
    section = Section('Funktionen, Meldungen, Kästchen (Auftrag 44 Nacharbeit)')
    syntax = lambda text: {'text': text, 'kind': 'syntax'}
    function = lambda text: {'text': text, 'kind': 'function'}
    word = lambda text: {'text': text, 'key': f'w:{text}', 'kind': 'plain', 'tooltip': text}
    formula = WordLine(separator=None, max_lines=2)
    formula.set_words([word('Strom'), syntax('·'), function('ODER'), syntax('('), word('Rechnung'), syntax(';'),
                       word('Angebot'), syntax(')'), {'text': 'Klammer ergänzt', 'kind': 'notice'}])
    formula.set_scope('nur im Namen · nur Synology Drive, Für mich freigegeben, Team-Ordner')
    formula.setFixedWidth(520)
    section.add(formula)
    error = WordLine(separator=None, max_lines=2)
    error.set_words([{'text': 'NICHT erwartet ein Argument. Für „weder noch“: NICHT(ODER(…; …))', 'kind': 'error'}])
    error.setFixedWidth(520)
    section.add(error)
    text = 'Strom ODER(Rechnung; '
    hint = SearchField(text)
    hint.popup_needs_focus = False  # Galerie: Kästchen auch ohne Fokus zeigen
    hint.setFixedWidth(360)
    hint.set_highlights('function', [(6, 10)])
    hint.setCursorPosition(len(text))
    hint.set_hint('ODER(Wort1; <b>[Wort2]</b>; …)')
    section.add(hint)
    section.add(Hint('Inhalt unter dem Feld (das Kästchen liegt darüber)', wrap=False))
    section.add(Hint(' ', wrap=False))
    names = SearchField('Strom N')
    names.popup_needs_focus = False
    names.setFixedWidth(360)
    names.setCursorPosition(7)
    names.set_completions(['NICHT'], 6, 7, suffix='(')
    section.add(names)
    section.add(Hint('Liste der Funktionsnamen: Pfeiltasten wählen, Enter oder Tab setzt ein, Esc schließt', wrap=False))
    section.add(Hint(' ', wrap=False))
    return section


def _labelled(swatch, text):
    return _row(swatch, Hint(text, wrap=False), stretch=False)


def _disabled(widget):
    widget.setEnabled(False)
    return widget


def build_window():
    window = QWidget()
    window.setWindowTitle('Baukasten-Galerie')
    row = QHBoxLayout(window)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    for mode in ('light', 'dark'):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(build(mode))
        row.addWidget(area)
    window.resize(1500, 950)
    return window


def save(directory, *, width=860):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    images = {}
    for mode, name in (('light', 'kit-hell.png'), ('dark', 'kit-dunkel.png')):
        widget = build(mode)
        widget.resize(width, widget.sizeHint().height())
        widget.show()
        for _ in range(3):
            QApplication.processEvents()
            layout = widget.layout()
            height = layout.heightForWidth(width) if layout.hasHeightForWidth() else -1
            widget.resize(width, max(height, layout.sizeHint().height()))
        QApplication.processEvents()
        image = widget.grab()
        image.setDevicePixelRatio(1)
        _hidpi(widget, image).save(str(directory / name))
        images[mode] = directory / name
        widget.close()
    from PySide6.QtGui import QImage, QPainter
    light, dark = QImage(str(images['light'])), QImage(str(images['dark']))
    both = QImage(light.width() + dark.width(), max(light.height(), dark.height()), QImage.Format.Format_ARGB32)
    both.fill(0)
    painter = QPainter(both)
    painter.drawImage(0, 0, light)
    painter.drawImage(light.width(), 0, dark)
    painter.end()
    both.save(str(directory / 'kit-galerie.png'))
    return [images['light'], images['dark'], directory / 'kit-galerie.png']


def _hidpi(widget, fallback):
    """Rendering mit Faktor 2 für scharfe Abnahmebilder."""
    from PySide6.QtGui import QPixmap
    image = QPixmap(widget.size() * 2)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    widget.render(image)
    return image if not image.isNull() else fallback


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', help='Ordner für die Abnahmebilder')
    parser.add_argument('--width', type=int, default=860)
    parser.add_argument('--no-show', action='store_true', help='nur speichern, kein Fenster')
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if args.out:
        for path in save(args.out, width=args.width):
            print(path)
    if args.no_show or (args.out and QApplication.platformName() == 'offscreen'):
        return 0
    window = build_window()
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
