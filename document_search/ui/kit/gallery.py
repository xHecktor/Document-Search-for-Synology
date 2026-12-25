"""Gallery of all components, light and dark next to each other.

    python -m document_search.ui.kit.gallery              # show the window
    python -m document_search.ui.kit.gallery --out DIR    # save images
    QT_QPA_PLATFORM=offscreen python -m document_search.ui.kit.gallery --out DIR

Saves ``kit-light.png``, ``kit-dark.png`` and ``kit-gallery.png`` (both next
to each other), each with device pixel ratio 2.
"""

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget)

from . import icons, tokens
from .layout import Banner, DragFrame, EmptyState, Form, MatrixForm, PaneHeader, Section, Splitter, StepCard
from .style import protect_layouts, set_theme
from .table import CHIPS_ROLE, GROUP_ROLE, STATE_ROLE, TITLE_ROLE, ActionDelegate, ChipDelegate, RadioDelegate, Table, TableWidget, TreeWidget
from .buttons import Button, Link, SplitButton, StatusButton, IconButton, SegmentedGroup, ToolGroup
from .fields import CheckBox, Choice, DateField, DateTimeField, DecimalField, NumberField, SizeField, TextField
from .marks import Chip, Swatch
from .texts import ExampleBox, Heading, Hint, PathLabel, StatusDot, StatusLine

