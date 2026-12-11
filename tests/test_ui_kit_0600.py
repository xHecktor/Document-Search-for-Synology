"""Baukasten, Auftrag 44 Nacharbeit nach der Sichtprüfung (Entwurf 0500d).

SearchField: schwebendes Kästchen am Cursor (Hinweis und Liste der Funktionsnamen) ohne Layoutänderung,
Markierungsart ``function``. WordLine: ``kind='function'``, Meldungen ``notice``/``error`` in der Zeile,
gekürzter Umfang mit sichtbarem „…“.
"""
import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from document_search.ui import kit
from document_search.ui.kit import tokens


def setUpModule():
    global app
    app = QApplication.instance() or QApplication([])


def settle():
    for _ in range(5):
        app.processEvents()


class Window:
    """Fenster mit Suchfeld und einer Zeile darunter, damit Überdecken und Layout messbar sind."""

    def __init__(self, test, text=''):
        self.root = QWidget()
        layout = QVBoxLayout(self.root)
        self.field = kit.SearchField(text)
        self.below = kit.Hint('Zeile unter dem Feld', wrap=False)
        layout.addWidget(self.field)
        layout.addWidget(self.below)
        layout.addStretch(1)
        self.root.resize(560, 260)
        self.root.show()
        self.root.activateWindow()
        self.field.setFocus()
        settle()
        test.addCleanup(self.root.deleteLater)

    def geometry(self):
        return self.field.geometry(), self.below.geometry(), self.root.size()


class FunctionHighlightTests(unittest.TestCase):
    def test_function_names_bold_and_warning_coloured_without_side_effects(self):
        window = Window(self, 'Strom ODER(Rechnung; Abrechnung)')
        field = window.field
        field.setSelection(0, 5)
        events = []
        field.textChanged.connect(events.append)
        field.textEdited.connect(events.append)
        field.set_highlights('function', [(6, 10)])
        settle()
        self.assertEqual(field.highlights('function'), [(6, 10)])
        self.assertEqual(field.selectedText(), 'Strom', 'Auswahl bleibt')
        self.assertEqual(events, [], 'kein Signal')
        self.assertFalse(field.isUndoAvailable(), 'nichts in der Rückgängig-Liste')
        image = field.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        warning = QColor(tokens.palette(field).warning)
        start, end = int(field.text_x(6)), int(field.text_x(10))
        found = any(abs(QColor(image.pixel(x, y)).red() - warning.red()) < 30
                    and abs(QColor(image.pixel(x, y)).green() - warning.green()) < 30
                    and abs(QColor(image.pixel(x, y)).blue() - warning.blue()) < 40
                    for x in range(start, end) for y in range(image.height()))
        self.assertTrue(found, 'Funktionsname in Warnfarbe gezeichnet')

    def test_text_x_counts_bold_width(self):
        window = Window(self, 'ODER(a; b)')
        field = window.field
        field.setCursorPosition(0)
        plain_after = field.text_x(5) - field.text_x(0)
        field.set_highlights('function', [(0, 4)])
        settle()
        bold = QFont(field.font())
        bold.setWeight(QFont.Weight.DemiBold)
        expected = QFontMetricsF(bold, field).horizontalAdvance('ODER') + \
            QFontMetricsF(field.font(), field).horizontalAdvance('(')
        self.assertAlmostEqual(field.text_x(5) - field.text_x(0), expected, delta=1.0)
        # Ob fett breiter ist, hängt von der Schrift ab (Windows-CI 10.12.: Segoe UI gleich breit, 41 px).
        if QFontMetricsF(bold, field).horizontalAdvance('ODER') > QFontMetricsF(field.font(), field).horizontalAdvance('ODER') + 0.5:
            self.assertGreater(field.text_x(5) - field.text_x(0), plain_after)
        field.setCursorPosition(10)
        settle()
        self.assertAlmostEqual(field.cursorRect().center().x(), field.text_x(10), delta=2.0,
                               msg='Cursor und berechnete Stelle stimmen mit fetter Schrift überein')

    def test_function_mark_dropped_when_text_changes_there(self):
        window = Window(self, 'ODER(a; b)')
        field = window.field
        field.set_highlights('function', [(0, 4)])
        field.setText('UND(a; b)')
        self.assertEqual(field.highlights('function'), [])
        field.set_highlights('function', [(0, 3)])
        self.assertEqual(field.highlights('function'), [(0, 3)])
        field.set_highlights('function', [])
        self.assertEqual(field.highlights('function'), [])


