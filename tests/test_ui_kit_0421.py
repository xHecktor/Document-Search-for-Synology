"""Baukasten: TabStrip und DecisionDialog (Auftrag 39 vorbereitet)."""
import os
import unittest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from document_search.ui import kit


def settle():
    for _ in range(3):
        QApplication.processEvents()


class TabStripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        host = QWidget()
        layout = QVBoxLayout(host)
        strip = kit.TabStrip()
        self.first = [kit.Button('Gewählte markieren'), kit.Button('Markierung entfernen')]
        self.second = [kit.Button('Im Ordner zeigen'), kit.Button('Öffnen')]
        strip.add('Prüfergebnisse (5)', kit.Hint('A'), self.first)
        strip.add('OCR-Ergebnisse · letzter Lauf (4)', kit.Hint('B'), self.second)
        layout.addWidget(strip)
        layout.addWidget(strip.stack)
        host.resize(900, 160)
        host.show()
        settle()
        return host, strip

    def test_buttons_and_page_follow_tab(self):
        host, strip = self.build()
        self.assertTrue(all(b.isVisible() for b in self.first))
        self.assertFalse(any(b.isVisible() for b in self.second))
        seen = []
        strip.currentChanged.connect(seen.append)
        strip.setCurrentIndex(1)
        settle()
        self.assertEqual(seen, [1])
        self.assertEqual(strip.stack.currentIndex(), 1)
        self.assertTrue(all(b.isVisible() for b in self.second))
        self.assertFalse(any(b.isVisible() for b in self.first))

    def test_bold_tab_not_elided_and_no_arrows(self):
        host, strip = self.build()
        for index in (0, 1):
            strip.setCurrentIndex(index)
            settle()
            text = strip.tabText(index)
            bold = QFont(strip.bar.font())
            bold.setWeight(QFont.Weight.DemiBold)
            self.assertGreaterEqual(strip.bar.tabRect(index).width(), QFontMetrics(bold).horizontalAdvance(text))
            self.assertFalse(strip.bar.usesScrollButtons())

    def test_buttons_sit_right_of_tabs_in_one_row(self):
        host, strip = self.build()
        bar = strip.bar.mapTo(host, strip.bar.rect().topRight())
        button = self.first[0].mapTo(host, self.first[0].rect().topLeft())
        self.assertGreater(button.x(), bar.x())
        self.assertLess(abs(self.first[0].mapTo(host, self.first[0].rect().center()).y()
                            - strip.bar.mapTo(host, strip.bar.rect().center()).y()), 8)

    def test_tab_text_change_keeps_width(self):
        host, strip = self.build()
        strip.setTabText(1, 'OCR-Ergebnisse · letzter Lauf (12)')
        strip.setCurrentIndex(1)
        settle()
        bold = QFont(strip.bar.font())
        bold.setWeight(QFont.Weight.DemiBold)
        self.assertGreaterEqual(strip.bar.tabRect(1).width(), QFontMetrics(bold).horizontalAdvance(strip.tabText(1)))


class DecisionDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def build(self):
        dialog = kit.DecisionDialog('Vor dem Start', 'Einleitung', accept='OCR starten')
        first = dialog.section('Text nicht lesbar', 'Erklärung')
        first.choice('weg', [('overlay', 'Textebene darüberlegen', ['gleich groß'], ['Reste bleiben'], True),
                             ('rebuild', 'Seiten als Bild neu aufbauen', ['sauber'], ['größer'])])
        self.files = first.details('Betroffene Dateien (1)', ['Beispiel.pdf'])
        second = dialog.section('Geschützt (2 PDFs)')
        second.check('restricted', 'Beschränkungen aufheben')
        self.password = second.password('password', 'Öffnungspasswort')
        return dialog

    def test_values_and_recommended_default(self):
        dialog = self.build()
        self.assertEqual(dialog.values(), {'weg': 'overlay', 'restricted': False, 'password': ''})
        self.assertIn('(recommended)', ' '.join(b.text() for b in dialog.findChildren(kit.RadioButton)))

    def test_password_cleared_after_reading(self):
        dialog = self.build()
        self.password.setText('geheim')
        self.assertEqual(dialog.values()['password'], 'geheim')
        self.assertEqual(self.password.text(), '')

    def test_details_collapsed_and_buttons(self):
        dialog = self.build()
        dialog.show()
        settle()
        self.assertFalse(self.files.expanded)
        self.assertTrue(dialog.accept_button.primary)
        self.assertEqual(dialog.reject_button.text(), 'Cancel')
        screen = dialog.screen().availableGeometry().height()
        self.assertLessEqual(dialog.height(), int(screen * 0.8) + 1)
        dialog.set_accept_enabled(False, 'Keine Seite zu verarbeiten')
        self.assertFalse(dialog.accept_button.isEnabled())
        self.assertTrue(dialog.buttons.note.isVisible())

    def test_pros_and_cons_shown(self):
        dialog = self.build()
        texts = ' '.join(h.text() for h in dialog.findChildren(kit.Hint))
        self.assertIn('+ gleich groß', texts)
        self.assertIn('− größer', texts)


