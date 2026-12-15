"""Date fields follow the system region, their placeholder letters the interface language (task 43 D1, 6d)."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, QDateTime, Qt, QTime
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search import i18n
from document_search.i18n import date_display_format, date_placeholder, using_region


class RegionDateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_order_and_separators_come_from_the_region_letters_from_the_language(self):
        cases = (
            ("de", "de_DE", "dd.MM.yyyy", "TT.MM.JJJJ"),
            (None, "de_DE", "dd.MM.yyyy", "DD.MM.YYYY"),
            (None, "en_US", "MM/dd/yyyy", "MM/DD/YYYY"),
            ("de", "en_US", "MM/dd/yyyy", "MM/TT/JJJJ"),
            (None, "ja_JP", "yyyy/MM/dd", "YYYY/MM/DD"),
        )
        for language, region, display, placeholder in cases:
            with self.subTest(language=language, region=region):
                with i18n.using_language(self.app, language), using_region(region):
                    self.assertEqual(date_display_format(), display)
                    self.assertEqual(date_display_format(with_time=True), display + " HH:mm:ss")
                    self.assertEqual(date_placeholder(), placeholder)

    def test_a_short_format_with_month_names_falls_back_to_iso(self):
        with using_region("C"):
            self.assertEqual(date_display_format(), "yyyy-MM-dd")

    def test_dates_as_in_changes_dates_only(self):
        from PySide6.QtCore import QLocale

        with using_region("en_US"), i18n.dates_as_in("de_DE"):
            self.assertEqual(date_display_format(), "dd.MM.yyyy")
            self.assertEqual(QLocale().decimalPoint(), ".")

    def _typed(self, field, text):
        field.show()
        field.activateWindow()
        field.setFocus()
        QTest.qWait(20)
        field.lineEdit().selectAll()
        QTest.keyClicks(field, text)
        QTest.keyClick(field, Qt.Key.Key_Return)

    def test_date_field_shows_the_region_and_takes_iso(self):
        from document_search.ui.date_input import DateField

        for region, shown in (("de_DE", "05.03.2024"), ("en_US", "03/05/2024")):
            with self.subTest(region=region), using_region(region):
                field = DateField()
                self.addCleanup(field.close)
                field.setDate(QDate(2020, 1, 1))
                self._typed(field, "2024-03-05")
                self.assertEqual(field.date(), QDate(2024, 3, 5))
                self.assertEqual(field.lineEdit().text(), shown)

    def test_date_field_keeps_editing_by_section(self):
        from document_search.ui.date_input import DateField

        with using_region("en_US"):
            field = DateField()
            self.addCleanup(field.close)
            field.setDate(QDate(2020, 1, 1))
            field.show()
            field.activateWindow()
            field.setFocus()
            QTest.qWait(20)
            QTest.keyClicks(field, "07")
            self.assertEqual(field.date(), QDate(2020, 7, 1))

    def test_incomplete_iso_keeps_the_date(self):
        from document_search.ui.date_input import DateField

        with using_region("de_DE"):
            field = DateField()
            self.addCleanup(field.close)
            field.setDate(QDate(2020, 1, 1))
            self._typed(field, "2024-03-")
            self.assertEqual(field.date(), QDate(2020, 1, 1))

    def test_date_time_field_takes_iso_with_and_without_time(self):
        from document_search.ui.date_input import DateTimeField

        with using_region("de_DE"):
            field = DateTimeField()
            self.addCleanup(field.close)
            field.setDateTime(QDateTime(QDate(2020, 1, 1), QTime(8, 15)))
            self._typed(field, "2024-03-05T10:30")
            self.assertEqual(field.dateTime(), QDateTime(QDate(2024, 3, 5), QTime(10, 30)))
            self.assertEqual(field.lineEdit().text(), "05.03.2024 10:30:00")
            self._typed(field, "2024-04-06")
            self.assertEqual(field.dateTime(), QDateTime(QDate(2024, 4, 6), QTime(10, 30)))

    def test_iso_moment(self):
        from document_search.ui.date_input import iso_moment

        self.assertEqual(iso_moment("2024-3-5"), QDateTime(QDate(2024, 3, 5), QTime(0, 0)))
        self.assertEqual(iso_moment("2024-03-05 10:30:15"), QDateTime(QDate(2024, 3, 5), QTime(10, 30, 15)))
        for text in ("05-03-2024", "2024-03", "2024-02-30", "abc", ""):
            with self.subTest(text=text):
                self.assertFalse(iso_moment(text).isValid())

    def test_condition_values_follow_the_region(self):
        from document_search.ui.condition_value import ConditionValue

        for region, shown in (("de_DE", "05.03.2024"), ("en_US", "03/05/2024")):
            with self.subTest(region=region), using_region(region):
                value = ConditionValue("date", "2024-03-05")
                self.addCleanup(value.close)
                self.assertEqual(value.editor.lineEdit().text(), shown)


if __name__ == "__main__":
    unittest.main()