LONG_PATH = r'C:\Users\example\Downloads\Invoices and receipts\2019\Household\Repairs\sample-invoice-2019-03_final.pdf'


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
    model.setHorizontalHeaderLabels(['File', 'Folder', 'Result', 'Pages'])
    rows = [
        ('group', 'Downloads'),
        ('sample_fax.pdf', r'C:\Users\example\Downloads', ('error', 'No text'), '1'),
        ('manual of a sample device.pdf', r'C:\Users\example\Downloads', ('ready', 'Searchable'), '80'),
        ('group', 'Invoices and receipts'),
        ('sample-invoice-2019-03.pdf', r'C:\Users\example\Downloads\Invoices and receipts\2019\Household\Repairs', ('warning', 'Partly'), '84'),
        ('sample-booklet-1.pdf', r'C:\Users\example\Downloads\Sample folder', ('neutral', 'Not checked'), '16'),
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
    """Gallery widget for ``'light'`` or ``'dark'``."""
    root = QWidget()
    set_theme(root, mode)
    root.setPalette(tokens.qpalette(mode == 'dark'))
    root.setAutoFillBackground(True)
    root.setObjectName(f'kitGallery_{mode}')
    column = QVBoxLayout(root)
    column.setContentsMargins(tokens.SPACE_XL, tokens.SPACE_XL, tokens.SPACE_XL, tokens.SPACE_XL)
    column.setSpacing(tokens.SPACE_L)
    column.addWidget(Heading('UI kit ' + ('dark' if mode == 'dark' else 'light')))
    column.addWidget(Hint('All components of document_search/ui/kit. Values from tokens.py.'))

    buttons = Section('Buttons')
    buttons.add(_row(Button('Save', primary=True), Button('Cancel'), Button('Choose folder …', icon='folder'),
                     _disabled(Button('Disabled'))))
    icon_row = [IconButton(name, name) for name in ('zoom-out', 'zoom-in', 'fit-width', 'fit-page', 'rotate',
                                                    'chevron-left', 'chevron-right', 'search', 'refresh', 'more')]
    checked = IconButton('text-view', 'Text view', checkable=True)
    checked.setChecked(True)
    buttons.add(_row(*icon_row, checked))
    segmented = SegmentedGroup(['Image', 'Text', 'Both'])
    segmented.setCurrentIndex(2)
    buttons.add(_row(segmented, SegmentedGroup([('Saved', 'saved'), ('History', 'history')])))
    column.addWidget(buttons)

    column.addWidget(_toolbar_section())
    column.addWidget(_additions_section(mode))
    column.addWidget(_step_one_section())
    column.addWidget(_step_one_b_section())
    column.addWidget(_formula_section())
    column.addWidget(_function_section())

    states = Section('State, chips, example, path')
    states.add(StatusLine('ready', 'Signed in', 'as example · last confirmed 05.11.2026 08:29'))
    states.add(StatusLine('warning', 'Update available', 'LibreOffice 25.8.2'))
    states.add(StatusLine('error', 'Missing', 'Ghostscript is needed for PDF/A'))
    states.add(StatusLine('neutral', 'Not checked'))
    states.add(_row(*[StatusDot(state) for state in tokens.STATES]))
    selected = Chip('Marked: all', selected=True)
    states.add(_row(Chip('Result: no text or partly'), selected, Chip('Display only', removable=False)))
    states.add(ExampleBox('invoice.pdf → invoice_OCR.pdf'))
    states.add(PathLabel(LONG_PATH))
    wrapped = PathLabel(LONG_PATH, wrap=True)
    wrapped.setMaximumWidth(360)
    states.add(wrapped)
    column.addWidget(states)

    form_section = Section('Connection')
    form = Form()
    form.add_row('DSM address (HTTPS, with port)', _field('https://nas.example:5001'))
    form.add_row('Sign-in', StatusLine('ready', 'Signed in', 'as example'), [Button('Sign out')])
    form.add_row('User account', _field('example', 320), help_text='Account with access to Universal Search.')
    form.add_row('Network timeout', NumberField(1, 600, 30, suffix=' s'))
    form.add_row('OCR engine', Choice(['Automatic (prefers PaddleOCR)', 'Tesseract']), [Button('Manage languages …')])
    form_section.add(form)
    column.addWidget(form_section)

    from .fields import LimitField
    limits = Section('Size limits', actions=[Button('Restore defaults')])
    matrix = MatrixForm(('Home network', 'Away'))
    matrix.add_group('Automatic preview up to')
    matrix.add_row('On this PC', [LimitField(50), '(same)'], tip='Local, always kept locally, cache.')
    preview_home, preview_away = LimitField(20), LimitField(2)
    matrix.add_row('Online only', [preview_home, preview_away])
    matrix.add_group('Open without asking up to')
    open_home, open_away = LimitField(None, unlimited=True), LimitField(10, unlimited=True)
    matrix.add_row('Online only', [open_home, open_away])
    matrix.add_note('0 MB: always ask.')
    preview_home.cap_by(open_home)
    preview_away.cap_by(open_away)
    limits.add(matrix)
    column.addWidget(limits)

    advanced = Section('Advanced', collapsible=True, expanded=False,
                       summary='CA file, Drive web address, network timeout')
    advanced.add(QLabel('Content'))
    column.addWidget(advanced)

    step = StepCard(3, 'Choose storage', 'Where the finished PDFs are written.')
    step.add(CheckBox('Store finished files automatically', checked=True))
    step.add(ExampleBox(r'C:\Users\example\Downloads\invoice.pdf → invoice_OCR.pdf'))
    step.set_footer([Button('Back'), Button('Hand over', primary=True)], note='Hot folder task: default')
    column.addWidget(step)
    column.addWidget(StepCard(1, 'Choose and check PDF files', collapsible=True, expanded=False,
                              summary='Downloads · 131 PDFs · checked 01.11.2026 18:53'))

    pane = QWidget()
    pane_column = QVBoxLayout(pane)
    pane_column.setContentsMargins(0, 0, 0, 0)
    pane_column.setSpacing(0)
    pane_column.addWidget(PaneHeader('Results', detail='6 files · 2 folders',
                                     actions=[IconButton('list', 'List'), IconButton('tiles', 'Tiles'),
                                              IconButton('map', 'Map'), IconButton('fit', 'Show all photos'),
                                              IconButton('detach', 'Detach'), IconButton('columns', 'Columns')]))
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
    preview_column.addWidget(PaneHeader('Preview', actions=[IconButton('zoom-out', 'Zoom out'),
                                                             IconButton('zoom-in', 'Zoom in')]))
    preview_column.addWidget(EmptyState('No file selected', 'Click a result to see the preview.',
                                        icon='file'), 1)
    splitter.addWidget(preview)
    splitter.setMinimumHeight(tokens.HEIGHT_PANE_HEADER + tokens.HEIGHT_ROW * 7 + 4)
    splitter.setSizes([560, 280])
    column.addWidget(splitter)

    widget_table = TableWidget(3, 3, fill=1, align={2: 'center'})
    widget_table.setHorizontalHeaderLabels(['Program', 'Version', 'Status'])
    from PySide6.QtWidgets import QTableWidgetItem
    widget_table.set_group_row(0, 'Programs')
    for row, (name, version, state, word) in enumerate([('Ghostscript', '10.06.0', 'error', 'Missing'),
                                                        ('LibreOffice', '25.8.1', 'warning', 'Update available')], 1):
        widget_table.setItem(row, 0, QTableWidgetItem(name))
        widget_table.setItem(row, 1, QTableWidgetItem(version))
        status = QTableWidgetItem(word)
        status.setData(STATE_ROLE, state)
        widget_table.setItem(row, 2, status)
    widget_table.setFixedHeight(tokens.HEIGHT_ROW * 4 + 2)
    column.addWidget(widget_table)

    column.addWidget(Banner('info', 'The search continues while the connection is checked.'))
    column.addWidget(Banner('warning', 'Ghostscript is missing. PDF/A is possible only after installing it.',
                            action=Button('Install', primary=True)))
    column.addWidget(Banner('error', 'Signature not readable. Installation canceled.', closable=True))
    column.addWidget(Banner('ready', 'Ghostscript 10.06.0 is ready.'))

    symbols = Section('Line icons')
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
    """Toolbar of the preview."""
    section = Section('Toolbar')
    view = SegmentedGroup(['Image', 'Text', 'Both'], compact=True)
    view.setCurrentIndex(2)
    zoom_value = NumberField(5, 1600, 53, suffix=' %')
    zoom_value.setFixedWidth(56)
    zoom = ToolGroup([IconButton('minus', 'Zoom out'), zoom_value, IconButton('plus', 'Zoom in')])
    mode = Choice(['Page width', 'Whole page', '100 %'])
    mode.setFixedWidth(120)
    tool = SegmentedGroup((('', 'hand'), ('', 'text')),
                          icons={'hand': ('hand', 'Hand tool'), 'text': ('text-cursor', 'Text selection')})
    page_value = NumberField(1, 2, 1)
    page_value.setFixedWidth(44)
    page = ToolGroup([IconButton('chevron-left', 'Previous page'), page_value, 'of 2',
                      IconButton('chevron-right', 'Next page')])
    search_field = TextField('desk', width=150)
    search_field.addAction(icons.icon('search', search_field), search_field.ActionPosition.LeadingPosition)
    search = ToolGroup([search_field, IconButton('chevron-up', 'Previous match'), QLabel('2 / 6'),
                        IconButton('chevron-down', 'Next match')])
    section.add(_row(view, zoom, mode, tool, page, search, IconButton('more', 'More actions'), stretch=False))
    # Customising: frame with a grip, one group while dragging
    frames = []
    for widget in (SegmentedGroup(['Image', 'Text', 'Both'], compact=True),
                   ToolGroup([IconButton('minus', 'Zoom out'), 'Zoom', IconButton('plus', 'Zoom in')]),
                   SegmentedGroup((('', 'hand'), ('', 'text')),
                                  icons={'hand': ('hand', 'Hand tool'), 'text': ('text-cursor', 'Text selection')})):
        frame = DragFrame(widget)
        frame.set_active(True)
        frames.append(frame)
    frames[2].set_lifted(True)
    section.add(_row(Hint('Customise:', wrap=False), *frames, stretch=False))
    return section


def _additions_section(mode):
    """Tables, trees and cells with buttons, chips and radio buttons."""
    section = Section('Inputs, tree, action cells')
    number = DecimalField(decimals=6, suffix=' MiB', width=120)
    number.setValue(1.25)
    stamp = DateTimeField()
    from PySide6.QtCore import QDate, QDateTime, QTime
    stamp.setDateTime(QDateTime(QDate(2026, 11, 6), QTime(21, 35)))
    day = DateField()
    day.setDate(QDate(2026, 11, 6))
    size = SizeField()
    size.set_bytes(2_600_000)
    section.add(_row(number, size, day, stamp, Button('Remove', danger=True, icon='delete'),
                     IconButton('undo', 'Undo'), IconButton('redo', 'Redo')))
    swatches = [Swatch(color) for color in ('#d93f3f', '#e8a33d', '#3d8be8', 'no-value')]
    section.add(_row(Hint('Link:', wrap=False), Link('Programs and updates'), _disabled(Button('Save', primary=True)),
                     StatusButton('ready', 'Connected'), StatusButton('warning', 'Checking')))
    section.add(_row(*[_labelled(sw, text) for sw, text in zip(swatches, ('Red', 'Orange', 'Blue', 'no colour'))]))
    from .marks import AccountButton, ColorChoice
    section.add(_row(AccountButton('Private', 'blue'), AccountButton('Office', 'orange', 'warning'),
                     ColorChoice('green', taken=('blue', 'orange'))))
    from .marks import Chip, Rating
    section.add(_row(Rating(4), Rating(2, editable=True), Chip('probably', removable=False, tone='warning'),
                     Chip('from the name', removable=False, tone='warning'), Chip('Holiday 2026', removable=False)))
    from PySide6.QtWidgets import QMenu
    open_menu = QMenu()
    open_menu.addAction('Open')
    open_menu.addAction('In the browser (Drive)')
    blocked = SplitButton('folder', 'Folder', QMenu())
    blocked.set_main_enabled(False, 'The file is only on the NAS')
    compact = SplitButton('open-external', 'Open', QMenu())
    compact.set_compact(True)
    section.add(_row(Hint('Split:', wrap=False), SplitButton('open-external', 'Open', open_menu), blocked, compact,
                     Choice(['nas.example', '192.0.2.20'], editable=True, placeholder='Address of the NAS')))
    from PySide6.QtWidgets import QTreeWidgetItem
    tree = TreeWidget()
    tree.setHeaderLabels(['NAS folder'])
    home = QTreeWidgetItem(['home'])
    for name in ('Documents', 'Downloads'):
        home.addChild(QTreeWidgetItem([name]))
    home.child(0).addChild(QTreeWidgetItem(['Invoices']))
    shared = QTreeWidgetItem(['Shared with me'])
    shared.addChild(QTreeWidgetItem(['Expand to load …']))
    tree.addTopLevelItems([home, shared])
    home.setExpanded(True)
    tree.setCurrentItem(home.child(1))
    tree.setFixedHeight(tokens.HEIGHT_ROW * 6)
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, 'kit-gallery-actions', mode)
    settings.clear()
    actions = Table(fill=0, settings=settings,
                    widths={2: ActionDelegate.width_for(tree, 'Remove')})
    model = QStandardItemModel(0, 3)
    model.setHorizontalHeaderLabels(['Model', 'Status', ''])
    for name, state, word in (('PaddleOCR German', 'ready', 'Installed'), ('Tesseract English', 'neutral', 'Not installed')):
        status = QStandardItem(word)
        status.setData(state, STATE_ROLE)
        model.appendRow([QStandardItem(name), status, QStandardItem()])
    actions.setModel(model)
    actions.setItemDelegateForColumn(2, ActionDelegate(actions, lambda index: 'Remove' if index.row() == 0 else 'Install',
                                                       danger=False))
    actions.setFixedHeight(tokens.HEIGHT_ROW * 3 + 2)
    section.add(_row(tree, actions, stretch=False))
    history = Table(fill=0, settings=settings, align={1: 'right'})
    data = QStandardItemModel(0, 3)
    data.setHorizontalHeaderLabels(['Search', 'Used', 'Default'])
    for title, text, chips, used, default in ((None, 'desk', ('Similar terms',), '4 ×', True),
                                              (None, 'holiday', ('Storage location: photo', 'Result type: files'), '1 ×', False),
                                              ('test', 'Holiday', ('Source of the result: filename',), '1 ×', False)):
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
    """Progress, tabs, lists, text areas, radio buttons."""
    from .views import ListWidget, ProgressBar, RadioGroup, Tabs, TextArea, TextView
    section = Section('Progress, tabs, lists, text, radio buttons')
    counted = ProgressBar(text=True)
    counted.setRange(0, 12)
    counted.setValue(7)
    counted.setFormat('%v / %m files checked')
    plain = ProgressBar()
    plain.setValue(40)
    busy = ProgressBar(busy=True)
    busy._phase = 0.45
    for bar in (counted, plain, busy):
        bar.setFixedWidth(220)
    section.add(_row(counted, plain, busy))
    tabs = Tabs()
    tabs.addTab(Hint('Saved searches'), 'Saved (3)')
    tabs.addTab(Hint('History'), 'History (12)')
    tabs.setFixedSize(260, 96)
    listing = ListWidget()
    for name in ('Documents', 'Images', 'Spreadsheets', 'Presentations'):
        listing.addItem(name)
    listing.item(0).setFlags(listing.item(0).flags() | Qt.ItemFlag.ItemIsUserCheckable)
    listing.item(0).setCheckState(Qt.CheckState.Checked)
    listing.setCurrentRow(1)
    listing.setFixedSize(180, listing.rows_height(4))
    placement = RadioGroup([('Next to the original', 'adjacent'), ('In a subfolder', 'subfolder'), ('Replace the original', 'replace')])
    placement.add_detail('subfolder', TextField('OCR', width=160))
    placement.set_value('subfolder')
    from .views import StepList
    steps = StepList(('Account', 'Sign-in', 'Storage locations'))
    steps.set_state(0, 'done')
    steps.set_state(1, 'warning')
    steps.set_optional(2, True)
    steps.set_step_enabled(2, False)
    steps.select(1)
    steps.setFixedHeight(steps.rows_height(3))
    section.add(_row(tabs, listing, placement, steps))
    from .views import TabStrip
    strip = TabStrip()
    strip.add('Check results (5)', buttons=[Button('Mark selected'), Button('Unmark')])
    strip.add('OCR results · last run (4)', buttons=[Button('Show in folder'), Button('Open')])
    section.add(strip)
    notes = TextView('<b>Version 2.1</b>: new language models. <a href="https://example.invalid">Changes</a>')
    notes.setFixedSize(300, 72)
    log = TextArea('12:01 Sign-in\n12:02 Search “invoice” (41 results)', read_only=True, mono=True, wrap=False, lines=3)
    log.setFixedWidth(300)
    section.add(_row(notes, log))
    section.add(TextArea(placeholder='Note about the search', lines=2))
    return section