class DecisionWrapTests(unittest.TestCase):
    """Prüfung #226: lange Texte brechen um, nichts wird abgeschnitten."""
    LONG = ('Diese Dateien trotz Signatur/Signaturfeld verarbeiten; Signaturen verlieren ihre '
            'Gültigkeit. Beim Ersetzen bleibt eine unveränderte Sicherung.')

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_long_texts_wrap_without_clipping(self):
        dialog = kit.DecisionDialog('Titel', 'Einleitung ' * 40, accept='Start')
        section = dialog.section('Abschnitt')
        group = section.choice('weg', [('a', 'Eins', ['Vorteil ' * 20], ['Nachteil ' * 20], True), ('b', 'Zwei', [], [])])
        box = section.check('ok', self.LONG)
        dialog.show()
        settle()
        self.assertFalse(dialog.scroll.horizontalScrollBar().isVisible())
        self.assertLessEqual(dialog.scroll.widget().width(), dialog.scroll.viewport().width())
        self.assertGreaterEqual(box.height(), box.heightForWidth(box.width()))
        self.assertGreaterEqual(group.height(), group.heightForWidth(group.width()))
        self.assertGreaterEqual(dialog.intro.height(), dialog.intro.heightForWidth(dialog.intro.width()))
        self.assertEqual(dialog.intro.y(), 0)


class FormWrapTests(unittest.TestCase):
    """Prüfung #226: umbrechender Text als Feld nimmt die Feldspalte, keine leere Höhe."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_text_field_uses_column_and_height_follows_width(self):
        host = QWidget()
        layout = QVBoxLayout(host)
        form = kit.Form()
        number = kit.NumberField()
        number.setFixedWidth(90)
        form.add_row('Höchstens Dateien', number)
        status = kit.Hint('Gespeicherte PDF-Prüfungen: 25 Dateien, 0,1 MB ' * 3)
        form.add_row('Bestand', status, kit.Button('Leeren …'))
        layout.addWidget(form)
        layout.addStretch(1)
        host.resize(1200, 600)
        host.show()
        settle()
        self.assertGreater(status.width(), 600)
        self.assertLessEqual(form.minimumSizeHint().height(), form.grid.totalHeightForWidth(form.width()) + 1)


class SplitButtonPrimaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_primary_uses_accent(self):
        from document_search.ui.kit import tokens
        button = kit.SplitButton('search', 'PDFs prüfen', primary=True)
        plain = kit.SplitButton('search', 'PDFs prüfen')
        p = tokens.palette(button)
        self.assertTrue(button.primary)
        self.assertIn(f'background:{p.accent}', button.kit_style(p))
        self.assertNotIn(f'background:{p.accent}', plain.kit_style(p))


class SectionWrapTests(unittest.TestCase):
    """Abschnitt mit umbrechendem Fremdinhalt: kein leerer Bildlauf (Testlauf 0.42.1, Schritt 249)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_minimum_height_follows_width(self):
        from pathlib import Path
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        from document_search.ocr.abbyy_tasks import read_task
        from document_search.testlauf_settings_height import settings_height
        from document_search.ui.abbyy_task_form import AbbyyTaskForm
        task = read_task(Path(__file__).parent / 'fixtures/abbyy/SDS-Test.hft')
        body = QWidget()
        layout = QVBoxLayout(body)
        section = kit.Section('Externe OCR')
        layout.addWidget(section)
        form = AbbyyTaskForm()
        section.add(form)
        form.present(task, used=4700, reserve=4500)
        layout.addStretch(1)
        pane = kit.ScrollPane(body, surface='window')
        self.addCleanup(pane.close)
        for width in (1700, 900):
            with self.subTest(width=width):
                pane.resize(width, 250)
                pane.show()
                for _ in range(5):
                    self.app.processEvents()
                self.assertLessEqual(section.minimumSizeHint().height(), section.heightForWidth(section.width()))
                self.assertLessEqual(settings_height(pane)['scrollbarer_leerraum_unten'], 40)


