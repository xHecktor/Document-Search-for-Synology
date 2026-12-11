"""Teil Z: KitDelegate rechnet Farben je Bild und gekürzte Texte nur einmal."""
import unittest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QImage, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from document_search.ui import kit
from document_search.ui.kit import tokens
from document_search.ui.kit.table import ALIGN, KitDelegate


def setUpModule():
    global app
    app = QApplication.instance() or QApplication([])


def settle():
    for _ in range(5):
        app.processEvents()


def memory_settings(name):
    settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, 'sds-test', 'kit-0540-' + name)
    settings.clear()
    return settings


class KitDelegateFrameTests(unittest.TestCase):
    def table(self, rows=3, align=None):
        root = QWidget()
        layout = QVBoxLayout(root)
        view = kit.Table(fill=0, align=align or {1: 'right'}, settings=memory_settings('frame'))
        model = QStandardItemModel(rows, 2)
        for row in range(rows):
            model.setItem(row, 0, QStandardItem(f'Datei {row} mit einem recht langen Namen für die Kürzung'))
            model.setItem(row, 1, QStandardItem(str(row)))
        view.setModel(model)
        layout.addWidget(view)
        root.resize(420, 200)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        return root, view, model

    def test_paint_event_resets_frame_values(self):
        _, view, _ = self.table()
        delegate = view.itemDelegate()
        self.assertIsInstance(delegate, KitDelegate)
        view.viewport().repaint()
        frame = delegate._frame
        self.assertIsNotNone(frame)
        view.viewport().repaint()
        self.assertIsNot(delegate._frame, frame)

    def test_theme_switch_paints_new_card_color(self):
        root, view, _ = self.table()
        kit.set_theme(root, 'light')
        settle()
        view.viewport().repaint()
        light = QColor(tokens.palette(view).card)
        self.assertEqual(delegate_card(view), light.name())
        kit.set_theme(root, 'dark')
        settle()
        view.viewport().repaint()
        self.assertEqual(delegate_card(view), QColor(tokens.DARK.card).name())
        image = view.viewport().grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        rect = view.visualRect(view.model().index(1, 1))
        self.assertEqual(QColor(image.pixel(rect.left() + 2, rect.center().y())).name(), QColor(tokens.DARK.card).name())

    def test_elided_text_follows_width(self):
        _, view, _ = self.table()
        delegate = view.itemDelegate()
        metrics = view.fontMetrics()
        text = 'Rechnung über die Lieferung vom Januar mit vielen weiteren Angaben'
        narrow = delegate.elided(metrics, view.font(), text, Qt.TextElideMode.ElideRight, 80)
        wide = delegate.elided(metrics, view.font(), text, Qt.TextElideMode.ElideRight, 2000)
        self.assertEqual(narrow, metrics.elidedText(text, Qt.TextElideMode.ElideRight, 80))
        self.assertEqual(wide, text)
        self.assertIs(delegate.elided(metrics, view.font(), text, Qt.TextElideMode.ElideRight, 80), narrow)

    def test_alignment_from_column_unless_model_sets_one(self):
        _, view, model = self.table()
        delegate = view.itemDelegate()
        from PySide6.QtWidgets import QStyleOptionViewItem
        option = QStyleOptionViewItem()
        delegate.initStyleOption(option, model.index(0, 1))
        self.assertEqual(option.displayAlignment, ALIGN['right'])
        model.item(0, 1).setData(int(ALIGN['center'].value), Qt.ItemDataRole.TextAlignmentRole)
        option = QStyleOptionViewItem()
        delegate.initStyleOption(option, model.index(0, 1))
        self.assertEqual(option.displayAlignment.value, ALIGN['center'].value)

    def test_focus_state_removed(self):
        _, view, model = self.table()
        from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
        option = QStyleOptionViewItem()
        option.state = QStyle.StateFlag.State_HasFocus | QStyle.StateFlag.State_Enabled
        view.itemDelegate().initStyleOption(option, model.index(0, 0))
        self.assertFalse(option.state.value & QStyle.StateFlag.State_HasFocus.value)
        self.assertTrue(option.state.value & QStyle.StateFlag.State_Enabled.value)


