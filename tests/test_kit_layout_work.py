"""Forms and button rows of the kit do not repeat layout work."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLineEdit

from document_search.ui.kit import Button, ButtonRow, Form
from document_search.ui.kit import tokens


class KitLayoutWorkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_form_asks_each_widget_once(self):
        form = Form()
        self.addCleanup(form.deleteLater)
        for number in range(6):
            form.add_row(f"Label {number}", QLineEdit(), Button("Open") if number % 2 else None, help_text="Help")
        with patch.object(Form, "_min_width", wraps=Form._min_width) as asked:
            form._stacked_width()
        self.assertEqual(asked.call_count, 6 * 3)

    def test_form_widths_follow_fields_and_actions(self):
        form = Form()
        self.addCleanup(form.deleteLater)
        self.assertEqual(form._stacked_width(), 0)
        widths = {}
        for name, field, action in (("wide", 300, 0), ("pair", 200, 80)):
            edit, button = QLineEdit(), Button("Go") if action else None
            edit.setFixedWidth(field)
            if button:
                button.setFixedWidth(action)
            widths[name] = form.add_row(name, edit, button)
        self.assertEqual(form._stacked_width(), 300)
        self.assertEqual(form._side_by_side_width(), form.label_width + tokens.SPACE_L + 300 + tokens.SPACE_L + 80)

    def test_button_row_keeps_the_order_and_moves_only_when_needed(self):
        row = ButtonRow([])
        self.addCleanup(row.deleteLater)
        first, second = Button("First"), Button("Second")
        save, late = Button("Save", primary=True), Button("Late")
        with patch.object(row.row, "removeWidget", wraps=row.row.removeWidget) as removed:
            for button in (first, second, save):
                row.add(button)
            removed.assert_not_called()
            row.add(late)
        shown = [row.row.itemAt(index).widget() for index in range(row.row.count())]
        self.assertEqual([widget for widget in shown if isinstance(widget, Button)], [first, second, late, save])


if __name__ == "__main__":
    unittest.main()
