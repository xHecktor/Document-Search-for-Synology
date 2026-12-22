"""Audit fixed German display formats and exercise the regional presentation."""

import ast
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search import formatting
from document_search.i18n import dates_as_in, using_language, using_region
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


class RegionPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_result_rows_reuse_region_and_refresh_cached_display_values(self):
        from document_search import i18n
        from document_search.search.models import SearchHit
        from document_search.ui.results_model import ResultsModel, ResultsProxy, SORT_ROLE

        with using_region("de_DE"):
            model = ResultsModel()
            proxy = ResultsProxy()
            proxy.setSourceModel(model)
            hit = SearchHit("example.pdf", "/synthetic/example.pdf", "", False,
                            size=1_250_000, modified="2024-03-05T13:14:00")
            # Populate the regional caches before denying further locale allocations.
            model.append_rows([(hit, None)])
            self.assertEqual(model.index(0, 3).data(), "1,3 MB")
            self.assertEqual(model.index(0, 4).data(), "05.03.2024 13:14")
            date_sort = model.index(0, 4).data(SORT_ROLE)
            rows = [(SearchHit(f"example-{index}.pdf", f"/synthetic/example-{index}.pdf", "", False,
                               size=hit.size, modified=hit.modified), None) for index in range(1, 5000)]
            with patch.object(i18n, "QLocale", side_effect=AssertionError("Locale allocated while formatting")):
                model.append_rows(rows)
                for row in range(model.rowCount()):
                    self.assertEqual(model.index(row, 3).data(), "1,3 MB")
                    self.assertEqual(model.index(row, 4).data(), "05.03.2024 13:14")
            proxy.begin_splitter_cache()
            self.assertEqual(proxy.index(0, 3).data(), "1,3 MB")
            with using_region("en_US"):
                self.assertEqual(proxy.index(0, 3).data(), "1.3 MB")
                self.assertEqual(proxy.index(0, 4).data(), "03/05/2024 13:14")
                with dates_as_in("de_DE"):
                    self.assertEqual(proxy.index(0, 3).data(), "1.3 MB")
                    self.assertEqual(proxy.index(0, 4).data(), "05.03.2024 13:14")
                self.assertEqual(model.index(0, 4).data(SORT_ROLE), date_sort)
            self.assertEqual(proxy.index(0, 3).data(), "1,3 MB")


class RegionDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_formatters_in_four_regions(self):
        moment = datetime(2024, 3, 5, 13, 14, 15)
        cases = (
            ("de_DE", "1.234", ",", "05.03.2024", "05.03."),
            ("en_US", "1,234", ".", "03/05/2024", "03/05"),
            ("fr_FR", "1 234", ",", "05/03/2024", "05/03"),
            ("C", "1234", ".", "2024-03-05", "03-05"),
        )
        with using_language(self.app, None):
            for region, grouped, point, day, short_day in cases:
                with self.subTest(region=region), using_region(region):
                    self.assertEqual(formatting.number(1234), grouped)
                    self.assertEqual(formatting.number(Decimal("1234.45"), 1), f"{grouped}{point}5")
                    self.assertEqual(formatting.number(Decimal("-1234.45"), 1), f"-{grouped}{point}5")
                    self.assertEqual(formatting.number(2024, 2, grouping=False), f"2024{point}00")
                    self.assertEqual(formatting.file_size(830), "830 bytes")
                    self.assertEqual(formatting.file_size(1500), "2 KB")
                    self.assertEqual(formatting.file_size(1_250_000), f"1{point}3 MB")
                    self.assertEqual(formatting.exact_size(1234), f"{grouped} bytes")
                    self.assertEqual(formatting.file_size(None), "Size unknown")
                    self.assertEqual(formatting.exact_size(None), "Size unknown")
                    self.assertEqual(formatting.megabytes(1_250_000), f"1{point}3 MB")
                    self.assertEqual(formatting.date_text(moment), day)
                    self.assertEqual(formatting.datetime_text(moment), f"{day} 13:14")
                    self.assertEqual(formatting.datetime_text(moment, seconds=True), f"{day} 13:14:15")
                    self.assertEqual(formatting.datetime_text(moment, with_year=False), f"{short_day} 13:14")
                    self.assertEqual(formatting.day_month(moment), short_day)
                    self.assertEqual(formatting.time_text(moment), "13:14")
                    self.assertEqual(formatting.time_text(moment, seconds=True), "13:14:15")

    def test_results_footer_history_and_settings_with_language_and_region_crossed(self):
        from document_search.search.models import SearchHit
        from document_search.ui.history_presentation import history_time
        from document_search.ui.kit import Hint
        from document_search.ui.results_model import ResultsModel
        from document_search.ui.results_status import SearchResultsStatus
        from document_search.ui.settings_processing import cache_result
        from document_search.ui.settings_structure import keepalive_text

        moment = datetime(2024, 3, 5, 13, 14)
        cases = (
            (None, "de_DE", "Modified", "05.03.2024 13:14", "1.234", "1,3 MB",
             "Displayed", "Saved PDF checks", "Switched off"),
            ("de", "en_US", "Geändert", "03/05/2024 13:14", "1,234", "1.3 MB",
             "Angezeigt", "Gespeicherte PDF-Prüfungen", "Abgeschaltet"),
        )
        for language, region, heading, stamp, count, size, footer, cache, switched_off in cases:
            with self.subTest(language=language, region=region), using_language(self.app, language), using_region(region):
                model = ResultsModel()
                hit = SearchHit("example.pdf", "/synthetic/example.pdf", "", False,
                                size=1_250_000, modified=moment.isoformat())
                model.append_rows([(hit, None)])
                self.assertEqual(model.headerData(4, Qt.Orientation.Horizontal), heading)
                self.assertEqual(model.index(0, 3).data(), size)
                self.assertEqual(model.index(0, 4).data(), stamp)
                status = SearchResultsStatus(Hint())
                self.addCleanup(status.close)
                status.present(files=1234, folders=0, visible=1234, total=1234,
                               loading=False, incomplete=False, mismatch=False)
                self.assertIn(f"{footer}: {count}", status.summary.text())
                self.assertEqual(history_time({"created_at": moment.astimezone().isoformat()}), stamp)
                label = Hint()
                cache_result(SimpleNamespace(audit_cache_status=label), (1234, hit.size))
                self.assertIn(f"{cache}: {count}", label.text())
                self.assertTrue(label.text().endswith(size))
                manager = SimpleNamespace(keepalive_state=lambda: ("blocked", moment.timestamp()))
                self.assertIn(stamp, keepalive_text(manager))
                self.assertTrue(keepalive_text(manager).startswith(switched_off))

    def test_progress_values_are_stored_with_a_point_and_localized_when_shown(self):
        from document_search.tool_messages import message_text, note, SEPARATOR
        from document_search.ui.component_texts import download_fraction

        status = note("download_progress", "12.0", "52.4")
        self.assertEqual(status.split(SEPARATOR)[1:], ["12.0", "52.4"])
        with using_language(self.app, None):
            with using_region("de_DE"):
                self.assertEqual(message_text(status), "Downloading: 12,0 MB of 52,4 MB")
                self.assertAlmostEqual(download_fraction(status), 12 / 52.4)
            with using_region("en_US"):
                self.assertEqual(message_text(status), "Downloading: 12.0 MB of 52.4 MB")
                self.assertAlmostEqual(download_fraction(status), 12 / 52.4)


if __name__ == "__main__":
    unittest.main()