class UnchangedTextTests(unittest.TestCase):
    """Testlauf 0500b: gleiche Zusammenfassung nach jeder Seite löst nichts aus."""

    def test_section_summary_unchanged_is_skipped(self):
        section = kit.Section('Photos', collapsible=True, expanded=False, summary='keine Fotos in den Treffern')
        self.addCleanup(section.deleteLater)
        calls = []
        original = section.summary_label.setText
        section.summary_label.setText = lambda text: (calls.append(text), original(text))
        section.set_summary('keine Fotos in den Treffern')
        self.assertEqual(calls, [])
        section.set_summary('3 Fotos')
        self.assertEqual(calls, ['3 Fotos'])
        self.assertEqual(section.summary_label.text(), '3 Fotos')

    def test_elided_label_same_text_sends_no_tooltip_change(self):
        from PySide6.QtCore import QEvent, QObject
        label = kit.ElidedLabel('Wörterbuch geladen')
        self.addCleanup(label.deleteLater)
        events = []

        class Spy(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.ToolTipChange:
                    events.append(event.type())
                return False

        spy = Spy()
        label.installEventFilter(spy)
        label.setText('Wörterbuch geladen')
        self.assertEqual(events, [])
        label.setText('Wörterbuch fehlt')
        self.assertEqual(len(events), 1)
        self.assertEqual(label.toolTip(), 'Wörterbuch fehlt')


class StartScreenCounterTests(unittest.TestCase):
    """Q-c: Der Zähler des Startbilds hat Platz für den längsten Text."""

    def test_counter_reserves_width_for_long_text(self):
        screen = kit.StartScreen('Synology Document Search', 'Version 0.44.0', steps=4, hint='Hinweis')
        self.addCleanup(screen.deleteLater)
        screen.show()
        settle()
        before = screen.status.width()
        screen.counter.setText('Schritt 4 von 4 · 120 s')
        settle()
        counter = screen.counter
        self.assertGreaterEqual(counter.width(), counter.fontMetrics().horizontalAdvance(counter.text()))
        self.assertLessEqual(counter.geometry().right(), screen.width())
        self.assertEqual(screen.status.width(), before)


class IconCacheTests(unittest.TestCase):
    """Teil Z: Symbole je Name, Größe und Farben einmal gezeichnet; Kopie schützt den Speicher."""

    def test_same_icon_reused_and_copy_is_independent(self):
        from PySide6.QtGui import QIcon, QPixmap
        from document_search.ui.kit import icons
        first = icons.icon('chevron-right')
        second = icons.icon('chevron-right')
        self.assertEqual(first.cacheKey(), second.cacheKey())
        first.addPixmap(QPixmap(4, 4), QIcon.Mode.Selected)
        self.assertNotEqual(first.cacheKey(), icons.icon('chevron-right').cacheKey())

    def test_theme_change_draws_new_colors(self):
        from document_search.ui.kit import icons
        root = QWidget()
        self.addCleanup(root.deleteLater)
        kit.set_theme(root, 'light')
        light = icons.icon('chevron-right', root).pixmap(16, 16).toImage()
        kit.set_theme(root, 'dark')
        dark = icons.icon('chevron-right', root).pixmap(16, 16).toImage()
        self.assertNotEqual(light, dark)


class TextViewLinesTests(unittest.TestCase):
    """Z2 (Entwurf 0550): Ausschnitt so hoch wie der Text, höchstens vier Zeilen, dann Rollbalken."""

    def view(self, text):
        root = QWidget()
        self.addCleanup(root.deleteLater)
        layout = QVBoxLayout(root)
        view = kit.TextView(text, root, max_lines=4)
        layout.addWidget(view)
        root.resize(300, 400)
        root.show()
        settle()
        return view

    def test_short_text_one_line_long_text_four_lines(self):
        line = self.view('kurz').fontMetrics().lineSpacing()
        short = self.view('kurz').height()
        long = self.view(' '.join(['Rechnung'] * 400))
        self.assertLess(short, 2 * line + 20)
        self.assertGreaterEqual(long.height(), 4 * line)
        self.assertLess(long.height(), 5 * line + 20)
        self.assertGreater(long.verticalScrollBar().maximum(), 0)

    def test_height_follows_new_text(self):
        view = self.view(' '.join(['Rechnung'] * 400))
        tall = view.height()
        view.setHtml('<b>Rech-nung</b>')
        settle()
        self.assertLess(view.height(), tall)

    def test_without_max_lines_unchanged_and_invalid_rejected(self):
        self.assertIsNone(kit.TextView('x').max_lines)
        with self.assertRaises(ValueError):
            kit.TextView('x', max_lines=0)


class FundstelleKitTests(unittest.TestCase):
    """Z2-Lücken (Runde Z2): Marke kürzt lange Texte, Fußzeile mit Hinweis in Warnfarbe."""

    def test_badge_elides_long_text_and_keeps_tooltip(self):
        section = kit.Section('Fundstelle', collapsible=True)
        self.addCleanup(section.deleteLater)
        long = 'Suche: ' + 'Kostenvoranschlag' * 4
        section.set_badge(long)
        self.assertTrue(section.badge.label.text().endswith('…'))
        self.assertLess(len(section.badge.label.text()), len(long))
        self.assertEqual(section.badge.toolTip(), long)
        section.set_badge('aus dem NAS-Index')
        self.assertEqual(section.badge.label.text(), 'aus dem NAS-Index')

    def test_footer_warning_in_warning_tone(self):
        section = kit.Section('Fundstelle')
        self.addCleanup(section.deleteLater)
        footer = section.set_footer([kit.Button('Zurück'), kit.Button('Weiter')],
                                    note='Gefunden als „Rech-nung“', warning='Stelle nur im NAS-Index gefunden')
        self.assertEqual(footer.warning.tone, 'warning')
        self.assertEqual(footer.note.tone, 'muted')
        self.assertFalse(footer.warning.isHidden())
        footer.set_warning('')
        self.assertTrue(footer.warning.isHidden())
        row = kit.ButtonRow([kit.Button('x')])
        self.addCleanup(row.deleteLater)
        self.assertTrue(row.warning.isHidden())

    def test_check_group_vertical(self):
        group = kit.CheckGroup([kit.CheckBox('im Dateinamen'), kit.CheckBox('im Inhalt')], vertical=True)
        self.addCleanup(group.deleteLater)
        group.show()
        settle()
        first, second = group.boxes
        self.assertEqual(first.x(), second.x())
        self.assertGreater(second.y(), first.y())
        flat = kit.CheckGroup([kit.CheckBox('a'), kit.CheckBox('b')])
        self.addCleanup(flat.deleteLater)
        flat.show()
        settle()
        self.assertEqual(flat.boxes[0].y(), flat.boxes[1].y())

class LadenKitTests(unittest.TestCase):
    """Lücken aus Runde L: gedämpfter Zustandstext, Tausendertrennzeichen."""

    def setUp(self):
        from PySide6.QtCore import QLocale
        self.addCleanup(QLocale.setDefault, QLocale())
        QLocale.setDefault(QLocale(QLocale.Language.German, QLocale.Country.Germany))

    def test_elided_label_tone(self):
        label = kit.ElidedLabel('1.000 von 2.853 geladen', tone='muted')
        self.addCleanup(label.deleteLater)
        self.assertEqual(label.tone, 'muted')
        self.assertIn('color:', label.styleSheet())
        label.set_tone(None)
        self.assertEqual(label.styleSheet(), '')
        plain = kit.ElidedLabel('x')
        self.addCleanup(plain.deleteLater)
        self.assertIsNone(plain.tone)
        with self.assertRaises(ValueError):
            kit.ElidedLabel('x', tone='laut')

    def test_number_fields_group_thousands(self):
        field = kit.NumberField(0, 1_000_000, 10000, grouped=True)
        port = kit.NumberField(0, 65535, 5001)
        limit = kit.LimitField(16384, maximum=100000)
        for widget in (field, port, limit):
            self.addCleanup(widget.deleteLater)
        self.assertEqual(field.text(), '10.000')
        self.assertEqual(port.text(), '5001')
        self.assertEqual(limit.text(), '16.384 MB')
        self.assertEqual(limit.valueFromText('20.000 MB'), 20000)
        self.assertEqual(limit.valueFromText('512'), 512)
        limit.lineEdit().setText('2.048 MB')
        limit.interpretText()
        self.assertEqual(limit.limit(), 2048)

    def test_check_group_vertical_keeps_distance_in_form(self):
        from document_search.ui.kit import tokens
        form = kit.Form()
        self.addCleanup(form.deleteLater)
        form.add_row('Oben', kit.CheckBox('eins'))
        group = kit.CheckGroup([kit.CheckBox('im Dateinamen'), kit.CheckBox('im Inhalt')], vertical=True)
        form.add_row('Schreibweisen', group)
        form.resize(600, 300)
        form.show()
        settle()
        divider = form.rows[1].divider
        first = group.boxes[0]
        first_top = first.mapTo(form, first.rect().topLeft()).y()
        self.assertGreaterEqual(first_top - (divider.y() + divider.height()), (tokens.HEIGHT_CONTROL + tokens.SPACE_S - first.sizeHint().height()) // 2)
        label = form.rows[1].label
        self.assertLessEqual(abs(label.mapTo(form, label.rect().center()).y() - first.mapTo(form, first.rect().center()).y()), 6)


def delegate_card(view):
    return view.itemDelegate()._frame[0]['card'].name()


if __name__ == '__main__':
    unittest.main()


class WordLineReuseTests(unittest.TestCase):
    """Runde A (7b, 0480 Schritt 18): ``WordLine.set_words`` verwendet vorhandene Wörter wieder."""

    WORDS = ('qy', 'zor', 'reifn', 'rechung', 'beleg', 'konto', 'steuer', 'urlaub', 'quittung', 'vertrag')

    def line(self):
        root = QWidget()
        layout = QVBoxLayout(root)
        line = kit.WordLine()
        layout.addWidget(line)
        root.resize(700, 120)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        return line

    def items(self, words=WORDS, kind='plain', **extra):
        return [dict(text=word, key=f'w:{index}', kind=kind, tooltip=word, **extra) for index, word in enumerate(words)]

    def test_same_words_create_no_new_fields(self):
        line = self.line()
        line.set_words(self.items())
        before = list(line.links())
        dots = list(line._dots)
        line.set_words(self.items())
        self.assertEqual([id(link) for link in line.links()], [id(link) for link in before])
        self.assertEqual([id(dot) for dot in line._dots], [id(dot) for dot in dots])
        self.assertEqual(len(line.findChildren(kit.ChoiceLink)), len(self.WORDS))

    def test_changed_words_show_text_kind_and_extra(self):
        line = self.line()
        line.set_words(self.items())
        first = line.links()[0]
        menu = object()
        first.set_menu(menu)
        items = self.items(('qy', 'zor', 'Reifen'))
        items[1].update(kind='typo', tooltip='Tippfehler')
        items[2].update(kind='choice', extra='+1', key='w:neu')
        line.set_words(items)
        settle()
        links = line.links()
        self.assertIs(links[0], first)
        self.assertIs(first.menu, menu, 'Das Menü bleibt; wer ``menu_requested`` bedient, ersetzt es beim Öffnen.')
        self.assertEqual([link.text_value() for link in links], ['qy', 'zor', 'Reifen'])
        self.assertEqual([link.kind for link in links], ['plain', 'typo', 'choice'])
        self.assertEqual(links[1].toolTip(), 'Tippfehler')
        self.assertIn('+1', links[2].text())
        self.assertIs(line.link('w:neu'), links[2])
        self.assertEqual(len(line._dots), 2)
        self.assertTrue(all(link.isVisible() for link in links))
        fresh = kit.WordLine()
        self.addCleanup(fresh.deleteLater)
        fresh.set_words(items)
        self.assertEqual([link.text() for link in links], [link.text() for link in fresh.links()],
                         'Wiederverwendet sieht ein Wort aus wie neu angelegt.')
        keys = []
        line.menu_requested.connect(keys.append)
        links[2].open_menu()
        self.assertEqual(keys, ['w:neu'], 'Das Signal nennt den Schlüssel des neuen Worts.')
        line.set_words([])
        settle()
        self.assertEqual(line.links(), [])
        self.assertEqual(line._dots, [])

    def test_time_for_ten_words(self):
        from time import perf_counter

        line = self.line()
        changed = [self.items(), self.items(tuple(word.upper() for word in self.WORDS)), self.items(kind='choice')]
        line.set_words(changed[0])
        started = perf_counter()
        for round_ in range(30):
            line.set_words(changed[round_ % 3])
        reused = (perf_counter() - started) / 30 * 1000
        started = perf_counter()
        for _ in range(30):
            line.set_words(self.items())
        same = (perf_counter() - started) / 30 * 1000
        print(f'\nWordLine.set_words, 10 Wörter: geändert {reused:.2f} ms, gleich {same:.3f} ms')
        self.assertLess(same, reused)
        self.assertLess(reused, 50)
