"""Baukasten nach Runde 0461b: gesperrte Kästchen grau, Spalten nach dem Füllen neu gemessen."""
import unittest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QTableWidgetItem

from document_search.ui import kit
from document_search.ui.kit import tokens
from document_search.ui.kit.table import MEASURE_ROWS


def setUpModule():
    global app
    app = QApplication.instance() or QApplication([])


def settle():
    for _ in range(5):
        app.processEvents()


def near(color, wanted, tolerance=40):
    return all(abs(a - b) <= tolerance for a, b in ((color.red(), wanted.red()),
                                                     (color.green(), wanted.green()),
                                                     (color.blue(), wanted.blue())))


class DisabledCheckTests(unittest.TestCase):
    def indicator_colors(self, box):
        box.resize(box.sizeHint())
        box.show()
        settle()
        image = box.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
        self.addCleanup(box.deleteLater)
        return {QColor(image.pixel(x, y)).name() for x in range(0, 18) for y in range(image.height())}

    def test_checked_box_is_accent_when_enabled_and_grey_when_disabled(self):
        p = tokens.palette()
        accent = QColor(p.accent)
        enabled = kit.CheckBox('Beim Programmstart verbinden', checked=True, wrap=False)
        self.assertTrue(any(near(QColor(c), accent, 8) for c in self.indicator_colors(enabled)))
        disabled = kit.CheckBox('Beim Programmstart verbinden', checked=True, wrap=False)
        disabled.setEnabled(False)
        colors = self.indicator_colors(disabled)
        self.assertFalse(any(near(QColor(c), accent, 8) for c in colors), colors)
        self.assertTrue(any(near(QColor(c), QColor(p.border), 8) for c in colors), colors)

    def test_menu_box_of_disabled_checked_action_is_grey(self):
        menu = kit.CheckMenu()
        self.addCleanup(menu.deleteLater)
        p = tokens.palette(menu)

        def colors(action):
            image = action.icon().pixmap(14, 14).toImage().convertToFormat(QImage.Format.Format_ARGB32)
            return {QColor(image.pixel(x, y)).name() for x in range(image.width()) for y in range(image.height())
                    if QColor.fromRgba(image.pixel(x, y)).alpha() > 200}

        action = menu.add_check('Z:', 'z', checked=True)
        self.assertTrue(any(near(QColor(c), QColor(p.accent), 8) for c in colors(action)))
        action.setEnabled(False)  # neu gezeichnet über enabledChanged
        self.assertFalse(any(near(QColor(c), QColor(p.accent), 8) for c in colors(action)), colors(action))


class ColumnsAfterFillingTests(unittest.TestCase):
    def table(self, key=None):
        table = kit.TableWidget(0, 4, fill=0, key=key, caps={1: 140, 2: 140, 3: 400})
        table.setHorizontalHeaderLabels(['Weg', 'Konto', 'Laufwerke', 'Zustand'])
        table.resize(900, 200)
        self.addCleanup(table.deleteLater)
        table.show()
        settle()
        return table

    def fill(self, table, rows, state='nicht verbunden · 1 von 2 beim Start'):
        table.setRowCount(rows)
        for row in range(rows):
            for column, text in enumerate(('\\\\nas.example.invalid', 'unbekannt', 'W:, Z:', state)):
                table.setItem(row, column, QTableWidgetItem(text))
        settle()

    def test_columns_grow_when_rows_arrive_after_opening(self):
        table = self.table()
        before = table.horizontalHeader().sectionSize(3)
        self.fill(table, 3)
        layout = table.column_layout()
        self.assertGreater(table.horizontalHeader().sectionSize(3), before)
        self.assertGreaterEqual(table.horizontalHeader().sectionSize(3), layout.content_width(3))
        self.assertGreaterEqual(table.horizontalHeader().sectionSize(1), layout.content_width(1))

    def test_user_width_stays(self):
        table = self.table()
        layout = table.column_layout()
        layout.user_sized = True
        table.horizontalHeader().resizeSection(3, 90)
        self.fill(table, 3)
        self.assertEqual(table.horizontalHeader().sectionSize(3), 90)

    def test_large_table_is_not_measured_again(self):
        table = self.table()
        self.fill(table, MEASURE_ROWS + 5, state='kurz')
        width = table.horizontalHeader().sectionSize(3)
        table.setItem(0, 3, QTableWidgetItem('ein deutlich längerer Zustand, der nicht nachgemessen wird'))
        settle()
        self.assertEqual(table.horizontalHeader().sectionSize(3), width)


if __name__ == '__main__':
    unittest.main()


def strings_without_docstrings(source):
    """Zeichenketten eines Moduls ohne Docstrings (erste Anweisung von Modul, Klasse, Funktion)."""
    import ast
    tree = ast.parse(source)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


class FallbackGlyphTests(unittest.TestCase):
    """Zeichen ohne Glyphe in Segoe UI kosten unter Windows beim ersten Gebrauch rund 400 ms."""

    def test_kit_shows_no_fallback_glyphs(self):
        from pathlib import Path
        from document_search.ui.kit.widgets import FALLBACK_GLYPHS
        kit_dir = Path(kit.__file__).parent
        found = []
        for path in sorted(kit_dir.glob('*.py')):
            for line, text in strings_without_docstrings(path.read_text(encoding='utf-8')):
                if text == FALLBACK_GLYPHS or len(text) == 1:  # Liste selbst, Prüfzeichen in MenuButton
                    continue
                if any(glyph in text for glyph in FALLBACK_GLYPHS):
                    found.append(f'{path.name}:{line}')
        self.assertEqual(found, [])

    def test_menu_mark_is_an_image_not_a_glyph(self):
        from document_search.ui.kit.widgets import FALLBACK_GLYPHS, menu_mark
        mark = menu_mark('#1d6a8a')
        self.assertTrue(mark.startswith('<img src="data:image/png;base64,'))
        link = kit.ChoiceLink('Rechnung')
        self.addCleanup(link.deleteLater)
        self.assertIn('data:image/png', link.text())
        self.assertFalse(any(glyph in link.text() for glyph in FALLBACK_GLYPHS))