class TableGroupRowsTests(unittest.TestCase):
    """Modell mit bekannten Gruppenzeilen: Spannen ohne Abfrage je Zeile."""
class AccountKitTests(unittest.TestCase):
    """Bausteine für mehrere Konten (Vorarbeit Auftrag 42)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_model_group_rows_used(self):
        from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

        class Model(QAbstractTableModel):
            groups = (0, 50, 900)
            role_queries = 0

            def rowCount(self, parent=QModelIndex()):
                return 0 if parent.isValid() else 1000

            def columnCount(self, parent=QModelIndex()):
                return 0 if parent.isValid() else 4

            def data(self, index, role=Qt.ItemDataRole.DisplayRole):
                if role == kit.GROUP_ROLE:
                    Model.role_queries += 1
                    return index.row() in self.groups
                return str(index.row()) if role == Qt.ItemDataRole.DisplayRole else None

            def group_rows(self, first, last):
                return [row for row in self.groups if first <= row <= last]

        table = kit.Table(fill=0)
        self.addCleanup(table.deleteLater)
        model = Model()
        table.setModel(model)
        Model.role_queries = 0
        table.update_group_spans()
        self.assertEqual([table.columnSpan(row, 0) for row in (0, 1, 50, 900)], [4, 1, 4, 4])
        self.assertEqual(Model.role_queries, 0)
        self.assertEqual(list(table.group_rows(10, 899)), [50])

    def test_role_fallback(self):
        from PySide6.QtGui import QStandardItem, QStandardItemModel
        model = QStandardItemModel(3, 2)
        for row in range(3):
            model.setItem(row, 0, QStandardItem(str(row)))
        model.item(1, 0).setData(True, kit.GROUP_ROLE)
        table = kit.Table(fill=0)
        self.addCleanup(table.deleteLater)
        table.setModel(model)
        table.update_group_spans()
        self.assertEqual([table.columnSpan(row, 0) for row in range(3)], [1, 2, 1])
    def test_account_colors_readable_and_distinct(self):
        from PySide6.QtGui import QColor
        from document_search.ui.kit import tokens

        def luminance(color):
            def channel(value):
                value /= 255
                return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
            return 0.2126 * channel(color.red()) + 0.7152 * channel(color.green()) + 0.0722 * channel(color.blue())

        def contrast(a, b):
            high, low = sorted((luminance(a), luminance(b)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        for palette, index in ((tokens.LIGHT, 2), (tokens.DARK, 3)):
            values = [entry[index] for entry in tokens.ACCOUNT_COLORS]
            self.assertEqual(len(set(values)), len(values))
            for value in values:
                with self.subTest(value=value):
                    self.assertGreaterEqual(contrast(QColor(value), QColor(palette.card)), 3.0)
        self.assertEqual(tokens.next_account_color(['blau']), 'gruen')
        self.assertEqual(tokens.next_account_color(list(tokens.ACCOUNT_COLOR_KEYS)), 'blau')
        self.assertEqual(tokens.account_color_name('tuerkis'), 'Turquoise')

    def test_account_button(self):
        button = kit.AccountButton('Privat', 'blau')
        self.addCleanup(button.deleteLater)
        ready = button.sizeHint().width()
        button.set_status('error')
        self.assertGreater(button.sizeHint().width(), ready)
        self.assertEqual(button.text(), 'Privat')
        button.set_account('Büro', 'unbekannt')
        self.assertEqual(button.account, 'grau')
        button.resize(button.sizeHint())
        button.grab()

    def test_color_choice(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        choice = kit.ColorChoice('blau', taken=('gruen',))
        self.addCleanup(choice.deleteLater)
        seen = []
        choice.changed.connect(seen.append)
        choice.resize(choice.sizeHint())
        choice.show()
        QTest.mouseClick(choice, Qt.MouseButton.LeftButton, pos=choice._rect(2).center())
        self.assertEqual(choice.value(), 'orange')
        QTest.keyClick(choice, Qt.Key.Key_Right)
        QTest.keyClick(choice, Qt.Key.Key_Space)
        self.assertEqual(seen, ['orange', 'violett'])
        choice.set_value('violett')
        self.assertEqual(seen, ['orange', 'violett'])
        choice.grab()
        icon = kit.icons.account_dot('rot', choice)
        self.assertFalse(icon.isNull())


if __name__ == '__main__':
    unittest.main()