def _step_one_b_section():
    """Emphasis, frames, insertion line, hint with a tone."""
    from .layout import Frame, InsertionLine
    section = Section('Emphasis, frames, insertion line, hints')
    search = Button('Search', primary=True)
    dirty = Button('Update search', primary=True)
    dirty.set_attention(True)
    blocked = _disabled(Button('Update search', primary=True))
    blocked.set_attention(True)
    section.add(_row(search, dirty, blocked))
    condition = Frame()
    condition_row = QHBoxLayout(condition)
    condition_row.setContentsMargins(8, 6, 8, 6)
    condition_row.addWidget(QLabel('File type is PDF'))
    group = Frame(tone='accent')
    group_column = QVBoxLayout(group)
    group_column.setContentsMargins(8, 8, 8, 8)
    for text in ('Name contains “invoice”', 'Name contains “receipt”'):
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
    for tone, text in (('muted', 'Muted: additional explanation'), ('info', 'Info: result from the cache'),
                       ('warning', 'Warning: the search takes unusually long'), ('error', 'Error: incomplete expression')):
        hints_column.addWidget(Hint(text, tone=tone))
    section.add(hints)
    return section


def _formula_section():
    """Formula in the line of words (own separators, two lines with "…") and
    kinds of marks in the search field."""
    from .search_field import SearchField
    from .word_line import WordLine
    section = Section('Formula and marks')
    formula = WordLine(separator=None, max_lines=2)
    syntax = lambda text: {'text': text, 'kind': 'syntax'}
    word = lambda text, kind='plain': {'text': text, 'key': f'w:{text}', 'kind': kind, 'tooltip': text}
    items = [syntax('OR('), word('invoice', 'choice'), syntax(';'), word('receipt'), syntax(')'),
             syntax('·'), syntax('NOT('), word('draft'), syntax(')')]
    items += [item for index in range(6) for item in (syntax('·'), word(f'bill{index}'))]
    formula.set_words(items)
    formula.setFixedWidth(360)
    section.add(formula)
    field = SearchField('OR(invoice; receipt) and Word1 OR(bill')
    field.setFixedWidth(360)
    text = field.text()
    field.set_highlights('pair', [(4, 5), (23, 24)])
    field.set_highlights('operator', [(text.index(' and') + 1, text.index(' and') + 4)])
    field.set_highlights('placeholder', [(text.index('Word1'), text.index('Word1') + 5)])
    field.set_highlights('error', [(text.rindex('OR('), len(text))])
    section.add(field)
    return section


