"""Languages in Settings › Search keep their distance to the divider.

The grids for the languages of synonyms and spelling and for “Translations” keep the same distance at the top as
``CheckGroup(vertical=True)``; the label is level with the first row.
"""
import unittest

from PySide6.QtWidgets import QApplication


def settle():
    for _ in range(5):
        QApplication.processEvents()


class LanguageGridSpacingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_first_row_keeps_distance_to_the_divider(self):
        from document_search.ui import kit
        from document_search.ui.kit import tokens
        from document_search.ui.settings_dictionaries import choice_grid

        form = kit.Form()
        self.addCleanup(form.deleteLater)
        form.add_row('Wörterbuch Deutsch', kit.CheckBox('eins'))
        widget, grid = choice_grid()
        boxes = [kit.CheckBox(name) for name in ('Englisch', 'Französisch', 'Italienisch', 'Spanisch')]
        for index, box in enumerate(boxes):
            grid.addWidget(box, index // 2, index % 2)
        form.add_row('Sprachen für Synonyme und Rechtschreibung', widget,
                     help_text='Sprachen werden in LibreOffice installiert und verwaltet.')
        form.resize(800, 300)
        form.show()
        settle()
        divider = form.rows[1].divider
        first = boxes[0]
        first_top = first.mapTo(form, first.rect().topLeft()).y()
        # Exactly the distance of ``CheckGroup(vertical=True)``: placed at the top, not centered in the row.
        pad = (tokens.HEIGHT_CONTROL + tokens.SPACE_S - first.sizeHint().height()) // 2
        self.assertLessEqual(abs(first_top - (divider.y() + divider.height()) - pad), 1)
        label = form.rows[1].label
        label_line = label.mapTo(form, label.rect().topLeft()).y() + label.contentsMargins().top() \
            + label.fontMetrics().lineSpacing() // 2
        self.assertLessEqual(abs(label_line - first.mapTo(form, first.rect().center()).y()), 6)


if __name__ == '__main__':
    unittest.main()
