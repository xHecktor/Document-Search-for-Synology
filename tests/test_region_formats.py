"""Audit fixed German display formats and exercise the regional presentation."""

import ast
from collections import Counter
from decimal import Decimal
from pathlib import Path
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.i18n import using_region
from document_search.search.condition_text import describe
from document_search.search.criteria import encode
from document_search.ui.condition_value import ConditionValue


SOURCE = Path(__file__).resolve().parents[1] / "document_search"

# Replacements here parse an input or a protocol value.
EXCEPTIONS = {
    ("api_diagnostics/filter_validation.py", "comma to point"): (2, "Developer report input"),
    ("preview/tabular.py", "comma to point"): (1, "Spreadsheet value detection"),
    ("search/criteria.py", "comma to point"): (1, "Search condition input"),
    ("search/local_match.py", "comma to point"): (1, "Numeric matching"),
    ("search/synology.py", "comma to point"): (1, "NAS condition input"),
    ("ui/result_cell_formatting.py", "comma to point"): (1, "Camera metadata parsing"),
}


def fixed_formats(source=SOURCE):
    found = Counter()
    for path in sorted(source.rglob("*.py")):
        relative = path.relative_to(source).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                kind = fixed_format(node)
                if kind:
                    found[relative, kind] += 1
    return found


def fixed_format(call):
    function = call.func
    if isinstance(function, ast.Attribute):
        if function.attr == "strftime" and call.args:
            if any(isinstance(part, ast.Constant) and isinstance(part.value, str)
                   and "%d.%m" in part.value for part in ast.walk(call.args[0])):
                return "German date"
        if function.attr == "replace" and len(call.args) >= 2:
            args = tuple(arg.value if isinstance(arg, ast.Constant) else None for arg in call.args[:2])
            return {(",", "."): "comma to point", (".", ","): "point to comma"}.get(args)
    if isinstance(function, ast.Name) and function.id == "QLocale":
        if any(isinstance(part, ast.Attribute) and part.attr == "German"
               or isinstance(part, ast.Constant) and part.value in ("de", "de_DE")
               for arg in call.args for part in ast.walk(arg)):
            return "German locale"
    return None


class FixedFormatTests(unittest.TestCase):
    def test_fixed_formats_are_documented(self):
        exceptions = {key: count for key, (count, reason) in EXCEPTIONS.items() if reason}
        self.assertEqual(fixed_formats(), Counter(exceptions))


class RegionConditionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_numeric_conditions_round_trip_with_both_decimal_marks(self):
        for region, point in (("de_DE", ","), ("en_US", "."), ("fr_FR", ",")):
            with self.subTest(region=region), using_region(region):
                for kind, field, factor in (
                    ("number", "SYNOMDAperture", 1),
                    ("size", "SYNOMDFSSize", 1024),
                    ("duration", "SYNOMDDurationSecond", 60),
                ):
                    original = Decimal("1234.5") * factor
                    condition = dict(field=field, operator="exact", value=str(original), end="")
                    if kind == "size":
                        condition["display_unit"] = str(factor)
                    value = ConditionValue(kind, str(original), optional=False,
                                           initial_unit=str(factor) if kind == "size" else "1")
                    self.addCleanup(value.close)
                    editor = value.editor
                    self.assertIn(f"1234{point}5", describe(condition))
                    self.assertEqual(editor.cleanText(), f"1234{point}5")
                    # An edited value goes through the widget and the NAS serializer.
                    for mark in (".", ","):
                        editor.lineEdit().selectAll()
                        QTest.keyClicks(editor.lineEdit(), f"2345{mark}5")
                        QTest.keyClick(editor.lineEdit(), Qt.Key.Key_Return)
                        expected = Decimal("2345.5") * factor
                        self.assertEqual(Decimal(value.text()), expected)
                        condition["value"] = value.text()
                        self.assertEqual(encode(condition)["value"], f"[{value.text()} TO {value.text()}]")
                        self.assertIn(f"2345{point}5", describe(condition))
                        self.assertEqual(editor.cleanText(), f"2345{point}5")

    def test_date_conditions_round_trip_with_regional_and_iso_input(self):
        for region, shown in (("de_DE", "05.03.2024"), ("en_US", "03/05/2024"), ("fr_FR", "05/03/2024")):
            with self.subTest(region=region), using_region(region):
                condition = dict(field="SYNOMDContentModificationDate", operator="exact",
                                 value="2024-03-05", end="")
                value = ConditionValue("date", "2024-02-02", optional=False)
                self.addCleanup(value.close)
                editor = value.editor
                self.assertIn(shown, describe(condition))
                value.show()
                editor.setFocus()
                for entered in ("2024-03-05", shown):
                    editor.setDate(editor.minimumDate())
                    editor.lineEdit().selectAll()
                    self.app.clipboard().setText(entered)
                    QTest.keyClick(editor.lineEdit(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
                    QTest.keyClick(editor, Qt.Key.Key_Return)
                    self.assertEqual(value.text(), "2024-03-05")
                    self.assertEqual(editor.lineEdit().text(), shown)
                    self.assertIn(shown, describe(dict(condition, value=value.text())))


if __name__ == "__main__":
    unittest.main()