def _function_section():
    """Functions, messages, box at the cursor."""
    from .search_field import SearchField
    from .texts import Hint
    from .word_line import WordLine
    section = Section('Functions, messages, box')
    syntax = lambda text: {'text': text, 'kind': 'syntax'}
    function = lambda text: {'text': text, 'kind': 'function'}
    word = lambda text: {'text': text, 'key': f'w:{text}', 'kind': 'plain', 'tooltip': text}
    formula = WordLine(separator=None, max_lines=2)
    formula.set_words([word('Power'), syntax('·'), function('OR'), syntax('('), word('Invoice'), syntax(';'),
                       word('Offer'), syntax(')'), {'text': 'Bracket added', 'kind': 'notice'}])
    formula.set_scope('only in the name · only Synology Drive, Shared with me, Team Folders')
    formula.setFixedWidth(520)
    section.add(formula)
    error = WordLine(separator=None, max_lines=2)
    error.set_words([{'text': 'NOT expects one argument. For “neither nor”: NOT(OR(…; …))', 'kind': 'error'}])
    error.setFixedWidth(520)
    section.add(error)
    text = 'Power OR(Invoice; '
    hint = SearchField(text)
    hint.popup_needs_focus = False  # Gallery: show the box without focus too
    hint.setFixedWidth(360)
    hint.set_highlights('function', [(6, 10)])
    hint.setCursorPosition(len(text))
    hint.set_hint('OR(Word1; <b>[Word2]</b>; …)')
    section.add(hint)
    section.add(Hint('Content below the field (the box lies above it)', wrap=False))
    section.add(Hint(' ', wrap=False))
    names = SearchField('Power N')
    names.popup_needs_focus = False
    names.setFixedWidth(360)
    names.setCursorPosition(7)
    names.set_completions(['NOT'], 6, 7, suffix='(')
    section.add(names)
    section.add(Hint('List of function names: arrow keys choose, Enter or Tab inserts, Esc closes', wrap=False))
    section.add(Hint(' ', wrap=False))
    return section


def _labelled(swatch, text):
    return _row(swatch, Hint(text, wrap=False), stretch=False)


def _disabled(widget):
    widget.setEnabled(False)
    return widget


def build_window():
    window = QWidget()
    window.setWindowTitle('UI kit gallery')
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
    for mode, name in (('light', 'kit-light.png'), ('dark', 'kit-dark.png')):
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
    both.save(str(directory / 'kit-gallery.png'))
    return [images['light'], images['dark'], directory / 'kit-gallery.png']


def _hidpi(widget, fallback):
    """Rendering with factor 2 for sharp images."""
    from PySide6.QtGui import QPixmap
    image = QPixmap(widget.size() * 2)
    image.setDevicePixelRatio(2)
    image.fill(Qt.GlobalColor.transparent)
    widget.render(image)
    return image if not image.isNull() else fallback


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', help='folder for the images')
    parser.add_argument('--width', type=int, default=860)
    parser.add_argument('--no-show', action='store_true', help='only save, no window')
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
