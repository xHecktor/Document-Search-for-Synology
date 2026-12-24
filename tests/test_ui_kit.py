"""Bausteine des UI-Baukastens (offscreen, PySide6)."""

import os
import re
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QPalette, QGuiApplication, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QLabel, QTableWidgetItem, QVBoxLayout, QWidget
from PySide6.QtGui import QColor
from document_search.ui import kit
from document_search.ui.kit import table as table_module
from document_search.ui.kit import tokens
from document_search.ui.kit.widgets import middle_path, wrap_path


def settle(widget=None):
    for _ in range(3):
        QApplication.processEvents()


def model(rows, headings=('Datei', 'Ordner', 'Ergebnis', 'Seiten')):
    result = QStandardItemModel(0, len(headings))
    result.setHorizontalHeaderLabels(list(headings))
    for row in rows:
        result.appendRow([QStandardItem(str(value)) for value in row])
    return result


def memory_settings(name):
    path = Path(tempfile.mkdtemp()) / f'{name}.ini'
    return QSettings(str(path), QSettings.Format.IniFormat)


class TokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_scales_match_handover(self):
        self.assertEqual(tokens.SPACES, (4, 6, 8, 12, 16))
        self.assertEqual(tokens.HEIGHTS, (28, 32, 40))
        self.assertEqual(tokens.RADIUS, 4)
        self.assertEqual(tokens.FONT_SIZES, (12, 13, 18))

    def test_colors_match_theme(self):
        from document_search.ui import theme
        shared = ('background', 'card', 'border', 'text', 'muted', 'ready', 'warning', 'error', 'checking',
                  'selection', 'selection_text', 'selection_line', 'info', 'neutral')
        for dark in (False, True):
            widget = QWidget()
            widget.setPalette(tokens.qpalette(dark))
            legacy = theme.colors(widget)
            own = tokens.DARK if dark else tokens.LIGHT
            for role in shared:
                self.assertEqual(getattr(own, role).casefold(), legacy[role].casefold(), (dark, role))

    def test_theme_detection_and_override(self):
        root = QWidget()
        root.setPalette(tokens.qpalette(True))
        child = QWidget(root)
        self.assertTrue(tokens.is_dark(child))
        kit.set_theme(root, 'light')
        self.assertFalse(tokens.is_dark(child))

    def test_kit_has_no_text_glyphs(self):
        folder = Path(kit.__file__).parent
        for path in folder.glob('*.py'):
            self.assertIsNone(re.search('[●○◀▶▲▼]', path.read_text(encoding='utf-8')), path.name)

    def test_all_icons_render(self):
        for name in kit.icons.NAMES:
            image = kit.icons.pixmap(name, '#000000').toImage()
            self.assertFalse(image.isNull(), name)
            painted = any(image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))
            self.assertTrue(painted, name)
        with self.assertRaises(KeyError):
            kit.icons.pixmap('gibt-es-nicht', '#000000')


class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_button_heights_and_primary(self):
        primary, secondary = kit.Button('Speichern', primary=True), kit.Button('Abbrechen')
        for button in (primary, secondary):
            self.assertEqual(button.height(), tokens.HEIGHT_CONTROL)
            self.assertEqual(button.property('kit'), 'button')
        self.assertIn(tokens.LIGHT.accent, primary.styleSheet())
        self.assertNotIn(tokens.LIGHT.accent + ';', secondary.styleSheet().split(':hover')[0])

    def test_button_row_orders_and_limits_primary(self):
        primary = kit.Button('Übergeben', primary=True)
        row = kit.ButtonRow([primary, kit.Button('Zurück')])
        self.assertIs(row.buttons[0], primary)
        positions = [row.row.indexOf(button) for button in row.buttons]
        self.assertGreater(positions[0], positions[1])
        with self.assertRaises(ValueError):
            row.add(kit.Button('Noch einer', primary=True))

    def test_icon_button_requires_label(self):
        with self.assertRaises(ValueError):
            kit.IconButton('search', '')
        button = kit.IconButton('zoom-in', 'Vergrößern')
        self.assertEqual((button.width(), button.height()), (28, 28))
        self.assertEqual(button.accessibleName(), 'Vergrößern')
        self.assertFalse(button.icon().isNull())

    def test_segmented_group_behaves_like_combo(self):
        group = kit.SegmentedGroup([('Bild', 'image'), ('Text', 'text'), ('Beides', 'both')])
        seen = []
        group.currentIndexChanged.connect(seen.append)
        self.assertEqual(group.currentData(), 'image')
        group.buttons[2].click()
        self.assertEqual((group.currentIndex(), group.currentData(), seen), (2, 'both', [2]))
        self.assertEqual(group.findData('text'), 1)
        self.assertEqual(group.count(), 3)
        self.assertEqual([b.property('segment') for b in group.buttons], ['first', 'middle', 'last'])
        with self.assertRaises(ValueError):
            kit.SegmentedGroup(['allein'])

    def test_status_line(self):
        line = kit.StatusLine('ready', 'Angemeldet', 'als Beispiel')
        self.assertEqual(line.accessibleName(), 'Angemeldet, als Beispiel')
        self.assertTrue(line.word.font().bold())
        line.set_state('error', 'Fehlt')
        self.assertTrue(line.detail.isHidden())
        self.assertEqual(line.dot.state, 'error')
        with self.assertRaises(ValueError):
            kit.StatusDot('gruen')

    def test_chip_signals(self):
        chip = kit.Chip('Ergebnis: Kein Text')
        removed = []
        chip.removed.connect(lambda: removed.append(True))
        chip.remove_button.click()
        self.assertEqual(removed, [True])
        self.assertIsNone(kit.Chip('fest', removable=False).remove_button)
        self.assertEqual(chip.height(), tokens.HEIGHT_CHIP)

    def test_fields(self):
        self.assertEqual(kit.TextField('x').height(), 28)
        number = kit.NumberField(1, 600, 30)
        self.assertEqual((number.width(), number.height()), (tokens.NUMBER_FIELD, 28))
        choice = kit.Choice([('Automatisch', 'auto'), 'Tesseract'])
        self.assertEqual((choice.itemData(0), choice.itemData(1)), ('auto', 'Tesseract'))


class PathTests(unittest.TestCase):
    PATH = r'C:\Users\Beispiel\Downloads\Rechnungen und Belege\2019\Haushalt\Handwerker\Beispielrechnung-2019-03.pdf'

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_middle_elision_keeps_start_and_file(self):
        label = kit.PathLabel(self.PATH)
        metrics = label.fontMetrics()
        short = middle_path(self.PATH, metrics, metrics.horizontalAdvance(r'C:\Users\…\Handwerker\Beispielrechnung-2019-03.pdf') + 4)
        self.assertTrue(short.startswith(r'C:\Users'))
        self.assertTrue(short.endswith('Beispielrechnung-2019-03.pdf'))
        self.assertIn('…', short)

    def test_elided_label_keeps_full_path(self):
        label = kit.PathLabel(self.PATH)
        label.resize(160, 20)
        label.show()
        settle()
        self.assertIn('…', label.displayed_text())
        self.assertEqual(label.toolTip(), self.PATH)
        self.assertEqual(label.path(), self.PATH)
        label.copy_selection()
        self.assertEqual(QGuiApplication.clipboard().text(), self.PATH)

    def test_wrap_breaks_only_after_separators(self):
        label = kit.PathLabel(self.PATH, wrap=True)
        metrics = label.fontMetrics()
        lines = wrap_path(self.PATH, metrics, 180)
        self.assertGreater(len(lines), 1)
        self.assertEqual(''.join(lines), self.PATH)
        for line in lines[:-1]:
            self.assertIn(line[-1], '\\/_ -' if metrics.horizontalAdvance(line) > 0 else '')

    def test_wrap_keeps_words_and_copy_keeps_spaces(self):
        # Sichtung 0.39.6: lange Wörter wurden mitten im Wort geteilt.
        path = '/home/Drive/Bilder/Beispielartikel zur Gartenhausumbauplanung mit MusterPlan und langem Titel ändern _ beispielblog.pdf'
        label = kit.PathLabel(path, wrap=True)
        lines = wrap_path(path, label.fontMetrics(), 220)
        self.assertEqual(''.join(lines), path)
        words = {w.rstrip('-') for w in path.replace('/', ' ').replace('_', ' ').split()}
        for line in lines:
            for word in line.replace('/', ' ').replace('_', ' ').split():
                self.assertIn(word.rstrip('-'), words, lines)
        label.resize(220, 200); label.show(); settle()
        label.setSelection(0, len(label.displayed_text()))
        label.copy_selection()
        self.assertEqual(QGuiApplication.clipboard().text(), path)

    def test_form_label_aligns_with_first_line_of_wrapped_value(self):
        form = kit.Form(label_width=80)
        value = kit.PathLabel('/home/Drive/Beispielordner/Anleitungen/Archiv/Unterordner/Beispiel/Bilder/Datei mit langem Namen.pdf', wrap=True)
        row = form.add_row('NAS-Pfad', value)
        form.resize(300, 300); form.show(); settle()
        self.assertGreater(value.height(), 2 * value.fontMetrics().lineSpacing())
        label_text_top = row.label.geometry().top() + row.label.contentsMargins().top()
        value_text_top = value.geometry().top() + value.contentsMargins().top()
        self.assertLessEqual(abs(label_text_top - value_text_top), 1)

    def test_wrapped_label_gets_full_height(self):
        holder = QWidget()
        column = QVBoxLayout(holder)
        label = kit.PathLabel(self.PATH, wrap=True)
        label.setMaximumWidth(180)
        column.addWidget(label)
        holder.resize(600, 40)
        holder.show()
        settle()
        lines = len(wrap_path(self.PATH, label.fontMetrics(), label._available()))
        self.assertGreaterEqual(label.height(), lines * label.fontMetrics().lineSpacing())

    def test_example_box(self):
        box = kit.ExampleBox('Rechnung.pdf → Rechnung_OCR.pdf')
        self.assertEqual(box.height(), tokens.HEIGHT_ROW)
        self.assertEqual(box.text(), 'Rechnung.pdf → Rechnung_OCR.pdf')
        self.assertIn('Beispiel:', box.accessibleName())


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_collapsible_section_shows_summary_only_when_collapsed(self):
        section = kit.Section('Erweitert', collapsible=True, expanded=False, summary='CA-Datei, Timeout')
        section.add(QLabel('Inhalt'))
        section.show()
        settle()
        self.assertFalse(section.body.isVisible())
        self.assertTrue(section.summary_label.isVisible())
        states = []
        section.toggled.connect(states.append)
        section.toggle.click()
        settle()
        self.assertTrue(section.body.isVisible())
        self.assertFalse(section.summary_label.isVisible())
        self.assertEqual(states, [True])

    def test_plain_section_cannot_collapse(self):
        section = kit.Section('Verbindung')
        section.set_expanded(False)
        self.assertTrue(section.expanded)
        self.assertTrue(section.toggle.isHidden())

    def test_step_card(self):
        card = kit.StepCard(3, 'Ablage wählen', 'Wohin die PDFs gehen')
        footer = card.set_footer([kit.Button('Zurück'), kit.Button('Übergeben', primary=True)])
        self.assertEqual(card.badge.accessibleName(), 'Step 3')
        self.assertEqual(card.badge.width(), tokens.STEP_BADGE)
        self.assertIs(card.content.itemAt(0).widget(), card.subtitle)
        self.assertIs(card.content.itemAt(card.content.count() - 1).widget(), footer)

    def test_form_rows_share_label_column(self):
        form = kit.Form()
        first = form.add_row('Kurz', kit.TextField())
        second = form.add_row('Eine deutlich längere Bezeichnung', kit.TextField(), kit.Button('Prüfen'),
                              help_text='Hilfe')
        form.resize(700, 200)
        form.show()
        settle()
        self.assertEqual(first.label.x(), second.label.x())
        self.assertEqual(first.field.x(), second.field.x())
        self.assertGreaterEqual(first.field.x(), tokens.LABEL_COLUMN)
        self.assertIsNotNone(second.divider)
        second.set_visible(False)
        self.assertFalse(second.is_visible())
        self.assertTrue(second.help.isHidden())

    def test_pane_header_height(self):
        header = kit.PaneHeader('Treffer', detail='6 Dateien', actions=[kit.IconButton('list', 'Liste')])
        self.assertEqual(header.height(), tokens.HEIGHT_PANE_HEADER)

    def test_splitter_handle_and_bounds(self):
        splitter = kit.Splitter(Qt.Orientation.Horizontal)
        for _ in range(3):
            splitter.addWidget(QWidget())
        splitter.resize(600, 200)
        splitter.show()
        settle()
        self.assertEqual(splitter.handleWidth(), tokens.SPLITTER_HANDLE)
        self.assertIsInstance(splitter.handle(1), kit.SplitterHandle)
        bounded = splitter.bounded([5000, 0, 100])
        self.assertTrue(all(value >= kit.Splitter.MINIMUM for value in bounded))
        self.assertLessEqual(sum(bounded), 600 - 2 * tokens.SPLITTER_HANDLE + 2)

    def test_splitter_restores_saved_sizes(self):
        settings = memory_settings('splitter')
        settings.setValue('splitters/probe', [100, 300])
        splitter = kit.Splitter(key='probe', settings=settings)
        splitter.addWidget(QWidget())
        splitter.addWidget(QWidget())
        splitter.resize(406, 100)
        splitter.show()
        settle()
        self.assertEqual(splitter.sizes(), [100, 300])

    def test_splitter_applies_saved_sizes_once_final_size_is_known(self):
        # Sichtung 0.39.6: Trennfläche sprang erst nach dem Anklicken an ihren Platz.
        settings = memory_settings('splitter-late')
        settings.setValue('splitters/late', [300, 100])
        host = QWidget()
        column = QVBoxLayout(host)
        splitter = kit.Splitter(Qt.Orientation.Vertical, key='late', settings=settings)
        splitter.addWidget(QWidget())
        splitter.addWidget(QWidget())
        column.addWidget(splitter)
        host.resize(300, 60)
        host.show()
        settle()
        host.resize(300, 420)
        settle()
        top, bottom = splitter.sizes()
        self.assertAlmostEqual(top / (top + bottom), 0.75, delta=0.03)
        splitter.setSizes([200, 200])
        host.resize(300, 500)
        settle()
        self.assertNotAlmostEqual(splitter.sizes()[0] / sum(splitter.sizes()), 0.75, delta=0.03)

    def test_splitter_defaults_before_show_keep_fixed_pane(self):
        # Sichtung 0.39.6: Seitenleiste 240 px, Mehrplatz nur an den dehnbaren Bereich.
        host = QWidget()
        column = QVBoxLayout(host)
        splitter = kit.Splitter(Qt.Orientation.Horizontal, key='defaults', settings=memory_settings('splitter-defaults'))
        splitter.addWidget(QWidget())
        splitter.addWidget(QWidget())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([240, 400])
        column.addWidget(splitter)
        host.resize(300, 200)
        host.show()
        settle()
        host.resize(1200, 200)
        settle()
        self.assertEqual(splitter.sizes()[0], 240)
        host.resize(900, 200)
        settle()
        self.assertEqual(splitter.sizes()[0], 240)

    def test_fill_section_takes_available_height(self):
        host = QWidget()
        column = QVBoxLayout(host)
        section = kit.Section('Liste', fill=True)
        table = kit.Table(fill=0, settings=memory_settings('fillsection'))
        section.content.addWidget(table, 1)
        column.addWidget(section, 1)
        host.resize(600, 600); host.show(); settle()
        self.assertGreater(table.height(), 400)

    def test_splitter_respects_pane_maximum_with_saved_sizes(self):
        settings = memory_settings('splitter-max')
        settings.setValue('splitters/maxpane', [700, 500])
        host = QWidget()
        column = QVBoxLayout(host)
        splitter = kit.Splitter(Qt.Orientation.Horizontal, key='maxpane', settings=settings)
        side = QWidget(); side.setMaximumWidth(470)
        splitter.addWidget(side)
        splitter.addWidget(QWidget())
        splitter.setStretchFactor(1, 1)
        column.addWidget(splitter)
        host.resize(1220, 200); host.show(); settle()
        sizes = splitter.sizes()
        self.assertLessEqual(sizes[0], 470)
        self.assertGreaterEqual(sum(sizes) + splitter.handleWidth(), splitter.width() - 2)

    def test_splitter_saved_sizes_resize_only_stretching_pane(self):
        settings = memory_settings('splitter-stretch')
        settings.setValue('splitters/stretch', [260, 700])
        host = QWidget()
        column = QVBoxLayout(host)
        splitter = kit.Splitter(Qt.Orientation.Horizontal, key='stretch', settings=settings)
        splitter.addWidget(QWidget())
        splitter.addWidget(QWidget())
        splitter.setStretchFactor(1, 1)
        column.addWidget(splitter)
        host.resize(1400, 200)
        host.show()
        settle()
        self.assertEqual(splitter.sizes()[0], 260)

    def test_banner_and_empty_state(self):
        banner = kit.Banner('warning', 'Ghostscript fehlt', closable=True)
        banner.show()
        banner.close_button.click()
        self.assertTrue(banner.isHidden())
        with self.assertRaises(ValueError):
            kit.Banner('rot', 'x')
        empty = kit.EmptyState('Keine Treffer', 'Begriff ändern')
        self.assertFalse(empty.symbol.pixmap().isNull())

    def test_dark_mode_restyles(self):
        root = QWidget()
        button = kit.Button('Abbrechen', root)
        self.assertIn(tokens.LIGHT.card, button.styleSheet())
        kit.set_theme(root, 'dark')
        self.assertIn(tokens.DARK.card, button.styleSheet())