class PopupTests(unittest.TestCase):
    def test_hint_floats_below_cursor_without_layout_change(self):
        window = Window(self, 'ODER(Rechnung; ')
        field = window.field
        field.setCursorPosition(len(field.text()))
        before = window.geometry()
        field.set_hint('ODER(Wort1; <b>[Wort2]</b>; …)')
        settle()
        state = field.popup_state()
        self.assertTrue(state['sichtbar'])
        self.assertEqual(state['hinweis'], 'ODER(Wort1; [Wort2]; …)')
        self.assertEqual(state['liste'], [])
        self.assertEqual(window.geometry(), before, 'Feld, Zeile darunter und Fenster unverändert')
        popup = field.popup()
        self.assertIs(popup.parentWidget(), window.root, 'Kind des Fensters, nicht im Layout')
        self.assertEqual(window.root.layout().indexOf(popup), -1)
        lage = state['lage']
        self.assertGreaterEqual(lage['y'], field.geometry().bottom(), 'unter dem Feld')
        self.assertTrue(popup.geometry().intersects(window.below.geometry()), 'überdeckt den Inhalt darunter')
        cursor_x = field.mapTo(window.root, QPoint(int(field.text_x(len(field.text()))), 0)).x()
        self.assertAlmostEqual(lage['x'] + popup.PAD_X, cursor_x, delta=2, msg='Text beginnt am Cursor')
        field.set_hint('')
        settle()
        self.assertFalse(field.popup_state()['sichtbar'])
        self.assertEqual(window.geometry(), before)

    def test_hint_anchor_overrides_cursor(self):
        window = Window(self, 'Strom ODER(Rechnung; ')
        field = window.field
        field.set_hint('ODER(Wort1; <b>[Wort2]</b>; …)', anchor=6)
        settle()
        anchor_x = field.mapTo(window.root, QPoint(int(field.text_x(6)), 0)).x()
        self.assertAlmostEqual(field.popup_state()['lage']['x'] + field.popup().PAD_X, anchor_x, delta=2)

    def test_completion_keyboard_up_down_enter(self):
        window = Window(self, 'Strom O')
        field = window.field
        field.setCursorPosition(7)
        chosen = []
        returned = []
        field.completion_chosen.connect(chosen.append)
        field.returnPressed.connect(lambda: returned.append(True))
        field.set_completions(['ODER', 'ODER2'], 6, 7, suffix='(')
        settle()
        state = field.popup_state()
        self.assertEqual(state['liste'], ['ODER', 'ODER2'])
        self.assertEqual(state['gewaehlt'], 'ODER')
        QTest.keyClick(field, Qt.Key.Key_Down)
        self.assertEqual(field.current_completion(), 'ODER2')
        QTest.keyClick(field, Qt.Key.Key_Down)
        self.assertEqual(field.current_completion(), 'ODER', 'läuft rund')
        QTest.keyClick(field, Qt.Key.Key_Up)
        self.assertEqual(field.current_completion(), 'ODER2')
        QTest.keyClick(field, Qt.Key.Key_Up)
        QTest.keyClick(field, Qt.Key.Key_Return)
        settle()
        self.assertEqual(field.text(), 'Strom ODER(')
        self.assertEqual(field.cursorPosition(), 11)
        self.assertEqual(chosen, ['ODER'])
        self.assertEqual(returned, [], 'Enter wählt nur, sucht nicht')
        self.assertEqual(field.completions(), [])
        self.assertFalse(field.popup_state()['sichtbar'])
        field.undo()
        self.assertEqual(field.text(), 'Strom O', 'Strg+Z nimmt das Einsetzen zurück')

    def test_tab_accepts_and_keeps_focus(self):
        window = Window(self, 'N')
        other = kit.TextField()
        window.root.layout().addWidget(other)
        settle()
        field = window.field
        field.setFocus()
        field.setCursorPosition(1)
        field.set_completions(['NICHT'], 0, 1, suffix='(')
        settle()
        QTest.keyClick(field, Qt.Key.Key_Tab)
        settle()
        self.assertEqual(field.text(), 'NICHT(')
        self.assertTrue(field.hasFocus() or not window.root.isActiveWindow(), 'Tab springt nicht weiter')

    def test_escape_closes_until_text_changes_and_wins_over_shortcut(self):
        window = Window(self, 'U')
        field = window.field
        fired = []
        shortcut = QShortcut(Qt.Key.Key_Escape, window.root)
        shortcut.activated.connect(lambda: fired.append(True))
        field.setCursorPosition(1)
        field.set_completions(['UND'], 0, 1, suffix='(')
        settle()
        QTest.keyClick(field, Qt.Key.Key_Escape)
        settle()
        self.assertFalse(field.popup_state()['sichtbar'])
        self.assertEqual(fired, [], 'Esc gehört dem Kästchen')
        field.set_completions(['UND'], 0, 1, suffix='(')
        settle()
        self.assertFalse(field.popup_state()['sichtbar'], 'bleibt zu bis zur nächsten Änderung')
        QTest.keyClicks(field, 'N')
        field.set_completions(['UND'], 0, 2, suffix='(')
        settle()
        self.assertTrue(field.popup_state()['sichtbar'])
        QTest.keyClick(field, Qt.Key.Key_Escape)
        QTest.keyClick(field, Qt.Key.Key_Escape)
        settle()
        self.assertEqual(fired, [True], 'bei geschlossenem Kästchen wirkt Esc wie sonst')

    def test_popup_keys_win_over_subclass_key_handling(self):
        class Field(kit.SearchField):
            def __init__(self, text):
                super().__init__(text)
                self.own = []

            def keyPressEvent(self, event):
                if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Escape, Qt.Key.Key_Return):
                    self.own.append(event.key())
                    event.accept()
                    return
                super().keyPressEvent(event)

        root = QWidget()
        layout = QVBoxLayout(root)
        field = Field('O')
        layout.addWidget(field)
        root.resize(400, 200)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        field.setCursorPosition(1)
        field.set_completions(['ODER', 'ODER2'], 0, 1, suffix='(')
        settle()
        QTest.keyClick(field, Qt.Key.Key_Down)
        self.assertEqual(field.current_completion(), 'ODER2')
        QTest.keyClick(field, Qt.Key.Key_Return)
        self.assertEqual(field.text(), 'ODER2(')
        self.assertEqual(field.own, [], 'Pfeil und Enter gehören dem Kästchen')
        QTest.keyClick(field, Qt.Key.Key_Down)
        self.assertEqual(field.own, [Qt.Key.Key_Down], 'ohne Kästchen wie bisher')

    def test_return_without_list_passes_through(self):
        window = Window(self, 'ODER(')
        field = window.field
        returned = []
        field.returnPressed.connect(lambda: returned.append(True))
        field.set_hint('ODER(<b>Wort1</b>; [Wort2]; …)')
        settle()
        QTest.keyClick(field, Qt.Key.Key_Return)
        self.assertEqual(returned, [True])

    def test_stale_list_dropped_when_word_changes(self):
        window = Window(self, 'OD')
        field = window.field
        field.setCursorPosition(2)
        field.set_completions(['ODER'], 0, 2, suffix='(')
        QTest.keyClicks(field, 'x')
        settle()
        self.assertEqual(field.completions(), [], 'Wort hat sich geändert, die App liefert neu')

    def test_hint_and_list_together_and_click(self):
        window = Window(self, 'ODER(N')
        field = window.field
        field.setCursorPosition(6)
        field.set_hint('ODER(<b>Wort1</b>; [Wort2]; …)', anchor=0)
        field.set_completions(['NICHT'], 5, 6, suffix='(')
        settle()
        state = field.popup_state()
        self.assertEqual(state['hinweis'], 'ODER(Wort1; [Wort2]; …)')
        self.assertEqual(state['liste'], ['NICHT'])
        popup = field.popup()
        row_y = popup._rows_top() + popup.row_height() // 2
        QTest.mouseClick(popup, Qt.MouseButton.LeftButton, pos=QPoint(popup.PAD_X + 2, row_y))
        settle()
        self.assertEqual(field.text(), 'ODER(NICHT(')

    def test_focus_out_hides_and_focus_in_shows_again(self):
        window = Window(self, 'ODER(')
        other = kit.TextField()
        window.root.layout().addWidget(other)
        field = window.field
        field.set_hint('ODER(<b>Wort1</b>; [Wort2]; …)')
        settle()
        self.assertTrue(field.popup_state()['sichtbar'])
        app.sendEvent(field, _focus_event(False))
        settle()
        self.assertFalse(field.popup_state()['sichtbar'])
        app.sendEvent(field, _focus_event(True))
        settle()
        self.assertTrue(field.popup_state()['sichtbar'])

    def test_popup_follows_theme(self):
        window = Window(self, 'ODER(')
        field = window.field
        kit.set_theme(window.root, 'dark')
        field.set_hint('ODER(<b>Wort1</b>)')
        settle()
        image = field.popup().grab().toImage()
        centre = QColor(image.pixel(image.width() - 3, image.height() // 2))
        self.assertEqual(centre.name(), tokens.DARK.card)
        kit.set_theme(window.root, None)

    def test_popup_only_with_focus_unless_switched_off(self):
        window = Window(self, 'ODER(')
        other = kit.TextField()
        window.root.layout().addWidget(other)
        settle()
        field = window.field
        other.setFocus()
        settle()
        if field.hasFocus():
            self.skipTest('Fokuswechsel auf dieser Plattform nicht verfügbar')
        field.set_hint('ODER(<b>Wort1</b>)')
        settle()
        self.assertFalse(field.popup_state()['sichtbar'], 'ohne Fokus kein Kästchen')
        field.popup_needs_focus = False
        field.refresh_popup()
        settle()
        self.assertTrue(field.popup_state()['sichtbar'])

    def test_hint_text_follows_field_theme_not_window(self):
        """Galerie auf Windows (10.12.): dunkler Teilbaum in hellem Fenster, Text war unsichtbar."""
        root = QWidget()
        layout = QVBoxLayout(root)
        panel = QWidget()
        inner = QVBoxLayout(panel)
        field = kit.SearchField('ODER(')
        field.popup_needs_focus = False
        inner.addWidget(field)
        layout.addWidget(panel)
        kit.set_theme(panel, 'dark')
        root.resize(400, 200)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        field.set_hint('ODER(<b>Wort1</b>)')
        settle()
        popup = field.popup()
        self.assertIs(popup.parentWidget(), root)
        self.assertIn(f'color:{tokens.DARK.text};', popup.label.styleSheet())
        kit.set_theme(panel, 'light')
        settle()
        self.assertIn(f'color:{tokens.LIGHT.text};', popup.label.styleSheet())
        kit.set_theme(panel, None)

    def test_popup_follows_when_an_ancestor_moves(self):
        """Galerie auf Windows (10.12.): nach dem Maximieren blieb das Kästchen stehen."""
        root = QWidget()
        root.resize(600, 400)
        panel = QWidget(root)
        panel.setGeometry(0, 0, 400, 100)
        field = kit.SearchField('Strom N', panel)
        field.setGeometry(10, 10, 300, 28)
        field.popup_needs_focus = False
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        field.setCursorPosition(7)
        field.set_completions(['NICHT'], 6, 7, suffix='(')
        settle()
        before = field.popup_state()['lage']
        panel.move(150, 120)
        settle()
        after = field.popup_state()['lage']
        self.assertEqual((after['x'] - before['x'], after['y'] - before['y']), (150, 120))
        field.set_completions([])
        settle()
        self.assertEqual(field._watched, (), 'ohne Kästchen keine Beobachtung')

    def test_popup_follows_scrolling(self):
        from PySide6.QtWidgets import QScrollArea
        area = QScrollArea()
        area.setWidgetResizable(True)
        content = QWidget()
        column = QVBoxLayout(content)
        column.addSpacing(300)
        field = kit.SearchField('ODER(')
        field.popup_needs_focus = False
        column.addWidget(field)
        column.addSpacing(600)
        area.setWidget(content)
        area.resize(400, 400)
        area.show()
        settle()
        self.addCleanup(area.deleteLater)
        field.set_hint('ODER(<b>Wort1</b>)')
        settle()
        before = field.popup_state()['lage']['y']
        area.verticalScrollBar().setValue(100)
        settle()
        self.assertEqual(before - field.popup_state()['lage']['y'], 100)
        area.verticalScrollBar().setValue(600)
        settle()
        self.assertFalse(field.popup_state()['sichtbar'], 'Feld weggescrollt: kein Kästchen über fremden Bereichen')
        area.verticalScrollBar().setValue(100)
        settle()
        self.assertTrue(field.popup_state()['sichtbar'], 'zurückgescrollt: wieder da')

    def test_standalone_field_uses_frameless_window(self):
        field = kit.SearchField('ODER(')
        field.popup_needs_focus = False
        field.resize(300, 28)
        field.show()
        settle()
        self.addCleanup(field.deleteLater)
        field.set_hint('ODER(<b>Wort1</b>)')
        settle()
        popup = field.popup()
        self.assertTrue(popup.isWindow())
        self.assertTrue(popup.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(field.popup_state()['sichtbar'])


def _focus_event(inside):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QFocusEvent
    return QFocusEvent(QEvent.Type.FocusIn if inside else QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason)


class WordLineFunctionAndMessageTests(unittest.TestCase):
    @staticmethod
    def syntax(text):
        return {'text': text, 'kind': 'syntax'}

    @staticmethod
    def word(text):
        return {'text': text, 'key': f'w:{text}', 'kind': 'plain'}

    def line(self, width=420, **options):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        line = kit.WordLine(parent=root, separator=None, **options)
        layout.addWidget(line)
        root.resize(width, 200)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        return line

    def test_function_bold_tight_and_reported(self):
        line = self.line()
        line.set_words([{'text': 'ODER', 'kind': 'function'}, self.syntax('('), self.word('Rechnung'),
                        self.syntax(';'), self.word('Abrechnung'), self.syntax(')')])
        settle()
        function, opening = line._functions[0], line._syntax[0]
        self.assertEqual(opening.x(), function.x() + function.width(), '„(“ ohne Abstand am Namen')
        self.assertEqual(line.links()[0].x(), opening.x() + opening.width())
        self.assertIn(f'font-weight:{tokens.WEIGHT_BOLD}', function.text())
        self.assertEqual([item['kind'] for item in line.visible_items()][:2], ['function', 'syntax'])
        self.assertEqual(line.full_text(), 'ODER(Rechnung; Abrechnung)')
        self.assertEqual(line.links()[0].key, 'w:Rechnung', 'Wörter bleiben anklickbar')

    def test_function_with_bracket_in_text(self):
        line = self.line()
        line.set_words([{'text': 'NICHT(', 'kind': 'function'}, self.word('Entwurf'), self.syntax(')')])
        settle()
        function = line._functions[0]
        self.assertEqual(line.links()[0].x(), function.x() + function.width())
        self.assertEqual(line.full_text(), 'NICHT(Entwurf)')
        self.assertEqual(line.visible_items()[0], {'text': 'NICHT(', 'kind': 'function'})

    def test_no_automatic_dot_next_to_function_or_message(self):
        line = kit.WordLine()
        line.set_words([self.word('a'), {'text': 'ODER', 'kind': 'function'}, self.syntax('('), self.word('b'),
                        self.syntax(')'), {'text': 'Klammer ergänzt', 'kind': 'notice'}])
        self.assertEqual(line._dots, [])
        line.deleteLater()

    def test_notice_green_error_red(self):
        line = self.line()
        line.set_words([{'text': 'ODER', 'kind': 'function'}, self.syntax('('), self.word('Rechnung'),
                        self.syntax(';'), self.word('Angebot'), self.syntax(')'),
                        {'text': 'Klammer ergänzt', 'kind': 'notice'}])
        settle()
        notice = line._messages[0]
        self.assertTrue(notice.isVisible())
        self.assertEqual(notice.tone, 'ready')
        self.assertIn(f'color:{tokens.palette(notice).ready};', notice.styleSheet())
        closing = line._syntax[-1]
        self.assertEqual(notice.x(), closing.x() + closing.width() + tokens.SPACE_M)
        self.assertEqual(line.visible_items()[-1], {'text': 'Klammer ergänzt', 'kind': 'notice'})
        line.set_words([{'text': 'NICHT erwartet ein Argument.', 'kind': 'error'}])
        settle()
        error = line._messages[0]
        self.assertEqual(error.tone, 'error')
        self.assertIn(f'color:{tokens.palette(error).error};', error.styleSheet())
        self.assertEqual(line.links(), [])
        self.assertEqual(line.visible_items(), [{'text': 'NICHT erwartet ein Argument.', 'kind': 'error'}])
        self.assertFalse(line.empty.isVisible())

    def test_long_message_elided_in_one_row(self):
        line = self.line(width=260)
        text = 'NICHT erwartet ein Argument. Für „weder noch“: NICHT(ODER(…; …)) und noch mehr Text dazu'
        line.set_words([{'text': text, 'kind': 'error'}])
        settle()
        error = line._messages[0]
        self.assertLessEqual(error.geometry().right(), line.width())
        self.assertTrue(error.is_elided())
        self.assertTrue(error.shown_text().endswith('…'))
        self.assertEqual(error.toolTip(), text)

    def test_trailing_notice_stays_visible_after_elided_formula(self):
        line = self.line(width=300, max_lines=2)
        items = [{'text': 'ODER', 'kind': 'function'}, self.syntax('(')]
        for index in range(16):
            if index:
                items.append(self.syntax(';'))
            items.append(self.word(f'beleg{index}'))
        items += [self.syntax(')'), {'text': 'Klammer ergänzt', 'kind': 'notice'}]
        line.set_words(items)
        settle()
        self.assertTrue(line.elided())
        notice = line._messages[0]
        self.assertTrue(notice.isVisible(), 'Meldung bleibt hinter dem „…“ sichtbar')
        self.assertGreater(notice.x(), line.more.x())
        self.assertEqual(notice.y() // line._line, 1)
        self.assertLessEqual(notice.geometry().right(), line.width())
        self.assertIn('Klammer ergänzt', line.toolTip())


class ScopeEllipsisTests(unittest.TestCase):
    def test_scope_shows_ellipsis_at_right_edge(self):
        root = QWidget()
        layout = QVBoxLayout(root)
        line = kit.WordLine(parent=root, separator=None)
        layout.addWidget(line)
        root.resize(520, 120)
        root.show()
        self.addCleanup(root.deleteLater)
        line.set_words([{'text': 'Strom', 'key': 'a'}])
        line.set_scope('nur im Namen · nur Synology Drive, Für mich freigegeben, Team-Ordner, Fotos, Archiv')
        settle()
        state = line.scope_state()
        self.assertTrue(state['sichtbar'])
        self.assertTrue(state['gekuerzt'])
        self.assertTrue(state['angezeigt'].endswith('…'))
        self.assertTrue(state['rechts_im_feld'])
        image = line.scope.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        background = QColor(image.pixel(0, 0))
        right = [x for x in range(image.width()) for y in range(image.height())
                 if QColor(image.pixel(x, y)) != background]
        self.assertTrue(right, 'Text gezeichnet')
        self.assertGreaterEqual(max(right), image.width() - QFontMetricsF(line.scope.font()).horizontalAdvance('…') - 2,
                                '„…“ reicht bis an den rechten Rand')

    def test_elision_reserve_against_wider_drawing(self):
        label = kit.ElidedLabel('x' * 40)
        label.show()
        self.addCleanup(label.deleteLater)
        advance = QFontMetricsF(label.font(), label).horizontalAdvance(label.text())
        label.resize(int(advance) + 1, 20)
        settle()
        self.assertTrue(label.is_elided(), 'knapp passender Text gilt als gekürzt (Spielraum)')
        label.resize(int(advance * 1.05) + 4, 20)
        settle()
        self.assertFalse(label.is_elided())
        self.assertEqual(label.shown_text(), label.text())


class Round3Tests(unittest.TestCase):
    """Runde 3: Bausteine, die PR #279 gemeldet hat."""

    def line(self, width=300):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        line = kit.WordLine(parent=root, separator=None, max_lines=1)
        layout.addWidget(line)
        root.resize(width, 120)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        return line

    def test_fixed_tooltip_on_line_label_scope(self):
        line = self.line(500)
        line.set_words([{'text': 'Strom', 'key': 'a'}])
        line.set_scope('nur im Dateinamen')
        line.set_tooltip('im Dateinamen · in deinen Dateien')
        settle()
        for widget in (line, line.label, line.scope):
            self.assertEqual(widget.toolTip(), 'im Dateinamen · in deinen Dateien')
        self.assertEqual(line.tooltip(), 'im Dateinamen · in deinen Dateien')
        self.assertEqual(line.scope_state()['tooltip'], 'im Dateinamen · in deinen Dateien')

    def test_fixed_tooltip_follows_elided_formula(self):
        line = self.line(200)
        line.set_words([{'text': f'wort{index}', 'key': str(index)} for index in range(12)])
        line.set_tooltip('in Name oder Inhalt')
        settle()
        self.assertTrue(line.elided())
        self.assertEqual(line.tooltip(), line.full_text() + '\nin Name oder Inhalt')
        self.assertEqual(line.more.toolTip(), line.tooltip())

    def test_without_fixed_tooltip_as_before(self):
        line = self.line(500)
        line.set_words([{'text': 'Strom', 'key': 'a'}])
        line.set_scope('in Name oder Inhalt')
        settle()
        self.assertEqual(line.toolTip(), '')
        self.assertEqual(line.label.toolTip(), '')
        line.set_tooltip('x')
        line.set_tooltip('')
        settle()
        self.assertEqual(line.toolTip(), '')

    def field(self, text):
        root = QWidget()
        layout = QVBoxLayout(root)
        field = kit.SearchField(text)
        layout.addWidget(field)
        root.show()
        settle()
        self.addCleanup(root.deleteLater)
        return field

    def test_inserted_span_moves_and_drops(self):
        field = self.field('Strom ODER(Rechnung; Begriff)')
        changes = []
        field.inserted_changed.connect(lambda: changes.append(field.inserted_spans()))
        field.mark_inserted(21, 28)
        self.assertEqual(field.inserted_spans(), [(21, 28)])
        field.setCursorPosition(0)
        QTest.keyClicks(field, 'x ')
        self.assertEqual(field.inserted_spans(), [(23, 30)], 'Änderung davor verschiebt')
        field.setCursorPosition(len(field.text()))
        QTest.keyClicks(field, ' y')
        self.assertEqual(field.inserted_spans(), [(23, 30)], 'Änderung dahinter lässt stehen')
        field.setSelection(23, 7)
        QTest.keyClicks(field, 'Angebot')
        self.assertEqual(field.inserted_spans(), [], 'Überschreiben, auch mit gleichem Wort, verwirft')
        self.assertEqual(changes[-1], [])

    def test_typing_next_to_span_drops_it(self):
        field = self.field('ODER(a; Begriff)')
        field.mark_inserted(8, 15)
        field.setCursorPosition(15)
        QTest.keyClicks(field, 'e')
        self.assertEqual(field.inserted_spans(), [])

    def test_undo_restores_text_but_not_the_mark(self):
        field = self.field('ODER(a; Begriff)')
        field.mark_inserted(8, 15)
        field.setCursorPosition(15)
        QTest.keyClicks(field, 'n')
        field.undo()
        self.assertEqual(field.text(), 'ODER(a; Begriff)')
        self.assertEqual(field.inserted_spans(), [], 'einmal verändert, bleibt die Markierung weg')
        field.mark_inserted(0, 99)
        self.assertEqual(field.inserted_spans(), [], 'Bereich außerhalb des Textes wird nicht gemerkt')
        field.mark_inserted(8, 15)
        field.clear_inserted()
        self.assertEqual(field.inserted_spans(), [])


if __name__ == '__main__':
    unittest.main()
