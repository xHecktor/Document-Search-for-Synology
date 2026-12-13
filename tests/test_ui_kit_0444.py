"""Baukasten: Section tinted/sub/badge, ChoiceLink, web_css (Vorarbeit Auftrag 42 Nachtrag 4)."""
import os
import re
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QMenu, QWidget, QVBoxLayout

from document_search.ui import kit
from document_search.ui.kit import tokens


class SectionBlockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        host = QWidget()
        layout = QVBoxLayout(host)
        block = kit.Section('Fotos', grouped=True, collapsible=True)
        sub = kit.Section('Orte', sub=True, collapsible=True)
        sub.add(kit.CheckBox('Beispielstadt'))
        block.add(sub)
        layout.addWidget(block)
        host.resize(320, 300)
        host.show()
        QApplication.processEvents()
        return host, block, sub

    def test_sub_section_indented_inside_block(self):
        host, block, sub = self.build()
        self.assertGreaterEqual(sub.mapTo(block, sub.rect().topLeft()).x(), tokens.SPACE_L)

    def test_sub_title_smaller_than_block_title(self):
        host, block, sub = self.build()
        self.assertLess(sub.title_label.font().pixelSize(), block.title_label.font().pixelSize())

    def test_badge_shows_text_and_hides_when_empty(self):
        host, _block, sub = self.build()
        sub.set_badge('Beispielstadt')
        sub.set_expanded(False)
        QApplication.processEvents()
        self.assertTrue(sub.badge.isVisible())
        self.assertEqual(sub.badge.label.text(), 'Beispielstadt')
        sub.set_badge('')
        self.assertFalse(sub.badge.isVisible())

    def test_grouped_header_flush_with_flat_sections(self):
        host = QWidget()
        layout = QVBoxLayout(host)
        flat = kit.Section('Trefferquelle', flat=True, collapsible=True)
        block = kit.Section('Fotos', grouped=True, collapsible=True)
        layout.addWidget(flat)
        layout.addWidget(block)
        host.resize(320, 300)
        host.show()
        QApplication.processEvents()
        self.assertEqual(block.toggle.mapTo(host, block.toggle.rect().topLeft()).x(),
                         flat.toggle.mapTo(host, flat.toggle.rect().topLeft()).x())
        self.assertNotIn('background:#', block.styleSheet().replace(' ', ''))

    def test_defaults_unchanged(self):
        section = kit.Section('Dateitypen', flat=True)
        self.assertFalse(section.grouped)
        self.assertFalse(section.sub)
        self.assertEqual(section.content.contentsMargins().left(), 0)


class ChoiceLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_requests_menu_and_keeps_text(self):
        menu = QMenu()
        menu.addAction('Reifen')
        link = kit.ChoiceLink('Reifen', menu=menu)
        requested = []
        link.menu_requested.connect(lambda: requested.append(True))
        link.open_menu()
        QApplication.processEvents()
        self.assertEqual(requested, [True])
        self.assertTrue(menu.isVisible())
        menu.close()
        self.assertEqual(link.text_value(), 'Reifen')
        self.assertIn('italic', link.text())

    def test_empty_menu_does_not_open(self):
        link = kit.ChoiceLink('Rechnung', menu=QMenu())
        link.open_menu()
        self.assertFalse(link.menu.isVisible())


class WebCssTests(unittest.TestCase):
    def test_contains_palette_roles_and_spacing(self):
        css = kit.web_css()
        self.assertTrue(css.startswith(':root{'))
        self.assertIn('--kit-accent:', css)
        self.assertIn('--kit-card:', css)
        self.assertIn(f'--kit-space-m:{tokens.SPACE_M}px', css)
        self.assertIn('--kit-dark:', css)



class ShadowedWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_palette_and_web_css_ignore_window_attribute(self):
        widget = QWidget()
        widget.window = object()
        self.assertTrue(tokens.palette(widget).roles())
        self.assertTrue(kit.web_css(widget).startswith(':root{'))



class CheckableSectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_partial_click_selects_all_and_full_click_clears(self):
        from PySide6.QtCore import Qt
        section = kit.Section('Personen', sub=True, collapsible=True, checkable=True)
        seen = []
        section.check_clicked.connect(seen.append)
        section.set_check_state(Qt.CheckState.PartiallyChecked)
        self.assertEqual(section.head_check.checkState(), Qt.CheckState.PartiallyChecked)
        section.head_check.click()
        self.assertEqual(seen[-1], True)
        self.assertEqual(section.head_check.checkState(), Qt.CheckState.Checked)
        section.head_check.click()
        self.assertEqual(seen[-1], False)
        self.assertEqual(section.head_check.checkState(), Qt.CheckState.Unchecked)
        section.head_check.click()
        self.assertEqual(seen[-1], True)

    def test_not_checkable_has_no_box(self):
        self.assertIsNone(kit.Section('Tags', sub=True).head_check)


class PaneHeaderDetailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_detail_elides_instead_of_cutting_digits(self):
        header = kit.PaneHeader('Trefferfilter', detail='617 von 1292')
        header.add_action(kit.Button('Zurücksetzen (1)'))
        header.resize(200, 40)
        header.show()
        QApplication.processEvents()
        self.assertIsInstance(header.detail, kit.ElidedLabel)
        self.assertTrue(header.detail.is_elided())
        self.assertEqual(header.detail.toolTip(), '617 von 1292')
        header.set_detail('4 von 1292')
        self.assertEqual(header.detail.toolTip(), '4 von 1292')


class CheckRowGroupMatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_group_row_is_semibold_and_keeps_height(self):
        plain = kit.CheckRow('Personen', count=7, expandable=True)
        group = kit.CheckRow('Personen', count=7, expandable=True, group=True)
        for row in (plain, group):
            row.resize(300, row.height())
            row.show()
        QApplication.processEvents()
        self.assertTrue(group.checkbox.emphasis)
        self.assertIn('font-weight:600', group.checkbox.styleSheet())
        self.assertIn('font-weight:400', plain.checkbox.styleSheet())
        self.assertEqual(group.height(), plain.height())
        group.set_group(False)
        self.assertIn('font-weight:400', group.checkbox.styleSheet())

    def test_match_highlight_paints_without_changing_text(self):
        row = kit.CheckRow('Mara Muster', count=60)
        row.resize(300, row.height())
        row.show()
        QApplication.processEvents()
        before = row.checkbox.grab().toImage()
        row.set_match('mar')
        self.assertEqual(row.checkbox._match_span(), (0, 3))
        after = row.checkbox.grab().toImage()
        self.assertNotEqual(before, after)
        self.assertEqual(row.checkbox.text(), 'Mara Muster')
        row.set_match('xyz')
        self.assertIsNone(row.checkbox._match_span())
        row.set_match('')
        self.assertEqual(row.checkbox.grab().toImage(), before)


class CheckMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        menu = kit.CheckMenu()
        menu.addSection('Suche für „rechung“')
        menu.add_check('rechung', 'typed', checked=True, note='getippt')
        menu.addSection('Korrektur')
        menu.add_check('Rechnung', 'a')
        menu.add_check('Rechnungen', 'b')
        results = []
        menu.committed.connect(results.append)
        menu.popup(QPoint(10, 10))
        QApplication.processEvents()
        return menu, results

    def click(self, menu, key, double=False):
        from PySide6.QtTest import QTest
        rect = menu.actionGeometry(menu._checks[key])
        if double:
            QTest.mouseDClick(menu, Qt.MouseButton.LeftButton, pos=rect.center())
        else:
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=rect.center())
        QApplication.processEvents()

    def test_toggle_keeps_menu_open_and_commits_once(self):
        menu, results = self.build()
        self.click(menu, 'a')
        self.click(menu, 'b')
        self.assertTrue(menu.isVisible())
        self.assertEqual(results, [])
        menu.close()
        QApplication.processEvents()
        self.assertEqual(results, [{'typed': True, 'a': True, 'b': True}])

    def test_caption_is_not_selectable_and_not_in_state(self):
        menu, results = self.build()
        caption = menu.add_caption('Beleg, Quittung')
        self.assertFalse(caption.isEnabled())
        self.assertEqual(caption.defaultWidget().text(), 'Beleg, Quittung')
        self.assertNotIn('Beleg, Quittung', menu.state())
        menu.close()

    def test_more_entry_expands_in_place_and_stays_open(self):
        menu, results = self.build()
        def fill(target):
            target.add_caption('Weitere')
            target.add_check('Rechnungsbeleg', 'c')
        more = menu.add_more('Weitere Begriffe …', fill)
        tail = menu.addAction('Auswahl merken')
        from PySide6.QtTest import QTest
        menu.adjustSize()
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(more).center())
        QApplication.processEvents()
        self.assertTrue(menu.isVisible())
        self.assertNotIn(more, menu.actions())
        self.assertIn('c', menu.state())
        self.assertIs(menu.actions()[-1], tail)
        menu.close()

    def test_sections_are_visible_headings(self):
        menu, results = self.build()
        headings = [action.defaultWidget().text() for action in menu.actions()
                    if hasattr(action, 'defaultWidget') and action.defaultWidget() is not None]
        self.assertEqual(headings[:2], ['Suche für „rechung“', 'Korrektur'])
        self.assertTrue(menu.actions()[2].isSeparator())
        menu.close()

    def test_box_visible_in_both_states(self):
        menu, results = self.build()
        off = menu._checks['a'].icon().pixmap(16, 16).toImage()
        on = menu._checks['typed'].icon().pixmap(16, 16).toImage()
        self.assertFalse(off.isNull())
        self.assertNotEqual(off, on)
        self.click(menu, 'a')
        self.assertEqual(menu._checks['a'].icon().pixmap(16, 16).toImage(), on)
        menu.close()

    def test_unchanged_close_commits_nothing(self):
        menu, results = self.build()
        menu.close()
        QApplication.processEvents()
        self.assertEqual(results, [])

    def test_double_click_and_enter_choose_only_one(self):
        menu, results = self.build()
        self.click(menu, 'a', double=True)
        self.assertFalse(menu.isVisible())
        self.assertEqual(results, [{'typed': False, 'a': True, 'b': False}])
        menu, results = self.build()
        from PySide6.QtTest import QTest
        menu.setActiveAction(menu._checks['b'])
        QTest.keyClick(menu, Qt.Key.Key_Space)
        self.assertTrue(menu.isVisible() and menu._checks['b'].isChecked())
        QTest.keyClick(menu, Qt.Key.Key_Return)
        QApplication.processEvents()
        self.assertEqual(results, [{'typed': False, 'a': False, 'b': True}])


class ChoiceLinkVariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_plain_variant_and_extra_badge(self):
        strong = kit.ChoiceLink('Rechnung')
        plain = kit.ChoiceLink('Rechnung', strong=False)
        self.assertIn('font-style:italic', strong.text())
        self.assertIn('font-style:normal;', plain.text().split('</a>')[0])
        visible = lambda: re.sub(r'<img [^>]*>', '', plain.text())  # Pfeil ist ein Bild (Base64)
        self.assertNotIn('+2', visible())
        plain.set_extra('+2')
        self.assertIn('+2', visible())
        self.assertEqual(plain.accessibleName(), 'Rechnung +2')
        plain.set_extra('')
        self.assertNotIn('+2', visible())
        plain.set_strong(True)
        self.assertIn('font-style:italic', plain.text())
        self.assertEqual(plain.text_value(), 'Rechnung')


class AccountTagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tag_shows_name_nas_and_color(self):
        tag = kit.AccountTag('sds-test', 'gruen', 'nas.example')
        tag.show()
        QApplication.processEvents()
        self.assertIn('sds-test · nas.example', tag.text())
        self.assertEqual(tag.accessibleName(), 'Account sds-test on nas.example')
        self.assertEqual(tag.height(), tokens.HEIGHT_CONTROL + 2)
        tag.set_account('Erika', 'unbekannt')
        self.assertEqual(tag.account, 'grau')
        self.assertEqual(tag.text(), 'Erika')
        self.assertFalse(tag.dot.pixmap().isNull())


class SectionWrappingHeightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wrapping_button_row_is_not_cut_in_narrow_window(self):
        from PySide6.QtWidgets import QScrollArea
        host = QWidget()
        column = QVBoxLayout(host)
        from document_search.ui.flow_layout import FlowLayout
        section = kit.Section('Zuordnungen')
        row = QWidget()
        flow = FlowLayout(row, spacing=4)
        for text in ('Hinzufügen …', 'Bearbeiten …', 'Entfernen …', 'Erneut prüfen', 'NAS-Ordner aktualisieren'):
            flow.addWidget(kit.Button(text))
        section.add(row)
        column.addWidget(section)
        column.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(host)
        area.resize(330, 600)
        area.show()
        for _ in range(4):
            QApplication.processEvents()
        bottom = row.mapTo(section, row.rect().bottomLeft()).y()
        self.assertGreater(row.height(), kit.Button('x').sizeHint().height() * 1.5)
        self.assertLessEqual(bottom, section.height())


class CheckMenuNativeCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_rows_are_not_checkable_for_qt_but_for_python(self):
        from PySide6.QtGui import QAction
        menu = kit.CheckMenu()
        row = menu.add_check('rechung', 'a', checked=True)
        self.assertTrue(row.isCheckable())
        self.assertTrue(row.isChecked())
        self.assertFalse(QAction.isCheckable(row))  # Qt sieht keinen ankreuzbaren Eintrag: kein natives Häkchen
        self.assertEqual(menu.styleSheet(), '')
        self.assertIsNone(getattr(menu, '_style', None))
        seen = [action for action in menu.actions() if action.isCheckable()]
        self.assertEqual([action.data() for action in seen], ['a'])
        icon_before = row.icon().cacheKey()
        row.setChecked(False)
        self.assertNotEqual(row.icon().cacheKey(), icon_before)
        self.assertEqual(menu.state(), {'a': False})
        menu.close()


class SectionSummaryElideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_inline_summary_elides_and_wrapped_summary_wraps(self):
        inline = kit.Section('Photos', collapsible=True, summary='keine Fotos in den Treffern', summary_always=True)
        self.assertTrue(inline.summary_label.property('elide'))
        inline.resize(150, 60)
        inline.show()
        self.app.processEvents()
        self.assertTrue(inline.summary_label.is_elided())
        self.assertEqual(inline.summary_label.toolTip(), 'keine Fotos in den Treffern')
        wrapped = kit.Section('Trefferquelle', collapsible=True, summary='alle', summary_wrap=True)
        self.assertTrue(wrapped.summary_label.wordWrap())
        inline.close()
        wrapped.close()


class StartScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def screen(self):
        clock = [100.0]
        screen = kit.StartScreen('Synology Document Search', 'Version 0.44.0', stall_after=15)
        screen._now = lambda: clock[0]
        screen.start()
        return screen, clock

    def test_progress_moves_continuously_but_stays_inside_step(self):
        screen, clock = self.screen()
        screen.set_step(1, 'Programmteile laden …', expected_s=4)
        values = []
        for _ in range(8):
            clock[0] += 1
            screen._tick()
            values.append(screen.bar.value())
        self.assertEqual(values, sorted(values))
        self.assertGreater(values[0], 0)
        self.assertLess(values[-1], 334)
        self.assertGreater(values[-1], 300)
        screen.set_step(2, 'Einstellungen lesen …', expected_s=1)
        self.assertGreaterEqual(screen.bar.value(), values[-1])
        self.assertIn('Step 2 of 3', screen.counter.text())
        screen.finish()
        self.assertEqual(screen.bar.value(), 1000)

    def test_stall_hint_after_silence_and_cleared_by_beat(self):
        screen, clock = self.screen()
        screen.set_step(1, 'Programmteile laden …')
        clock[0] += 16
        screen._tick()
        self.assertTrue(screen.stall.isVisibleTo(screen))
        self.assertIn('16 s', screen.stall.text())
        screen.beat()
        self.assertFalse(screen.stall.isVisibleTo(screen))
        screen.finish()

    def test_window_has_taskbar_entry_and_no_frame(self):
        screen, clock = self.screen()
        flags = screen.windowFlags()
        self.assertTrue(flags & Qt.WindowType.FramelessWindowHint)
        self.assertNotEqual(screen.windowType(), Qt.WindowType.Tool)
        self.assertNotEqual(screen.windowType(), Qt.WindowType.SplashScreen)
        self.assertEqual(screen.windowType(), Qt.WindowType.Window)
        self.assertTrue(screen.windowTitle().startswith('Starting '))
        screen.finish()


def tearDownModule():
    # Eigene Fenster schließen, damit nachfolgende Module im selben Prozess
    # (Testlauf-Prüfung „Fremde Fenster“) sie nicht sehen.
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        app.processEvents()


if __name__ == '__main__':
    unittest.main()