class TableTests(unittest.TestCase):
    ROWS = [('bericht.pdf', r'C:\Daten\Archiv', 'Durchsuchbar', '12'),
            ('notiz.pdf', r'C:\Daten', 'Kein Text', '1')]

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def table(self, rows=None, **options):
        options.setdefault('settings', memory_settings(self.id().rsplit('.', 1)[-1]))
        view = kit.Table(fill=options.pop('fill', 0), **options)
        view.setModel(model(rows or self.ROWS))
        view.resize(700, 300)
        view.show()
        settle()
        return view

    def widths(self, view):
        header = view.horizontalHeader()
        return [header.sectionSize(c) for c in range(header.count())]

    def test_fill_is_required(self):
        with self.assertRaises(TypeError):
            kit.Table()
        with self.assertRaises(TypeError):
            kit.Table(fill=None)
        with self.assertRaises(TypeError):
            kit.configure_table(QWidget(), fill=None)

    def test_preset(self):
        view = self.table(align={3: 'right'})
        self.assertFalse(view.showGrid())
        self.assertTrue(view.verticalHeader().isHidden())
        self.assertEqual(view.verticalHeader().defaultSectionSize(), tokens.HEIGHT_ROW)
        self.assertEqual(view.horizontalHeader().height(), tokens.HEIGHT_ROW)
        self.assertTrue(view.kit_alignment(3) & Qt.AlignmentFlag.AlignRight)
        self.assertTrue(view.kit_alignment(0) & Qt.AlignmentFlag.AlignLeft)
        self.assertEqual(view.property('fillColumn'), 0)
        with self.assertRaises(ValueError):
            kit.Table(fill=0, align={0: 'oben'})

    def test_fill_gets_rest_others_content_width(self):
        view = self.table()
        widths = self.widths(view)
        self.assertEqual(sum(widths), view.viewport().width())
        layout = view.column_layout()
        for column in (1, 2, 3):
            self.assertEqual(widths[column], layout.content_width(column))

    def test_content_width_is_capped(self):
        long = 'x' * 400
        view = self.table([(long, long, long, '1')])
        widths = self.widths(view)
        self.assertEqual(widths[1], tokens.COLUMN_CONTENT_MAX)
        self.assertEqual(widths[2], tokens.COLUMN_CONTENT_MAX)

    def test_dragging_changes_only_that_column(self):
        view = self.table()
        before = self.widths(view)
        view.horizontalHeader().resizeSection(2, before[2] + 300)
        settle()
        after = self.widths(view)
        self.assertEqual(after[:2], before[:2])
        self.assertEqual(after[3], before[3])
        self.assertEqual(after[2], before[2] + 300)
        self.assertGreater(sum(after), view.viewport().width())
        self.assertGreater(view.horizontalScrollBar().maximum(), 0)

    def test_resizing_table_changes_only_fill(self):
        view = self.table()
        before = self.widths(view)
        view.resize(900, 300)
        settle()
        after = self.widths(view)
        self.assertEqual(after[1:], before[1:])
        self.assertEqual(after[0], before[0] + 200)

    def test_double_click_fits_content_without_cap(self):
        long = 'y' * 300
        view = self.table([('a', long, 'b', '1')])
        layout = view.column_layout()
        layout.fit_to_content(1)
        self.assertEqual(self.widths(view)[1], layout.content_width(1, limit=False))
        self.assertGreater(self.widths(view)[1], tokens.COLUMN_CONTENT_MAX)

    def test_reset_and_persistence(self):
        settings = memory_settings('persist')
        view = self.table(key='probe', settings=settings)
        start = self.widths(view)
        view.column_layout()._dragging = True  # Ziehen mit der Maus nachstellen
        view.horizontalHeader().resizeSection(1, start[1] + 50)
        view.column_layout()._dragging = False
        self.assertEqual(settings.value('tables/probe')[1], str(start[1] + 50) if isinstance(settings.value('tables/probe')[1], str) else start[1] + 50)
        again = self.table(key='probe', settings=settings)
        self.assertEqual(self.widths(again)[1], start[1] + 50)
        again.column_layout().reset()
        settle()
        self.assertEqual(self.widths(again)[1], start[1])
        self.assertIsNone(settings.value('tables/probe'))

    def test_group_rows_span(self):
        data = model(self.ROWS)
        group = QStandardItem('Archiv')
        group.setData(True, kit.GROUP_ROLE)
        data.insertRow(0, [group, QStandardItem(), QStandardItem(), QStandardItem()])
        view = kit.Table(fill=0, settings=memory_settings('group'))
        view.setModel(data)
        self.assertEqual(view.columnSpan(0, 0), 4)
        self.assertEqual(view.columnSpan(1, 0), 1)
        widget = kit.TableWidget(2, 3, fill=1, settings=memory_settings('group-widget'))
        widget.set_group_row(0, 'Zusatzprogramme')
        self.assertEqual(widget.columnSpan(0, 0), 3)
        # Auftrag 44 B: gedämpfter Zusatz hinter dem Titel, eigene Rolle, ganzer Text im Tooltip.
        item = widget.set_group_row(1, 'Bedeutung', '3 · Bedeutung 1')
        self.assertEqual((item.text(), item.data(kit.GROUP_DETAIL_ROLE)), ('Bedeutung', '3 · Bedeutung 1'))
        self.assertEqual(item.toolTip(), 'Bedeutung   3 · Bedeutung 1')
        self.assertIsNone(widget.item(0, 0).data(kit.GROUP_DETAIL_ROLE))
        widget.resize(400, 120)
        image = widget.grab().toImage()
        self.assertFalse(image.isNull())

    def test_state_cells_measure_dot(self):
        data = model(self.ROWS)
        data.item(0, 2).setData('ready', kit.STATE_ROLE)
        view = kit.Table(fill=0, settings=memory_settings('state'))
        view.setModel(data)
        delegate = view.itemDelegate()
        with_dot = delegate.content_width(data.index(0, 2))
        data.item(0, 2).setData(None, kit.STATE_ROLE)
        self.assertEqual(with_dot - delegate.content_width(data.index(0, 2)), tokens.DOT_SIZE + tokens.SPACE_S)

    def test_state_word_uses_state_colour_selected_and_without_foreground(self):
        # Sichtung 0.39.6: „Bereit“ erschien je nach Zeile grün oder dunkel.
        from collections import Counter
        view = self.table()
        data = view.model()
        for row in range(2):
            data.item(row, 2).setText('Bereit')
            data.item(row, 2).setData('ready', kit.STATE_ROLE)
        view.selectRow(1)
        settle()
        image = view.viewport().grab().toImage()
        expected = tokens.palette(view).color('ready')

        def text_colours(row):
            rect = view.visualRect(data.index(row, 2))
            counts = Counter()
            for x in range(rect.left() + tokens.DOT_SIZE + 12, rect.right()):
                for y in range(rect.top() + 2, rect.bottom() - 2):
                    colour = image.pixelColor(x, y)
                    if colour.lightness() < 160:
                        counts[(colour.red(), colour.green(), colour.blue())] += 1
            return counts

        for row in range(2):
            dominant = text_colours(row).most_common(1)[0][0]
            from PySide6.QtGui import QColor
            # Kantenglättung hellt die Schrift je nach Schriftbild auf; der Farbton bleibt.
            self.assertLess(abs(QColor(*dominant).hslHue() - expected.hslHue()), 20, (row, dominant))

    def test_legacy_theme_does_not_override_column_rule(self):
        from document_search.ui import theme
        window = QWidget()
        column = QVBoxLayout(window)
        view = kit.Table(fill=0, settings=memory_settings('legacy'))
        view.setModel(model(self.ROWS))
        column.addWidget(view)
        window.resize(700, 300)
        window.show()
        settle()
        theme.apply_theme(window)
        settle()
        self.assertFalse(hasattr(view, '_column_layout'))
        self.assertIs(type(view.itemDelegate()), kit.table.KitDelegate)
        before = self.widths(view)
        view.horizontalHeader().resizeSection(2, before[2] + 120)
        settle()
        after = self.widths(view)
        self.assertEqual((after[0], after[1], after[3]), (before[0], before[1], before[3]))
        self.assertEqual(view.verticalHeader().defaultSectionSize(), tokens.HEIGHT_ROW)

    def test_legacy_theme_keeps_kit_spacing(self):
        from document_search.ui import theme
        window = QWidget()
        column = QVBoxLayout(window)
        group = kit.SegmentedGroup(['Bild', 'Text'])
        form = kit.Form()
        form.add_row('Adresse', kit.TextField())
        row = kit.ButtonRow([kit.Button('Zurück'), kit.Button('Weiter', primary=True)])
        for widget in (group, form, row):
            column.addWidget(widget)
        window.show()
        settle()
        theme.apply_theme(window)
        settle()
        self.assertEqual(group.layout().spacing(), 0)
        self.assertEqual(group.layout().count(), 2)
        self.assertEqual(form.grid.verticalSpacing(), 0)
        self.assertEqual(row.row.spacing(), tokens.SPACE_M)

    def test_renders(self):
        view = self.table()
        view.selectRow(0)
        self.assertFalse(view.grab().isNull())


class AdditionTests(unittest.TestCase):
    """Ergänzungen 06.11.2026 aus den Rückmeldungen zu 21c/21d."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_new_roles_in_both_palettes(self):
        for role in ('danger', 'pdf_canvas', 'find_match', 'find_active', 'find_selection',
                     'file_line', 'file_paper', 'pdf_line', 'label_fallback'):
            for palette in (tokens.LIGHT, tokens.DARK):
                self.assertTrue(palette.color(role).isValid(), role)
        self.assertLess(tokens.LIGHT.color('find_match').alpha(), 255)

    def test_new_icons(self):
        for name in ('hand', 'text-cursor', 'undo', 'redo', 'calendar', 'delete', 'page-single',
                     'page-continuous', 'page-double', 'page-cover', 'actual-size'):
            self.assertFalse(kit.icons.pixmap(name, '#000000').isNull(), name)

    def test_danger_button(self):
        button = kit.Button('Entfernen', danger=True)
        self.assertIn(tokens.LIGHT.danger, button.styleSheet())
        with self.assertRaises(ValueError):
            kit.Button('Löschen', primary=True, danger=True)

    def test_segmented_icons_and_text_change(self):
        group = kit.SegmentedGroup((('', 'hand'), ('', 'text')),
                                   icons={'hand': ('hand', 'Handwerkzeug'), 'text': ('text-cursor', 'Textauswahl')})
        self.assertEqual(group.buttons[0].width(), tokens.HEIGHT_CONTROL)
        self.assertEqual(group.buttons[1].accessibleName(), 'Textauswahl')
        self.assertFalse(group.buttons[0].icon().isNull())
        group.setCurrentIndex(1)
        self.assertEqual(group.currentData(), 'text')
        words = kit.SegmentedGroup(('Bild', 'Text'))
        words.show(); settle()
        before = words.buttons[0].sizeHint().width()
        words.setItemText(0, 'Bild und Text')
        self.assertGreater(words.buttons[0].sizeHint().width(), before)
        self.assertEqual(words.findData('Bild'), 0)

    def test_tool_group_joins_parts(self):
        field = kit.NumberField(1, 99, 1)
        group = kit.ToolGroup([kit.IconButton('chevron-left', 'Vorherige Seite'), field, 'von 2',
                               kit.IconButton('chevron-right', 'Nächste Seite')])
        group.show(); settle()
        self.assertEqual(group.height(), tokens.HEIGHT_CONTROL)
        self.assertTrue(field.property('kitGrouped'))
        self.assertIn('border:0', field.styleSheet())
        dividers = [w for w in group.findChildren(QWidget) if w.property('toolDivider')]
        self.assertEqual(len(dividers), 2)  # kein Strich vor der Beschriftung
        for part in group.items:
            # Inhalt bleibt innerhalb des 1-px-Rahmens oben und unten.
            self.assertGreaterEqual(part.geometry().top(), 1)
            self.assertLessEqual(part.geometry().bottom(), group.height() - 2)

    def test_grouped_checkable_icon_button_switches_icon(self):
        button = kit.IconButton('hand', 'Hand', checkable=True)
        group = kit.ToolGroup([button])
        before = button.icon().pixmap(16, 16).toImage()
        button.setChecked(True)
        self.assertNotEqual(before, button.icon().pixmap(16, 16).toImage())
        group.deleteLater()

    def test_decimal_and_date_fields(self):
        number = kit.DecimalField(decimals=6)
        number.setValue(1.5)
        self.assertNotIn('000', number.text())
        self.assertEqual(number.height(), tokens.HEIGHT_CONTROL)
        date = kit.DateField()
        stamp = kit.DateTimeField()
        self.assertTrue(date.calendarPopup())
        self.assertEqual(stamp.displayFormat(), 'dd.MM.yyyy HH:mm:ss')
        for widget in (date, stamp):
            widget.show(); settle()
            self.assertFalse(widget.grab().isNull())

    def test_number_fields_show_their_value(self):
        # Regression: Stylesheet nach fester Größe ließ die Eingabezeile 1 px breit.
        holder = QWidget()
        row = QVBoxLayout(holder)
        fields = [kit.NumberField(1, 600, 30, suffix=' s'), kit.DecimalField(width=120), kit.DateField(),
                  kit.DateTimeField()]
        grouped = kit.NumberField(5, 1600, 53, suffix=' %')
        grouped.setFixedWidth(56)
        for field in fields:
            row.addWidget(field)
        row.addWidget(kit.ToolGroup([kit.IconButton('minus', 'Verkleinern'), grouped]))
        holder.show(); settle()
        for field in [*fields, grouped]:
            self.assertGreater(field.lineEdit().width(), field.width() // 2, type(field).__name__)
        kit.set_theme(holder, 'dark'); settle()
        self.assertGreater(grouped.lineEdit().width(), grouped.width() // 2)
        holder.deleteLater()

    def test_link(self):
        link = kit.Link('Programme und Updates')
        hits = []
        link.clicked.connect(lambda: hits.append(1))
        link.linkActivated.emit('#')
        from PySide6.QtTest import QTest
        link.show(); settle()
        QTest.keyClick(link, Qt.Key.Key_Space)
        self.assertEqual(hits, [1, 1])
        self.assertIn(tokens.LIGHT.accent_line, link.text())

    def test_disabled_primary_is_not_bold(self):
        button = kit.Button('Speichern', primary=True)
        sheet = button.styleSheet()
        self.assertIn('font-weight:normal', sheet.split(':disabled')[1])

    def test_swatch_uses_fallback(self):
        swatch = kit.Swatch('kein-wert')
        self.assertEqual(swatch.color().name(), tokens.LIGHT.label_fallback)
        swatch.set_color('#ff0000')
        self.assertEqual(swatch.color().name(), '#ff0000')

    def test_removed_form_divider_is_hidden_immediately(self):
        # Sichtung 0.39.6: verschobene Zeilen ließen in exec()-Dialogen kurze
        # graue Striche stehen, weil deleteLater dort erst nach dem Schließen greift.
        source, target = kit.Form(), kit.Form()
        source.add_row('A', kit.TextField())
        moved = source.add_row('B', kit.TextField())
        source.show()
        settle()
        divider = moved.divider
        self.assertTrue(divider.isVisible())
        source.move_row(moved, target)
        self.assertTrue(divider.isHidden())

    def test_form_insert_take_move(self):
        first, second = kit.Form(), kit.Form()
        a = first.add_row('A', kit.TextField())
        c = first.add_row('C', kit.TextField(), help_text='Hilfe')
        b = first.insert_row(1, 'B', kit.TextField())
        self.assertEqual([r.label.text() for r in first.rows], ['A', 'B', 'C'])
        self.assertIsNone(first.rows[0].divider)
        self.assertIsNotNone(first.rows[1].divider)
        self.assertIs(first.row_of(c.field), c)
        c.set_visible(False)
        moved = first.move_row(c, second)
        self.assertEqual(first.row_count(), 2)
        self.assertEqual(second.rows[0].label.text(), 'C')
        self.assertIs(moved.help, c.help)
        self.assertFalse(moved.is_visible())
        self.assertIs(moved.field.parent(), second)
        first.take_row(0)
        self.assertIsNone(first.rows[0].divider)

    def test_column_caps_and_fixed_widths(self):
        rows = [('a' * 80, 'b' * 80, 'x')]
        view = kit.Table(fill=0, caps={1: 90}, widths={2: 110}, settings=memory_settings('caps'))
        view.setModel(model(rows, ('Name', 'Ort', 'Aktion')))
        view.resize(600, 200); view.show(); settle()
        header = view.horizontalHeader()
        self.assertEqual(header.sectionSize(1), 90)
        self.assertEqual(header.sectionSize(2), 110)

    def test_fill_minimum_scrolls_instead_of_shrinking_others(self):
        # Sichtung 0.39.7: keine Spalte gibt Platz ab, auch gekappte nicht.
        rows = [('Datei.pdf', 'c' * 60, 'd' * 60, 'e' * 60)]
        view = kit.Table(fill=0, fill_min=220, settings=memory_settings('fillmin'))
        view.setModel(model(rows, ('Name', 'Ort', 'Quelle', 'Pfad')))
        view.resize(700, 200); view.show(); settle()
        header = view.horizontalHeader()
        layout = view.column_layout()
        self.assertGreaterEqual(header.sectionSize(0), 220)
        for column in (1, 2, 3):
            self.assertEqual(header.sectionSize(column), layout.content_width(column))
        self.assertGreater(view.horizontalScrollBar().maximum(), 0)

    def test_fill_minimum_never_shrinks_uncapped_columns(self):
        rows = [('Datei.pdf', '1,2 MB', 'c' * 60)]
        view = kit.Table(fill=0, fill_min=260, caps={2: 200}, settings=memory_settings('fillcaps'))
        view.setModel(model(rows, ('Name', 'Größe', 'Speicherort')))
        view.resize(520, 200); view.show(); settle()
        header = view.horizontalHeader()
        layout = view.column_layout()
        self.assertGreaterEqual(header.sectionSize(1), layout.content_width(1))

    def test_fill_column_keeps_user_width_and_scrolls_when_narrower(self):
        rows = [('Datei.pdf', 'Ort', 'PDF')]
        view = kit.Table(fill=0, fill_min=120, settings=memory_settings('fillbase'))
        view.setModel(model(rows, ('Name', 'Ort', 'Typ')))
        view.resize(900, 200); view.show(); settle()
        header = view.horizontalHeader()
        view.column_layout()._dragging = True  # wie Ziehen mit der Maus
        header.resizeSection(0, 420); settle()
        view.column_layout()._dragging = False
        view.resize(500, 200); settle()
        self.assertEqual(header.sectionSize(0), 420)
        self.assertTrue(view.horizontalScrollBar().maximum() > 0)
        view.resize(1200, 200); settle()
        self.assertGreater(header.sectionSize(0), 420)
        view.resize(500, 200); settle()
        self.assertEqual(header.sectionSize(0), 420)
        view.column_layout().reset(); settle()
        self.assertLessEqual(sum(header.sectionSize(c) for c in range(3)), view.viewport().width() + 1)

    def test_file_icons_cover_kinds_and_extensions(self):
        from document_search.ui.kit import file_icons
        for extension, kind in (('JPG', 'image'), ('.heic', 'image'), ('pdf', 'pdf'), ('docx', 'word'),
                                ('xlsx', 'sheet'), ('pptx', 'slides'), ('mp4', 'video'), ('mp3', 'audio'),
                                ('zip', 'archive'), ('py', 'code'), ('html', 'web'), ('eml', 'mail'),
                                ('epub', 'book'), ('exe', 'program'), ('xyz', 'file'), ('', 'file')):
            self.assertEqual(file_icons.file_kind(extension), kind, extension)
        self.assertEqual(file_icons.file_kind('pdf', is_dir=True), 'folder')
        for kind in file_icons.KINDS:
            self.assertIn(kind, file_icons.HUES)
            for dark in (False, True):
                image = file_icons.file_pixmap(kind, size=20, dark=dark).toImage()
                self.assertGreater(sum(image.pixelColor(x, y).alpha() > 0 for x in range(0, 40, 2) for y in range(0, 40, 2)), 40, kind)

    def test_scroll_pane_and_flat_section_are_white(self):
        # Sichtung 0.39.6: Seitenleiste grau statt weiß, Gruppen als Kasten im Kasten.
        body = QWidget()
        column = QVBoxLayout(body)
        group = kit.Section('Dateitypen', flat=True)
        group.add(QLabel('PDF'))
        column.addWidget(group)
        pane = kit.ScrollPane(body)
        pane.resize(240, 200); pane.show(); settle()
        image = pane.viewport().grab().toImage()
        card = tokens.palette(pane).color('card')
        corner = image.pixelColor(image.width() - 4, image.height() - 4)
        self.assertEqual((corner.red(), corner.green(), corner.blue()), (card.red(), card.green(), card.blue()))
        self.assertIn('border-top:1px solid', group.kit_style(tokens.palette(group)))
        self.assertNotIn('border-radius:4px', group.kit_style(tokens.palette(group)).replace(str(tokens.RADIUS) + 'px', ''))

    def test_group_spans_are_added_incrementally(self):
        from PySide6.QtGui import QStandardItemModel, QStandardItem
        view = kit.Table(fill=0, settings=memory_settings('spans'))
        data = QStandardItemModel(0, 3)
        view.setModel(data)
        calls = []
        original = view.update_group_spans
        view.update_group_spans = lambda *a: (calls.append(a), original(*a))
        for block in range(3):
            head = QStandardItem(f'Gruppe {block}'); head.setData(True, table_module.GROUP_ROLE)
            data.appendRow([head, QStandardItem(''), QStandardItem('')])
            for i in range(3):
                data.appendRow([QStandardItem(f'Zeile {i}'), QStandardItem('a'), QStandardItem('b')])
        self.assertEqual([view.columnSpan(r, 0) for r in (0, 4, 8)], [3, 3, 3])
        self.assertEqual(view.columnSpan(1, 0), 1)
        data.removeRow(0)
        self.assertEqual(view.columnSpan(3, 0), 3)

    def test_fill_column_keeps_content_width_without_user_width(self):
        # Sichtung 0.39.7: Vorschau breiter ziehen machte „Dateiname“ schmaler.
        rows = [('Ein recht langer Dateiname für die Ergebnisliste.pdf', 'PDF', '01.01.2024')]
        view = kit.Table(fill=0, fill_min=120, settings=memory_settings('fillcontent'))
        view.setModel(model(rows, ('Dateiname', 'Typ', 'Geändert')))
        view.resize(1000, 200); view.show(); settle()
        layout = view.column_layout()
        wanted = min(layout.content_width(0, limit=False), table_module.FILL_BASE_MAX)
        view.resize(380, 200); settle()
        self.assertGreaterEqual(view.horizontalHeader().sectionSize(0), wanted)
        self.assertGreater(view.horizontalScrollBar().maximum(), 0)

    def test_disabled_checked_icon_button_does_not_look_on(self):
        button = kit.IconButton('page-cover', 'Titelseite einzeln', checkable=True)
        button.setProperty('kitGrouped', True)
        button.setChecked(True)
        button.setEnabled(False)
        style = button.kit_style(tokens.palette(button))
        self.assertIn('checked:disabled', style)
        self.assertNotIn('background:' + tokens.palette(button).accent + ';}QToolButton:checked:disabled{background:' + tokens.palette(button).accent, style)

    def test_icon_button_takes_no_focus_from_mouse(self):
        button = kit.IconButton('page-continuous', 'Fortlaufend', checkable=True)
        self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.TabFocus)
        button.setProperty('kitGrouped', True)
        self.assertNotIn('focus{background', button.kit_style(tokens.palette(button)).replace(':', ''))

    def test_action_delegate(self):
        view = kit.Table(fill=0, settings=memory_settings('action'))
        view.setModel(model([('a', ''), ('b', '')], ('Name', 'Aktion')))
        delegate = kit.ActionDelegate(view, 'Entfernen', danger=True)
        view.setItemDelegateForColumn(1, delegate)
        hits = []
        delegate.triggered.connect(lambda index: hits.append(index.row()))
        view.resize(400, 200); view.show(); settle()
        rect = view.visualRect(view.model().index(1, 1))
        from PySide6.QtTest import QTest
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        view.setCurrentIndex(view.model().index(0, 1))
        QTest.keyClick(view, Qt.Key.Key_Space)
        self.assertEqual(hits, [1, 0])
        self.assertGreaterEqual(delegate.content_width(view.model().index(0, 1)),
                                view.fontMetrics().horizontalAdvance('Entfernen'))

    def test_chip_delegate_paints_without_widgets(self):
        view = kit.Table(fill=0, settings=memory_settings('chips'))
        rows = model([('schreibtisch', '4 ×'), ('urlaub', '2 ×')], ('Suche', 'Verwendet'))
        rows.item(0, 0).setData(('Ähnliche Begriffe',), kit.CHIPS_ROLE)
        rows.item(1, 0).setData(('Speicherort: photo', 'Treffertyp: Dateien'), kit.CHIPS_ROLE)
        rows.item(1, 0).setData('Gespeichert', kit.TITLE_ROLE)
        view.setModel(rows)
        delegate = kit.ChipDelegate(view)
        view.setItemDelegateForColumn(0, delegate)
        view.resize(500, 200); view.show(); settle()
        self.assertEqual(view.findChildren(kit.Chip), [])
        self.assertGreater(delegate.content_width(rows.index(1, 0)),
                           delegate.content_width(rows.index(0, 0)))
        self.assertEqual(delegate.sizeHint(None, rows.index(1, 0)).height(), kit.ChipDelegate.TWO_LINES)
        self.assertFalse(view.grab().isNull())

    def test_radio_delegate_keeps_one_choice(self):
        view = kit.Table(fill=0, settings=memory_settings('radio'))
        rows = model([('SDS-Test', ''), ('Universal_Search', '')], ('Aufgabe', 'Standard'))
        rows.item(1, 1).setCheckState(Qt.CheckState.Checked)
        view.setModel(rows)
        delegate = kit.RadioDelegate(view)
        view.setItemDelegateForColumn(1, delegate)
        chosen = []
        delegate.chosen.connect(lambda index: chosen.append(index.row()))
        view.resize(400, 200); view.show(); settle()
        from PySide6.QtTest import QTest
        rect = view.visualRect(rows.index(0, 1))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        self.assertEqual(rows.item(0, 1).checkState(), Qt.CheckState.Checked)
        self.assertEqual(rows.item(1, 1).checkState(), Qt.CheckState.Unchecked)
        view.setCurrentIndex(rows.index(1, 1))
        QTest.keyClick(view, Qt.Key.Key_Space)
        self.assertEqual(chosen, [0, 1])
        self.assertEqual(rows.item(1, 1).checkState(), Qt.CheckState.Checked)

    def test_compact_segments_fit_bold_text(self):
        wide = kit.SegmentedGroup(('Bild', 'Text', 'Beides'))
        compact = kit.SegmentedGroup(('Bild', 'Text', 'Beides'), compact=True)
        for group in (wide, compact):
            group.setCurrentIndex(2)
            group.show(); settle()
        self.assertLess(compact.sizeHint().width(), wide.sizeHint().width())
        from PySide6.QtGui import QFont, QFontMetrics
        bold = QFont(compact.font()); bold.setPixelSize(tokens.FONT_BODY); bold.setWeight(QFont.Weight.DemiBold)
        needed = QFontMetrics(bold).horizontalAdvance('Beides') + 2 * tokens.SPACE_M
        self.assertGreaterEqual(compact.buttons[2].width(), needed)

    def test_form_label_stays_on_field_row_with_help(self):
        form = kit.Form()
        row = form.add_row('Voreinstellung', kit.Choice(['Markierte Seiten ergänzen']),
                           help_text='Nur markierte Bildseiten ohne verwertbaren Text erkennen. ' * 3)
        form.resize(700, 200); form.show(); settle()
        self.assertLessEqual(abs(row.label.geometry().center().y() - row.field.geometry().center().y()), 2)
        self.assertGreater(row.help.geometry().top(), row.field.geometry().bottom())
        self.assertLessEqual(row.label.geometry().bottom(), row.help.geometry().top())

    def test_section_summary_wraps_under_title(self):
        section = kit.Section('Weitere Trefferfilter', collapsible=True, expanded=False,
                              summary='Größe ab 100 KB · Endung pdf · Name ohne entwurf', summary_wrap=True)
        section.setFixedWidth(200); section.show(); settle()
        self.assertTrue(section.summary_label.wordWrap())
        self.assertGreater(section.summary_label.geometry().top(), section.title_label.geometry().top())
        self.assertLessEqual(section.summary_label.geometry().right(), section.width())

    def test_status_button(self):
        button = kit.StatusButton('ready', 'Verbunden')
        button.show(); settle()
        self.assertEqual(button.height(), tokens.HEIGHT_CONTROL)
        self.assertGreater(button.width(), button.fontMetrics().horizontalAdvance('Verbunden') + tokens.ICON_SIZE)
        button.set_status('warning', 'Wird geprüft')
        self.assertEqual(button.accessibleName(), 'Wird geprüft')
        with self.assertRaises(ValueError):
            button.set_status('gibt-es-nicht')
        self.assertFalse(button.grab().isNull())

    def test_action_delegate_kinds_per_cell(self):
        view = kit.Table(fill=0, settings=memory_settings('kinds'))
        view.setModel(model([('a', ''), ('b', ''), ('c', '')], ('Modell', 'Aktion')))
        kinds = {0: ('Installieren', 'action'), 1: ('Entfernen', 'danger'), 2: ('Extern verwaltet', 'plain')}
        delegate = kit.ActionDelegate(view, lambda index: kinds[index.row()])
        view.setItemDelegateForColumn(1, delegate)
        hits = []
        delegate.triggered.connect(lambda index: hits.append(index.row()))
        view.resize(400, 200); view.show(); settle()
        from PySide6.QtTest import QTest
        for row in range(3):
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualRect(view.model().index(row, 1)).center())
        self.assertEqual(hits, [0, 1])
        with self.assertRaises(ValueError):
            kit.ActionDelegate(view, lambda index: ('x', 'unbekannt')).cell(view.model().index(0, 1))

    def test_tree(self):
        from PySide6.QtWidgets import QTreeWidgetItem
        tree = kit.TreeWidget()
        tree.setHeaderLabels(['Ordner'])
        root = QTreeWidgetItem(['home'])
        root.addChild(QTreeWidgetItem(['Dokumente']))
        tree.addTopLevelItem(root)
        tree.resize(300, 200); tree.show(); settle()
        self.assertGreaterEqual(tree.visualItemRect(root).height(), tokens.HEIGHT_ROW - 2)
        self.assertTrue(tree.property('kitTable'))
        self.assertFalse(tree.grab().isNull())


class Sichtung0398Tests(unittest.TestCase):
    """Befunde der Windows-Sichtung 0.39.8 (09.11.2026)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_saved_wide_fill_column_does_not_force_scrollbar(self):
        # „Weitere gespeicherte Anmeldungen“: einmal im breiten Fenster
        # gespeicherte Füllspalte erzwang dauerhaft eine lange Bildlaufleiste.
        settings = memory_settings('wide-fill')
        settings.setValue('tables/wide', [1500, 60, 80, 120])
        view = kit.Table(fill=0, key='wide', settings=settings)
        view.setModel(model([('https://nas.example:5001', 'example', 'Passwort', '08.11.2026')],
                            ('Adresse', 'Konto', 'Art', 'gespeichert am')))
        view.resize(900, 200); view.show(); settle()
        header = view.horizontalHeader()
        self.assertLessEqual(header.sectionSize(0), view.viewport().width())
        self.assertEqual(view.horizontalScrollBar().maximum(), 0)

    def test_fill_column_resized_by_program_is_no_user_width(self):
        settings = memory_settings('fill-program')
        view = kit.Table(fill=0, key='prog', settings=settings)
        view.setModel(model([('a', 'b')], ('Name', 'Ort')))
        view.resize(2000, 200); view.show(); settle()
        view.horizontalHeader().resizeSection(0, 1800); settle()
        view.resize(600, 200); settle()
        self.assertIsNone(view.column_layout().fill_base)
        self.assertIsNone(settings.value('tables/prog'))
        self.assertEqual(view.horizontalScrollBar().maximum(), 0)

    def test_resizing_does_not_measure_fill_content_again(self):
        # Trennleiste der Vorschau ruckelte: jede Größenänderung maß bis zu
        # 200 Zeilen der Füllspalte über den Delegate.
        rows = [(f'Datei {i}.pdf', 'PDF') for i in range(300)]
        view = kit.Table(fill=0, settings=memory_settings('measure'))
        data = model(rows, ('Dateiname', 'Typ'))
        view.setModel(data)
        view.resize(800, 300); view.show(); settle()
        layout = view.column_layout()
        calls = []
        original = layout.content_width
        layout.content_width = lambda column, **kw: (calls.append(column), original(column, **kw))[1]
        for width in range(800, 500, -20):
            view.resize(width, 300); settle()
        self.assertNotIn(0, calls)
        data.appendRow([QStandardItem('Ein deutlich längerer Dateiname für die Messung.pdf'), QStandardItem('PDF')])
        view.resize(460, 300); settle()
        self.assertIn(0, calls)

    def test_header_draws_separators_between_columns(self):
        view = kit.Table(fill=0, settings=memory_settings('separator'))
        view.setModel(model([('a', 'b', 'c')], ('Eins', 'Zwei', 'Drei')))
        view.resize(600, 120); view.show(); settle()
        header = view.horizontalHeader()
        image = header.grab().toImage()
        border = QColor(tokens.palette(header).border)
        middle = header.height() // 2
        def has_line(x):
            return any(abs(image.pixelColor(xx * image.devicePixelRatio(), middle * image.devicePixelRatio()).red() - border.red()) < 6
                       and abs(image.pixelColor(xx * image.devicePixelRatio(), middle * image.devicePixelRatio()).blue() - border.blue()) < 6
                       for xx in (x - 1, x, x + 1))
        first_edge = header.sectionViewportPosition(1) - 1
        self.assertTrue(has_line(first_edge))
        last_edge = header.sectionViewportPosition(2) + header.sectionSize(2) - 1
        self.assertFalse(has_line(min(last_edge, header.width() - 2)))

    def test_layout_settings_default_can_be_set_by_app(self):
        # Breiten ohne eigenes settings= lagen in der Registrierung und kamen nach
        # einer Neuinstallation zurück; die App gibt jetzt ihre layout.ini vor.
        from document_search.ui.kit import style
        store = memory_settings('app-layout')
        kit.set_layout_settings(store)
        try:
            view = kit.Table(fill=0, key='app-default')
            view.setModel(model([('a', 'b')], ('Name', 'Ort')))
            view.resize(500, 120); view.show(); settle()
            view.column_layout().save()
            self.assertIsNotNone(store.value('tables/app-default'))
            splitter = kit.Splitter(key='app-default')
            self.assertIs(splitter._settings(), store)
        finally:
            kit.set_layout_settings(None)
        self.assertIsNot(style.layout_settings(), store)

    def test_size_field_round_trip_is_lossless_until_edited(self):
        # Meldung Codex 0.39.9: alte KiB-Werte (z. B. 1023 KiB) gingen beim
        # Wiederherstellen über die Anzeige mit zwei Nachkommastellen verloren.
        field = kit.SizeField()
        seen = []
        field.changed.connect(lambda: seen.append(field.bytes()))
        for value in (1023 * 1024, 1, 123_456_789, 999_999_999_999):
            field.set_bytes(value)
            self.assertEqual(field.bytes(), value)
        self.assertEqual(seen, [])
        field.set_bytes(1023 * 1024)
        field.amount.setValue(2)
        self.assertEqual(field.bytes(), 2 * field.unit.currentData())
        self.assertEqual(len(seen), 1)

    def test_reparenting_does_not_restyle_without_theme_change(self):
        # Sichtung 0.39.9: Einstellungen öffneten langsam, weil jedes Umhängen
        # beim Aufbau Stylesheets und Symbole neu berechnete.
        from document_search.ui.kit import style
        button = kit.Button('Speichern', icon='delete')
        calls = []
        original = button.kit_refresh
        button.kit_refresh = lambda: (calls.append(1), original())
        hosts = [QWidget() for _ in range(3)]
        for host in hosts:
            button.setParent(host)
        self.assertEqual(calls, [])
        dark_host = QWidget()
        kit.set_theme(dark_host, 'dark')
        button.setParent(dark_host)
        self.assertEqual(len(calls), 1)
        self.assertIn(tokens.DARK.text, button.styleSheet())
        style.refresh(button)                     # ausdrücklicher Aufruf wirkt immer
        self.assertEqual(len(calls), 2)

    def test_drag_frame_inactive_is_invisible_and_active_adds_grip(self):
        content = kit.Button('Inhalt')
        frame = kit.DragFrame(content)
        frame.show(); settle()
        plain = frame.sizeHint()
        self.assertEqual(plain, content.sizeHint())
        self.assertFalse(content.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        frame.set_active(True); settle()
        hint = frame.sizeHint()
        self.assertEqual(hint.width(), plain.width() + kit.DragFrame.GRIP + kit.DragFrame.PAD)
        self.assertEqual(hint.height(), plain.height() + 2 * kit.DragFrame.PAD)
        self.assertTrue(content.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertEqual(frame.cursor().shape(), Qt.CursorShape.OpenHandCursor)
        frame.set_lifted(True)
        self.assertIsNotNone(frame.graphicsEffect())
        self.assertFalse(frame.grab().isNull())
        frame.set_active(False)
        self.assertIsNone(frame.graphicsEffect())
        self.assertEqual(frame.sizeHint(), plain)

    def test_size_field_units_and_bytes(self):
        field = kit.SizeField()
        self.assertEqual(field.unit.currentText(), 'MB')
        seen = []
        field.changed.connect(lambda: seen.append(field.bytes()))
        field.amount.setValue(1.5)
        self.assertEqual(field.bytes(), 1_500_000)
        field.unit.setCurrentIndex(field.unit.findText('GB'))
        self.assertEqual(field.bytes(), 1_500_000_000)
        self.assertEqual(seen[-1], 1_500_000_000)
        count = len(seen)
        field.unit.setCurrentIndex(field.unit.findText('MB'))
        count = len(seen)
        field.set_bytes(2_500_000)       # 2,5 MB bleibt in MB
        self.assertEqual((field.unit.currentText(), field.bytes()), ('MB', 2_500_000))
        field.set_bytes(62_000)          # 0,062 MB wäre mit zwei Stellen ungenau
        self.assertEqual((field.unit.currentText(), field.bytes()), ('KB', 62_000))
        field.set_bytes(102_400)         # 100 KiB aus alten Suchen
        self.assertEqual(field.bytes(), 102_400)
        self.assertEqual(len(seen), count)
        field.set_bytes(0)
        self.assertEqual(field.text(), '')
        field.set_bytes(2_600_000)
        self.assertEqual(field.text().replace('.', ','), '2,6 MB')

    def test_inner_splitter_stops_reapplying_saved_sizes_while_dragging(self):
        from PySide6.QtTest import QTest
        settings = memory_settings('inner')
        settings.setValue('splitters/inner', [300, 100])
        host = QWidget(); column = QVBoxLayout(host)
        inner = kit.Splitter(key='inner', settings=settings)
        inner.addWidget(QWidget()); inner.addWidget(QWidget())
        column.addWidget(inner)
        host.resize(406, 100); host.show(); settle()
        self.assertTrue(inner._pending)
        QTest.mousePress(host, Qt.MouseButton.LeftButton)
        try:
            host.resize(600, 100); settle()
        finally:
            QTest.mouseRelease(host, Qt.MouseButton.LeftButton)
        self.assertIsNone(inner._pending)


class GalleryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_gallery_saves_light_and_dark(self):
        from document_search.ui.kit import gallery
        with tempfile.TemporaryDirectory() as folder:
            paths = gallery.save(folder, width=700)
            self.assertEqual([p.name for p in paths], ['kit-hell.png', 'kit-dunkel.png', 'kit-galerie.png'])
            for path in paths:
                self.assertGreater(path.stat().st_size, 10000)


class Sichtung0399Tests(unittest.TestCase):
    """Bausteine für Auftrag 21j (Vorlagen 0400/0401)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_split_button_main_and_menu(self):
        from PySide6.QtWidgets import QMenu
        menu = QMenu()
        menu.addAction('Im Browser (Drive)')
        button = kit.SplitButton('open-external', 'Öffnen', menu)
        fired = []
        button.triggered.connect(lambda: fired.append(1))
        button.main.click()
        self.assertEqual(fired, [1])
        self.assertIs(button.menu(), menu)
        self.assertEqual(button.height(), kit.tokens.HEIGHT_CONTROL)
        self.assertEqual(button.main.text(), 'Öffnen')
        self.assertEqual(button.arrow.accessibleName(), 'More options: Öffnen')
        with self.assertRaises(ValueError):
            kit.SplitButton('folder', '')

    def test_split_button_blocked_main_keeps_arrow(self):
        from PySide6.QtWidgets import QMenu
        button = kit.SplitButton('folder', 'Ordner', QMenu())
        button.set_main_enabled(False, 'Datei liegt nur auf der NAS')
        self.assertFalse(button.main.isEnabled())
        self.assertTrue(button.arrow.isEnabled())
        self.assertIn('nur auf der NAS', button.main.toolTip())
        fired = []
        button.triggered.connect(lambda: fired.append(1))
        button.main.click()
        self.assertEqual(fired, [])
        button.set_main_enabled(True)
        self.assertEqual(button.main.toolTip(), '')

    def test_split_button_compact_keeps_label(self):
        button = kit.SplitButton('open-external', 'Öffnen')
        button.show()
        wide = button.sizeHint().width()
        button.set_compact(True)
        self.assertEqual(button.main.text(), '')
        self.assertEqual(button.main.accessibleName(), 'Öffnen')
        self.assertEqual(button.main.toolTip(), 'Öffnen')
        self.assertLess(button.sizeHint().width(), wide)
        button.close()

    def test_split_button_dark_theme(self):
        button = kit.SplitButton('folder', 'Ordner')
        kit.set_theme(button, 'dark')
        button.show()
        self.assertIn(kit.tokens.DARK.card.lower(), button.styleSheet().lower())
        button.close()

    def test_choice_editable(self):
        choice = kit.Choice(['nas.example', '192.0.2.20'], editable=True, placeholder='Adresse der NAS')
        self.assertTrue(choice.isEditable())
        self.assertEqual(choice.lineEdit().placeholderText(), 'Adresse der NAS')
        choice.setEditText('nas.example')
        self.assertEqual(choice.currentText(), 'nas.example')
        self.assertEqual(choice.count(), 2)
        self.assertFalse(kit.Choice(['a']).isEditable())

    def test_banner_symbol_centered_on_single_line(self):
        from PySide6.QtWidgets import QPushButton
        banner = kit.Banner('info', '<b>Synology Document Search 0.40</b> ist verfügbar.', action=QPushButton('Aktualisieren'), closable=True)
        banner.resize(700, 60)
        banner.show()
        QApplication.processEvents()
        symbol = banner.symbol.geometry().center().y()
        text = banner.text.geometry().center().y()
        self.assertLessEqual(abs(symbol - text), 2)
        self.assertEqual(banner.accessibleName(), 'Synology Document Search 0.40 ist verfügbar.')
        banner.close()

    def test_help_list_dense_top_aligned_and_narrow(self):
        help = kit.HelpList()
        help.add_section('Wörter verbinden')
        fired = []
        help.add_row('Rechnung Strom', 'beide Wörter', 'Leerzeichen bedeutet „und“', action=lambda: fired.append(1))
        help.add_row('?echnung', 'Platzhalter am Wortanfang', 'sehr langsam, meist ohne Antwort', warning=True)
        help.resize(720, 600)
        help.show()
        QApplication.processEvents()
        first, second = help.rows
        self.assertLessEqual(first['row'].height(), kit.tokens.HEIGHT_ROW + 8)
        self.assertEqual(first['row'].y() + first['row'].height(), second['row'].y())
        self.assertIsNone(second['button'])
        first['button'].click()
        self.assertEqual(fired, [1])
        self.assertEqual(first['code'].text(), 'Rechnung Strom')
        self.assertTrue(first['note'].isVisible())
        help.resize(460, 600)
        QApplication.processEvents()
        index = first['grid'].indexOf(first['hint'])
        self.assertEqual(first['grid'].getItemPosition(index)[:2], (1, 1))
        for _ in range(40):
            help.add_row('Mai?', 'ein Zeichen am Ende', '')
        for _ in range(3):
            QApplication.processEvents()
        self.assertGreater(help.verticalScrollBar().maximum(), 0)
        help.close()

    def test_check_rows_same_height_and_aligned_counts(self):
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        host = QWidget()
        box = QVBoxLayout(host)
        plain = kit.CheckRow('Nur online', count=712)
        arrow = kit.CheckRow('Dokumente', count=409, expandable=True)
        child = kit.CheckRow('Drive', count=492, level=1)
        for row in (plain, arrow, child):
            box.addWidget(row)
        host.resize(320, 120)
        host.show()
        QApplication.processEvents()
        self.assertEqual({row.height() for row in (plain, arrow, child)}, {kit.tokens.HEIGHT_CONTROL})
        right = {row.count.mapTo(host, row.count.rect().topRight()).x() for row in (plain, arrow, child)}
        self.assertEqual(len(right), 1)
        self.assertFalse(plain.arrow.isVisible())
        seen = []
        arrow.expanded.connect(seen.append)
        arrow.arrow.click()
        self.assertEqual(seen, [True])
        self.assertTrue(arrow.is_expanded())
        flips = []
        plain.toggled.connect(flips.append)
        plain.checkbox.click()
        self.assertEqual(flips, [True])
        self.assertGreater(child.checkbox.mapTo(host, child.checkbox.rect().topLeft()).x(),
                           plain.checkbox.mapTo(host, plain.checkbox.rect().topLeft()).x())
        host.close()

    def test_tree_status_column_with_kit_delegate(self):
        from PySide6.QtWidgets import QTreeWidgetItem
        tree = kit.TreeWidget()
        tree.setHeaderLabels(['NAS-Ordner', 'In Windows'])
        parent = QTreeWidgetItem(['home', 'Getrennt'])
        parent.setData(1, kit.STATE_ROLE, 'error')
        child = QTreeWidgetItem(['Drive', 'Verbunden über X:'])
        child.setData(1, kit.STATE_ROLE, 'ready')
        parent.addChild(child)
        tree.addTopLevelItem(parent)
        tree.setItemDelegateForColumn(1, kit.KitDelegate(tree))
        tree.expandAll()
        tree.setCurrentItem(child)
        tree.resize(360, 160)
        tree.show()
        QApplication.processEvents()
        image = tree.grab().toImage()
        self.assertFalse(image.isNull())
        self.assertEqual(tree.first_visible_column(), 0)
        tree.close()

    def test_choice_option_disabled_with_note(self):
        choice = kit.Choice([('Kein Laufwerk', ''), ('Z:', 'Z:'), ('Y:', 'Y:')])
        choice.setCurrentIndex(1)
        choice.set_option_enabled('Z:', False, 'belegt (home, getrennt)')
        self.assertFalse(choice.model().item(1).isEnabled())
        self.assertEqual(choice.itemText(1), 'Z: belegt (home, getrennt)')
        self.assertEqual(choice.currentIndex(), 0)
        choice.set_option_enabled('Z:', True)
        self.assertEqual(choice.itemText(1), 'Z:')
        with self.assertRaises(ValueError):
            choice.set_option_enabled('Q:', False)


class HelpListHeightForWidthTests(unittest.TestCase):
    """Befund 0.39.12-1: Höhe vor dem Zeigen für die Zielbreite messen."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        from document_search.ui.kit import HelpList
        help_list = HelpList()
        help_list.add_section('Abschnitt')
        for index in range(8):
            help_list.add_row(f'Muster {index}', 'Bedeutung mit etwas längerem Text', 'Hinweis zum Muster', action=lambda: None)
        help_list.add_note('Eine Anmerkung am Ende der Liste.')
        return help_list

    def test_hidden_measurement_matches_shown_layout(self):
        help_list = self.build()
        help_list.resize(300, 200)
        before = help_list.height_for_width(680)
        help_list.resize(680 + 2 * help_list.frameWidth(), before + 2 * help_list.frameWidth())
        help_list.show()
        for _ in range(5):
            self.app.processEvents()
        self.assertFalse(help_list._narrow)
        self.assertEqual(before, help_list.height_for_width(help_list.viewport().width()))
        self.assertEqual(0, help_list.verticalScrollBar().maximum())
        help_list.close()

    def test_narrow_width_is_taller(self):
        help_list = self.build()
        self.assertGreater(help_list.height_for_width(400), help_list.height_for_width(680))


class StepOneBuildingBlockTests(unittest.TestCase):
    """Baukasten Schritt 1: Fortschritt, Reiter, Listen, Textflächen, Auswahlpunkte."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def themed(self, widget, mode):
        kit.set_theme(widget, mode)
        settle()
        return tokens.DARK if mode == 'dark' else tokens.LIGHT

    def test_progress_bar_determinate_with_text(self):
        bar = kit.ProgressBar(text=True)
        bar.setRange(0, 10)
        bar.setValue(5)
        bar.setFormat('%v / %m Dateien')
        bar.resize(300, bar.height())
        bar.show()
        settle()
        self.assertEqual(bar.text(), '5 / 10 Dateien')
        self.assertGreaterEqual(bar.height(), tokens.PROGRESS_BAR)
        track = bar.bar_rect()
        self.assertLess(track.width(), 300)
        self.assertAlmostEqual(bar.chunk_rect().width(), track.width() / 2, delta=1)
        self.assertEqual(bar.styleSheet(), '')
        bar.close()

    def test_progress_bar_without_text_is_thin_and_full_width(self):
        bar = kit.ProgressBar()
        bar.setValue(30)
        bar.resize(200, 20)
        self.assertEqual(bar.height(), tokens.PROGRESS_BAR)
        self.assertEqual(bar.bar_rect().width(), 200)

    def test_progress_bar_busy_animates_only_while_visible(self):
        bar = kit.ProgressBar(busy=True)
        self.assertTrue(bar.is_busy())
        bar.resize(200, tokens.PROGRESS_BAR)
        bar.show()
        settle()
        self.assertTrue(bar._timer.isActive())
        before = bar.chunk_rect().right()
        bar._advance()
        self.assertGreater(bar.chunk_rect().right(), before)
        bar.hide()
        self.assertFalse(bar._timer.isActive())
        bar.set_busy(False)
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 100))
        bar.setRange(0, 0)
        self.assertTrue(bar.is_busy())

    def test_progress_bar_paints_light_and_dark(self):
        for mode in ('light', 'dark'):
            bar = kit.ProgressBar()
            bar.setValue(100)
            bar.resize(100, tokens.PROGRESS_BAR)
            p = self.themed(bar, mode)
            image = bar.grab().toImage()
            self.assertEqual(image.pixelColor(50, tokens.PROGRESS_BAR // 2).name(), p.accent.casefold(), mode)

    def test_tabs_height_and_selected_accent(self):
        tabs = kit.Tabs()
        tabs.addTab(QLabel('a'), 'Gespeichert (3)')
        tabs.addTab(QLabel('b'), 'Verlauf (12)')
        for mode in ('light', 'dark'):
            p = self.themed(tabs, mode)
            self.assertIn(f'solid {p.accent}', tabs.styleSheet())
            self.assertIn(p.card, tabs.styleSheet())
        tabs.show()
        settle()
        self.assertEqual(tabs.tabBar().tabRect(0).height(), tokens.HEIGHT_ROW)
        tabs.setTabVisible(1, False)
        self.assertFalse(tabs.isTabVisible(1))
        plain = kit.Tabs(frame=False)
        self.assertIn('pane{border:0', plain.styleSheet())
        tabs.close()

    def test_list_rows_and_selection_like_table(self):
        for factory in (kit.ListWidget, kit.List):
            for height in (28, 32):
                view = factory(row_height=height)
                source = QStandardItemModel()
                for index in range(6):
                    source.appendRow(QStandardItem(f'Eintrag {index}'))
                if isinstance(view, kit.ListWidget):
                    for index in range(6):
                        view.addItem(f'Eintrag {index}')
                else:
                    view.setModel(source)
                view.resize(240, view.rows_height(6))
                view.show()
                settle()
                first = view.visualRect(view.model().index(1, 0))
                self.assertEqual(first.height(), height)
                self.assertEqual(view.verticalScrollBar().maximum(), 0)
                view.setCurrentIndex(view.model().index(1, 0))
                settle()
                image = view.viewport().grab().toImage()
                p = tokens.palette(view)
                self.assertEqual(image.pixelColor(1, first.center().y()).name(), p.accent.casefold())
                self.assertEqual(image.pixelColor(first.center().x(), first.center().y()).name(), p.selection.casefold())
                view.close()
        with self.assertRaises(ValueError):
            kit.List(row_height=30)

    def test_list_dividers_optional(self):
        view = kit.ListWidget(dividers=True)
        view.addItems(['a', 'b'])
        view.resize(200, view.rows_height(2))
        view.show()
        settle()
        rect = view.visualItemRect(view.item(0))
        image = view.viewport().grab().toImage()
        self.assertEqual(image.pixelColor(rect.center().x(), rect.bottom()).name(), tokens.palette(view).divider.casefold())
        view.close()

    def test_list_check_items(self):
        view = kit.ListWidget()
        view.addItem('PDF')
        view.item(0).setFlags(view.item(0).flags() | Qt.ItemFlag.ItemIsUserCheckable)
        view.item(0).setCheckState(Qt.CheckState.Checked)
        view.resize(200, view.rows_height(1))
        view.show()
        settle()
        self.assertFalse(view.viewport().grab().toImage().isNull())
        view.close()

    def test_text_view_rich_links_and_mono(self):
        view = kit.TextView('<p>Neu in <a href="https://example.invalid">Version 2</a></p>')
        self.assertTrue(view.isReadOnly())
        self.assertTrue(view.openExternalLinks())
        self.assertIn('Version 2', view.toPlainText())
        for mode in ('light', 'dark'):
            p = self.themed(view, mode)
            from PySide6.QtGui import QPalette
            self.assertEqual(view.palette().color(QPalette.ColorRole.Link).name(), p.info.casefold())
            self.assertIn(p.info, view.document().defaultStyleSheet())
            anchor = view.document().begin().begin()
            while not anchor.atEnd() and not anchor.fragment().charFormat().isAnchor():
                anchor += 1
            self.assertEqual(anchor.fragment().charFormat().foreground().color().name(), p.info.casefold())
            self.assertIn(p.card, view.styleSheet())
        log = kit.TextView('Zeile 1\nZeile 2', rich=False, mono=True, wrap=False, links=False)
        self.assertEqual(log.toPlainText(), 'Zeile 1\nZeile 2')
        self.assertTrue(log.property('kitMono'))
        self.assertEqual(log.lineWrapMode(), log.LineWrapMode.NoWrap)
        self.assertFalse(log.openLinks())

    def test_text_area_input_and_read_only(self):
        area = kit.TextArea(placeholder='Notiz', lines=3)
        self.assertFalse(area.isReadOnly())
        self.assertTrue(area.tabChangesFocus())
        self.assertGreaterEqual(area.minimumHeight(), area.fontMetrics().lineSpacing() * 3)
        self.assertIn(':focus', area.styleSheet())
        self.assertGreater(kit.TextArea(lines=6).minimumHeight(), area.minimumHeight())
        licence = kit.TextArea('MIT License', read_only=True, mono=True)
        self.assertTrue(licence.isReadOnly())
        self.assertNotIn(':focus', licence.styleSheet())
        licence.setReadOnly(False)
        self.assertIn(':focus', licence.styleSheet())
        for mode in ('light', 'dark'):
            p = self.themed(area, mode)
            self.assertIn(p.text, area.styleSheet())

    def test_radio_button_paints_accent_dot(self):
        for mode in ('light', 'dark'):
            button = kit.RadioButton('Neben dem Original', checked=True)
            p = self.themed(button, mode)
            button.resize(button.sizeHint())
            image = button.grab().toImage()
            center = button.indicator_rect().center()
            self.assertEqual(image.pixelColor(center.x(), center.y()).name(), p.accent.casefold(), mode)

    def test_radio_group_values_details_and_signal(self):
        group = kit.RadioGroup([('Neben dem Original', 'adjacent'), ('Unterordner', 'subfolder'), 'Ersetzen'])
        seen = []
        group.changed.connect(seen.append)
        self.assertEqual(group.value(), 'adjacent')
        host = group.add_detail('subfolder', kit.TextField('OCR'))
        self.assertFalse(host.isEnabled())
        group.set_value('subfolder')
        self.assertEqual(group.value(), 'subfolder')
        self.assertTrue(host.isEnabled())
        group.button('Ersetzen').click()
        self.assertEqual(seen, ['subfolder', 'Ersetzen'])
        self.assertFalse(host.isEnabled())
        self.assertEqual(sum(button.isChecked() for button in group.buttons.values()), 1)
        with self.assertRaises(ValueError):
            group.set_value('fehlt')
        with self.assertRaises(ValueError):
            group.add_option('Doppelt', 'adjacent')
        free = kit.RadioGroup(['a', 'b'], details_follow=False)
        self.assertTrue(free.add_detail('b', QLabel('x')).isEnabled())

    def test_scroll_pane_surface_and_horizontal(self):
        pane = kit.ScrollPane(QLabel('Inhalt'), surface='window', horizontal=True)
        p = self.themed(pane, 'light')
        self.assertIn(f'background:{p.background}', pane.styleSheet())
        self.assertEqual(pane.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        card = kit.ScrollPane(QLabel('Inhalt'))
        self.assertIn(f'background:{tokens.palette(card).card}', card.styleSheet())
        # Nie abschneiden: auch ohne ``horizontal`` Bildlauf bei Bedarf (Prüfung 0.40.0).
        self.assertEqual(card.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.assertFalse(kit.ScrollPane(resizable=False).widgetResizable())
        with self.assertRaises(ValueError):
            kit.ScrollPane(surface='glass')
        canvas = kit.ScrollPane(QLabel('Seite'), surface='pdf_canvas')
        for mode in ('light', 'dark'):
            p = self.themed(canvas, mode)
            self.assertIn(f'background:{p.pdf_canvas}', canvas.styleSheet())

    def test_edit_and_grip_icons(self):
        for name in ('edit', 'grip'):
            self.assertIn(name, kit.icons.NAMES)
            image = kit.icons.icon(name).pixmap(16, 16).toImage()
            painted = sum(image.pixelColor(x, y).alpha() > 0 for x in range(16) for y in range(16))
            self.assertGreater(painted, 10, name)

    def test_step_one_blocks_keep_qt_types(self):
        from PySide6.QtWidgets import QListView, QPlainTextEdit, QProgressBar, QRadioButton, QTabWidget, QTextBrowser
        for widget, base in ((kit.ProgressBar(), QProgressBar), (kit.Tabs(), QTabWidget), (kit.List(), QListView),
                             (kit.TextView(), QTextBrowser), (kit.TextArea(), QPlainTextEdit),
                             (kit.RadioButton('a'), QRadioButton)):
            self.assertIsInstance(widget, base)
            self.assertTrue(widget.property('kit'))


def contrast(first, second):
    def luminance(color):
        values = []
        for channel in (color.redF(), color.greenF(), color.blueF()):
            values.append(channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4)
        return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]
    a, b = sorted((luminance(QColor(first)), luminance(QColor(second))), reverse=True)
    return (a + 0.05) / (b + 0.05)


class StepOneBBuildingBlockTests(unittest.TestCase):
    """Baukasten Schritt 1b: Hervorhebung, Rahmen, Einfügelinie, Hinweis mit Ton."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def themed(self, widget, mode):
        kit.set_theme(widget, mode)
        settle()
        return tokens.DARK if mode == 'dark' else tokens.LIGHT

    def test_attention_only_for_primary(self):
        with self.assertRaises(ValueError):
            kit.Button('Weiter').set_attention(True)
        button = kit.Button('Suchen', primary=True)
        self.assertFalse(button.is_attention())
        button.set_attention(True)
        self.assertTrue(button.is_attention())
        button.set_primary(False)
        self.assertFalse(button.is_attention())

    def test_attention_paints_warning_fill_in_both_modes(self):
        for mode in ('light', 'dark'):
            holder = QWidget()
            layout = QVBoxLayout(holder)
            button = kit.Button('Suche aktualisieren', primary=True)
            layout.addWidget(button)
            p = self.themed(holder, mode)
            button.set_attention(True)
            holder.show()
            settle()
            image = button.grab().toImage()
            fill = image.pixelColor(4, button.height() // 2).name()
            self.assertEqual(fill, tokens.ATTENTION.casefold(), mode)
            self.assertGreaterEqual(contrast(tokens.ATTENTION, p.on_accent), 4.5, mode)
            self.assertGreaterEqual(contrast(tokens.ATTENTION_PRESSED, p.on_accent), 4.5, mode)
            self.assertIn(f':pressed{{background:{tokens.ATTENTION_PRESSED}', button.styleSheet())
            self.assertIn(f':disabled{{background:{p.background}', button.styleSheet())
            button.set_attention(False)
            settle()
            self.assertEqual(button.grab().toImage().pixelColor(4, button.height() // 2).name(), p.accent.casefold(), mode)
            holder.close()

    def test_frame_tones_border_only_on_itself(self):
        for mode in ('light', 'dark'):
            holder = QWidget()
            holder_layout = QVBoxLayout(holder)
            holder_layout.setContentsMargins(10, 10, 10, 10)
            frame = kit.Frame()
            frame.setObjectName('conditionRow')
            inner = QVBoxLayout(frame)
            inner.setContentsMargins(8, 8, 8, 8)
            child = kit.Frame(tone='accent')
            child.setFixedHeight(20)
            label = QLabel('Text')
            inner.addWidget(label)
            inner.addWidget(child)
            holder_layout.addWidget(frame)
            p = self.themed(holder, mode)
            holder.resize(240, 120)
            holder.show()
            settle()
            self.assertEqual(frame.objectName(), 'conditionRow')
            image = frame.grab().toImage()
            middle = frame.height() // 2
            self.assertEqual(image.pixelColor(0, middle).name(), p.border.casefold(), mode)
            self.assertEqual(image.pixelColor(frame.width() // 2, 1).name(), image.pixelColor(frame.width() // 2, 5).name())
            self.assertNotEqual(label.styleSheet(), frame.styleSheet())
            label_image = label.grab().toImage()
            self.assertNotEqual(label_image.pixelColor(0, label.height() // 2).name(), p.border.casefold())
            child_image = child.grab().toImage()
            self.assertEqual(child.border_width(), 2)
            self.assertEqual(child_image.pixelColor(1, child.height() // 2).name(), p.accent_line.casefold(), mode)
            frame.set_tone('accent')
            settle()
            self.assertEqual(frame.grab().toImage().pixelColor(1, middle).name(), p.accent_line.casefold(), mode)
            with self.assertRaises(ValueError):
                frame.set_tone('error')
            holder.close()

    def test_insertion_line(self):
        for mode in ('light', 'dark'):
            holder = QWidget()
            holder.resize(300, 200)
            line = kit.InsertionLine(holder)
            p = self.themed(holder, mode)
            holder.show()
            settle()
            self.assertFalse(line.isVisible())
            self.assertTrue(line.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            line.show_at(10, 40, 200)
            settle()
            self.assertTrue(line.isVisible())
            self.assertEqual((line.x(), line.y(), line.width(), line.height()), (10, 40, 200, tokens.INSERTION_LINE))
            self.assertEqual(line.grab().toImage().pixelColor(100, 1).name(), p.accent_line.casefold(), mode)
            line.show_at(0, 0, 0)
            self.assertEqual(line.width(), 1)
            holder.close()

    def test_hint_tones(self):
        hint = kit.Hint('Gedämpft')
        self.assertEqual(hint.tone, 'muted')
        for mode in ('light', 'dark'):
            p = self.themed(hint, mode)
            for tone in kit.Hint.TONES:
                hint.set_tone(tone)
                self.assertIn(f'color:{getattr(p, tone)};', hint.styleSheet(), (mode, tone))
        self.assertEqual(kit.Hint('a', tone='warning').tone, 'warning')
        self.assertEqual(kit.Hint('a', tone='ready').tone, 'ready')  # Auftrag 44 Nacharbeit
        with self.assertRaises(ValueError):
            kit.Hint('a', tone='bereit')
        self.assertEqual(hint.font().pixelSize(), tokens.FONT_SMALL)

    def test_hint_tone_paints_text_color(self):
        for mode in ('light', 'dark'):
            hint = kit.Hint('████', tone='error', wrap=False)
            p = self.themed(hint, mode)
            hint.adjustSize()
            hint.show()
            settle()
            image = hint.grab().toImage()
            colors = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
            self.assertIn(p.error.casefold(), colors, mode)
            hint.close()



class ColumnWidthPersistenceTests(unittest.TestCase):
    """Prüfung 0.39.15: Qt-Vorgaben wurden als Nutzerbreiten gespeichert."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def settings(self):
        import tempfile
        from PySide6.QtCore import QSettings
        folder = tempfile.mkdtemp()
        return QSettings(folder + '/t.ini', QSettings.Format.IniFormat)

    def build(self, settings):
        table = kit.TableWidget(0, 5, fill=1, key='probe-hide', settings=settings)
        table.setHorizontalHeaderLabels(['NAS-Ordner', 'Zugriffsart', 'Windows-Pfad', 'Prüfstatus', 'x'])
        table.setColumnHidden(4, True)
        table.insertRow(0)
        for column, text in enumerate(['/home/Drive', 'Synology Drive', 'D:/Synology/Drive', 'Nicht geprüft']):
            table.setItem(0, column, QTableWidgetItem(text))
        table.resize(1000, 300)
        table.show()
        settle()
        return table

    def test_hiding_a_column_is_not_a_user_width(self):
        settings = self.settings()
        table = self.build(settings)
        self.assertIsNone(settings.value('tables/probe-hide'))
        self.assertFalse(table._kit_columns.user_sized)
        header = table.horizontalHeader()
        self.assertGreater(header.sectionSize(1), 500)
        table.close()

    def test_saved_qt_defaults_are_discarded(self):
        settings = self.settings()
        settings.setValue('tables/probe-hide', [100, 100, 100, 100, 0])
        table = self.build(settings)
        header = table.horizontalHeader()
        self.assertNotEqual([header.sectionSize(c) for c in (0, 2, 3)], [100, 100, 100])
        self.assertIsNone(settings.value('tables/probe-hide'))
        table.close()



class CheckedButtonTests(unittest.TestCase):
    """Prüfung 0.40.0: eingerasteter Knopf muss sich abheben."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_checked_secondary_button_uses_selection_fill(self):
        for mode in ('light', 'dark'):
            button = kit.Button('Ähnliche Begriffe')
            button.setCheckable(True)
            kit.set_theme(button, mode)
            p = tokens.DARK if mode == 'dark' else tokens.LIGHT
            button.resize(button.sizeHint())
            settle()
            off = button.grab().toImage().pixelColor(6, button.height() // 2).name()
            button.setChecked(True)
            settle()
            on = button.grab().toImage().pixelColor(6, button.height() // 2).name()
            self.assertEqual(off, p.card.casefold(), mode)
            self.assertEqual(on, p.selection.casefold(), mode)
            self.assertNotEqual(off, on)



class NarrowFormTests(unittest.TestCase):
    """Prüfung 0.40.0: schmale Fenster schneiden nichts ab."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _form(self):
        form = kit.Form()
        combo = kit.Choice(); combo.addItem('Automatisch (geprüftes PaddleOCR bevorzugen)')
        first = form.add_row('OCR-Engine', combo)
        form.add_row('Ausrichtung', kit.CheckBox('Seitenausrichtung automatisch korrigieren und sehr lange Beschreibung'))
        return form, first

    def test_wide_form_keeps_label_column(self):
        form, row = self._form()
        form.resize(900, 300); form.show(); settle()
        self.assertFalse(form.stacked)
        self.assertEqual(row.label.width(), tokens.LABEL_COLUMN)
        self.assertLessEqual(abs(row.label.geometry().center().y() - row.field.geometry().center().y()), 1)

    def test_narrow_form_stacks_label_above_field(self):
        form, row = self._form()
        width = form._side_by_side_width() - 40
        form.resize(width, 300); form.show(); settle()
        self.assertTrue(form.stacked)
        self.assertLess(row.label.geometry().bottom(), row.field.geometry().top())
        self.assertLessEqual(row.field.geometry().right(), form.width())
        form.resize(900, 300); settle()
        self.assertFalse(form.stacked)

    def test_minimum_width_allows_stacking(self):
        form, _ = self._form()
        self.assertLess(form.minimumSizeHint().width(), tokens.LABEL_COLUMN + 200)

    def test_long_checkbox_wraps_instead_of_widening(self):
        box = kit.CheckBox('Für mich freigegebene Dateien (Synology Drive) in jede Suche einbeziehen')
        single = box.sizeHint().width()
        self.assertLess(box.minimumSizeHint().width(), single)
        self.assertTrue(box.hasHeightForWidth())
        self.assertGreater(box.heightForWidth(single // 2), box.heightForWidth(single))
        box.resize(single // 2, box.heightForWidth(single // 2)); box.show(); settle()
        box.grab()
        self.assertTrue(box.hitButton(box.rect().bottomRight() - QPoint(2, 2)))



class ElidedStatusTests(unittest.TestCase):
    """Prüfung 0.40.0: Zusatzangabe der Statuszeile endet mit „…“."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_status_detail_elides_with_tooltip(self):
        line = kit.StatusLine('ready', 'Bereit', 'Wörterbuch geladen, Stand 16.11.2026')
        line.resize(140, line.sizeHint().height()); line.show(); settle()
        self.assertTrue(line.detail.property('elide'))
        self.assertTrue(line.detail.is_elided())
        self.assertEqual(line.detail.toolTip(), 'Wörterbuch geladen, Stand 16.11.2026')
        line.grab()
        line.resize(600, line.height()); settle()
        self.assertFalse(line.detail.is_elided())



class LightRefreshTests(unittest.TestCase):
    """Ohne erzwungenes Thema kein Beobachter je Baustein; Systemwechsel
    hell/dunkel kommt über ``paletteChanged`` (Ladezeiten 0.40.0)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from document_search.ui.kit import style
        self.style = style
        self.saved = (style._forced_theme, tokens.forced_theme, QPalette(self.app.palette()))
        style._forced_theme = False
        tokens.forced_theme = False

    def tearDown(self):
        self.style._forced_theme, tokens.forced_theme, palette = self.saved
        self.app.setPalette(palette)
        settle()

    def test_no_filter_and_palette_switch_refreshes(self):
        self.app.setPalette(tokens.qpalette(False)); settle()
        button = kit.Button('Weiter')
        self.assertFalse(hasattr(button, '_kit_refresher'))
        self.assertIn(tokens.LIGHT.card, button.styleSheet())
        self.app.setPalette(tokens.qpalette(True)); settle()
        self.assertIn(tokens.DARK.card, button.styleSheet())



class CheckRowElideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_row_text_stays_one_line_with_tooltip(self):
        row = kit.CheckRow('Sehr langer Dateityp mit vielen Wörtern dahinter', count=409)
        row.resize(160, row.height()); row.show(); settle()
        self.assertFalse(row.checkbox.hasHeightForWidth())
        self.assertEqual(row.height(), tokens.HEIGHT_CONTROL)
        self.assertEqual(row.checkbox.toolTip(), 'Sehr langer Dateityp mit vielen Wörtern dahinter')
        self.assertLess(row.checkbox.minimumSizeHint().width(), row.checkbox.sizeHint().width())
        row.grab()


if __name__ == '__main__':
    unittest.main()


class SortArrowSpaceTest(unittest.TestCase):
    def test_sorted_header_keeps_text_out_of_arrow(self):
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtGui import QStandardItemModel
        from document_search.ui.kit import Table
        from document_search.ui.kit.table import SORT_ARROW
        model = QStandardItemModel(1, 2)
        model.setHorizontalHeaderLabels(['Name', 'Größe'])
        table = Table(fill=0, align={1: 'right'})
        table.setModel(model)
        table.setSortingEnabled(True)
        table.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        header = table.horizontalHeader()
        text, arrow = header.label_rects(QRect(0, 0, 80, 32), 1)
        self.assertFalse(arrow.isNull())
        self.assertLess(text.right(), arrow.left())
        self.assertEqual(arrow.width(), SORT_ARROW)
        text, arrow = header.label_rects(QRect(0, 0, 80, 32), 0)
        self.assertTrue(arrow.isNull())
        self.assertGreaterEqual(table.columns.heading_width(1) if hasattr(table, 'columns') else header.label_width(1),
                                header.label_width(1))


class PartialCheckTest(unittest.TestCase):
    def test_partial_state_is_distinct(self):
        from PySide6.QtCore import Qt
        from document_search.ui.kit import CheckBox
        box = CheckBox('Teilweise')
        box.setTristate(True)
        box.resize(160, 24)
        images = {}
        for state in (Qt.CheckState.PartiallyChecked, Qt.CheckState.Checked):
            box.setCheckState(state)
            images[state] = box.grab().toImage()
        self.assertNotEqual(images[Qt.CheckState.PartiallyChecked], images[Qt.CheckState.Checked])


class LimitFieldTest(unittest.TestCase):
    def test_unlimited_and_cap(self):
        from document_search.ui.kit import LimitField
        opening = LimitField(None, unlimited=True)
        self.assertIsNone(opening.limit())
        self.assertEqual(opening.text(), 'unlimited')
        preview = LimitField(50).cap_by(opening)
        self.assertEqual(preview.limit(), 50)
        opening.set_limit(10)
        self.assertEqual(preview.limit(), 10)
        preview.set_limit(30)
        self.assertEqual(preview.limit(), 10)
        opening.set_limit(None)
        preview.set_limit(80)
        self.assertEqual(preview.limit(), 80)
        self.assertEqual(preview.text(), '80 MB')

    def test_unlimited_word_follows_the_interface_language(self):
        from PySide6.QtGui import QValidator
        from document_search.i18n import using_language
        from document_search.ui.kit import LimitField
        with using_language(QApplication.instance(), 'de'):
            field = LimitField(None, unlimited=True)
            self.assertEqual(field.text(), 'unbegrenzt')
            self.assertEqual(field.validate('unbegrenzt'[:4], 4)[0], QValidator.State.Intermediate)
            self.assertEqual(field.validate('Unbegrenzt', 10)[0], QValidator.State.Acceptable)
            self.assertEqual(field.validate('unlimited', 9)[0], QValidator.State.Invalid)
            field.setValue(field.valueFromText('unbegrenzt'))
            self.assertIsNone(field.limit())

    def test_without_unlimited(self):
        from document_search.ui.kit import LimitField
        field = LimitField(5, maximum=100)
        with self.assertRaises(ValueError):
            field.set_limit(None)
        field.set_limit(500)
        self.assertEqual(field.limit(), 100)


class MatrixFormTest(unittest.TestCase):
    def test_rows_and_cells(self):
        from PySide6.QtWidgets import QLabel
        from document_search.ui.kit import LimitField, MatrixForm
        matrix = MatrixForm(('Heimnetz', 'Extern'))
        matrix.add_group('Vorschau automatisch bis')
        row = matrix.add_row('Auf diesem PC', [LimitField(50), '(gleich)'], tip='Erklärung')
        self.assertIsInstance(row['cells'][1], QLabel)
        self.assertEqual(row['cells'][1].text(), '(gleich)')
        self.assertEqual(row['mark'].toolTip(), 'Erklärung')
        with self.assertRaises(ValueError):
            matrix.add_row('Falsch', [LimitField(1)])
        self.assertEqual([h.text() for h in matrix.headers], ['Heimnetz', 'Extern'])


class FormColumnWidthTest(unittest.TestCase):
    def test_wide_field_and_action_in_different_rows_stack_in_time(self):
        from PySide6.QtWidgets import QApplication
        from document_search.ui.kit import Button, Choice, Form, TextField, tokens
        form = Form()
        choice = Choice(['Windows-Downloads', 'Fester Ordner …', 'Jedes Mal fragen'])
        form.add_row('Downloads speichern in', choice)
        field = TextField()
        button = Button('Ordner wählen …')
        form.add_row('Download-Ordner', field, button)
        need = (tokens.LABEL_COLUMN + tokens.SPACE_L + max(choice.minimumSizeHint().width(), field.minimumSizeHint().width())
                + tokens.SPACE_L + button.minimumSizeHint().width())
        self.assertGreaterEqual(form._side_by_side_width(), need)
        form.resize(need - 1, 200)
        form.show()
        QApplication.processEvents()
        self.assertTrue(form.stacked)
        form.resize(need + Form.STACK_HYSTERESIS + 1, 200)
        QApplication.processEvents()
        self.assertFalse(form.stacked)
        self.assertGreaterEqual(choice.x(), tokens.LABEL_COLUMN)
        form.close()


class FormulaWordLineTests(unittest.TestCase):
    """Auftrag 44 O2: Formel mit eigenen Trennzeichen und Grenze auf zwei Zeilen."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def syntax(text):
        return {'text': text, 'kind': 'syntax'}

    @staticmethod
    def word(text, kind='plain'):
        return {'text': text, 'key': f'w:{text}', 'kind': kind, 'tooltip': text}

    def line(self, width=360, **options):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        line = kit.WordLine(parent=root, **options)
        layout.addWidget(line)
        root.resize(width, 200)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        return line

    def test_default_separator_unchanged(self):
        line = self.line()
        line.set_words([self.word('a'), self.word('b'), self.word('c')])
        self.assertEqual([dot.text() for dot in line._dots], ['·', '·'])
        self.assertEqual([item['text'] for item in line.visible_items()], ['a', 'b', 'c'])

    def test_words_inside_function_brackets_stay_clickable(self):
        line = self.line(separator=None)
        keys = []
        line.menu_requested.connect(keys.append)
        line.set_words([self.syntax('ODER('), self.word('rechnung', 'choice'), self.syntax(','),
                        self.word('quittung'), self.syntax(')')])
        settle()
        self.assertEqual(line._dots, [])
        self.assertEqual([link.text_value() for link in line.links()], ['rechnung', 'quittung'])
        self.assertEqual([item['kind'] for item in line.visible_items()],
                         ['syntax', 'choice', 'syntax', 'plain', 'syntax'])
        line.link('w:rechnung').open_menu()
        self.assertEqual(keys, ['w:rechnung'])
        opening, first = line._syntax[0], line.links()[0]
        self.assertEqual(first.x(), opening.x() + opening.width(), 'Nach „ODER(“ folgt das Wort ohne Abstand.')
        comma = line._syntax[1]
        self.assertEqual(comma.x(), first.x() + first.width(), 'Das Komma steht ohne Abstand am Wort.')

    def test_semicolon_separator_without_gap(self):
        line = self.line(separator=None)
        line.set_words([self.syntax('ODER('), self.word('rechnung'), self.syntax(';'),
                        self.word('quittung'), self.syntax(')'), self.syntax('·'), self.word('beleg')])
        settle()
        first, semicolon = line.links()[0], line._syntax[1]
        self.assertEqual(semicolon.x(), first.x() + first.width(), 'Das „;“ steht ohne Abstand am Wort.')
        self.assertGreater(line.links()[1].x(), semicolon.x() + semicolon.width(), 'Nach „;“ folgt ein Abstand.')
        self.assertEqual(line.full_text(), 'ODER(rechnung; quittung) · beleg')

    def test_no_automatic_dot_next_to_syntax(self):
        line = self.line()
        line.set_words([self.word('a'), self.syntax('ODER('), self.word('b'), self.syntax(')'), self.word('c')])
        self.assertEqual(line._dots, [])
        line.set_words([self.word('a'), self.word('b')])
        self.assertEqual(len(line._dots), 1)

    def test_two_lines_then_visible_ellipsis_with_full_tooltip(self):
        line = self.line(width=260, separator=None, max_lines=2)
        items = []
        for index in range(14):
            items += [self.syntax('·'), self.word(f'beleg{index}')] if index else [self.word('beleg0')]
        line.set_words(items)
        settle()
        self.assertTrue(line.elided())
        self.assertTrue(line.more.isVisible())
        self.assertEqual(line.heightForWidth(line.width()), 2 * line._line)
        self.assertEqual(line.more.y() // line._line, 1, '„…“ steht auf der zweiten Zeile.')
        full = line.full_text()
        self.assertIn('beleg13', full)
        self.assertEqual(line.more.toolTip(), full)
        self.assertEqual(line.toolTip(), full)
        self.assertNotIn('beleg13', [item['text'] for item in line.visible_items()])
        line.set_full_text('ODER(beleg0, …)')
        self.assertEqual(line.more.toolTip(), 'ODER(beleg0, …)')
        line.set_max_lines(None)
        settle()
        self.assertFalse(line.elided())
        self.assertFalse(line.more.isVisible())
        self.assertIn('beleg13', [item['text'] for item in line.visible_items()])

    def test_short_formula_not_elided(self):
        line = self.line(separator=None, max_lines=2)
        line.set_words([self.syntax('NICHT('), self.word('entwurf'), self.syntax(')')])
        settle()
        self.assertFalse(line.elided())
        self.assertEqual(line.toolTip(), '')


class SearchFieldHighlightTests(unittest.TestCase):
    """Auftrag 44 O2: Markierungsarten neben der Rechtschreibung."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def field(self, text):
        field = kit.SearchField(text)
        field.resize(400, 30)
        field.show()
        settle()
        self.addCleanup(field.deleteLater)
        return field

    def test_kinds_are_kept_apart_and_independent_of_marks(self):
        field = self.field('ODER(rechnung, beleg) and Wort1')
        field.set_marks([(5, 13)])
        field.set_highlights('pair', [(4, 5), (20, 21)])
        field.set_highlights('operator', [(22, 25)])
        field.set_highlights('placeholder', [(26, 31)])
        field.set_highlights('error', [(0, 4)])
        self.assertEqual(field.marks(), [(5, 13)])
        self.assertEqual(field.highlights('pair'), [(4, 5), (20, 21)])
        self.assertEqual(field.highlights('operator'), [(22, 25)])
        self.assertEqual(field.highlights('placeholder'), [(26, 31)])
        self.assertEqual(field.highlights('error'), [(0, 4)])
        field.set_highlights('pair', [])
        self.assertEqual(field.highlights('pair'), [])
        self.assertEqual(field.highlights('operator'), [(22, 25)])
        field.repaint()

    def test_highlight_is_dropped_when_text_changes_there(self):
        field = self.field('rechnung and beleg')
        field.set_highlights('operator', [(9, 12)])
        field.setText('rechnung AND beleg')
        self.assertEqual(field.highlights('operator'), [])

    def test_unknown_kind_is_refused(self):
        field = self.field('x')
        with self.assertRaises(ValueError):
            field.set_highlights('bunt', [(0, 1)])

    def test_highlight_at_reports_kinds(self):
        field = self.field('ODER(a, b)')
        field.set_highlights('pair', [(4, 5)])
        field.set_highlights('error', [(0, 10)])
        point = QPoint(int(field.text_x(4)) + 1, field.height() // 2)
        self.assertEqual(set(field.highlight_at(point)), {'pair', 'error'})

