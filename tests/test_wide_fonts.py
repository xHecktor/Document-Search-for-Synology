"""Filter row with wide fonts (Windows CI, 18.10.2026).

On Windows the filter row needed 836 px at a 640 px screen and hid single chips
behind "+1". The row now wraps; this checks that structurally.
"""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRect
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from document_search.config.settings import Config, SettingsStore
from document_search.ui.demo import DemoService
from document_search.ui.main_window import MainWindow
from tests import test_ui as fixture

CONDITIONS = (
    dict(field="SYNOMDAuthors", operator="contains", value="Müller", end=""),
    dict(field="SYNOMDExtension", operator="exact", value="pdf, docx, xlsx", end=""),
    dict(field="SYNOMDContentModificationDate", operator="atleast", value="2024-01-01", end=""),
)


class WideFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    wait = fixture.UiTests.wait

    def test_filter_row_wraps_instead_of_widening_or_hiding(self):
        """Structural, so it holds for every platform's font metrics.

        The row may need the width of its widest element, never the sum of a
        row; collapsed chips remain reachable through the expand control. The window limit itself is checked by
        test_ui.test_small_start_layout_also_fits_large_native_font_metrics.
        """
        previous = QFont(self.app.font())
        wide = QFont(self.app.font())
        wide.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 180)
        screen = type("Screen", (), {"availableGeometry": lambda self: QRect(0, 0, 640, 360)})()
        self.app.setFont(wide)
        try:
            self.directory = tempfile.TemporaryDirectory()
            with patch(
                "document_search.ui.main_window.QApplication.primaryScreen",
                return_value=screen,
            ):
                self.window = MainWindow(
                    Config(),
                    SettingsStore(Path(self.directory.name) / "settings.json"),
                    service=DemoService(Config()),
                    demo=True,
                )
                window = self.window
                try:
                    window.show()
                    self.app.processEvents()
                    for condition in CONDITIONS:
                        window.nas_filters.add(condition)
                    self.app.processEvents()
                    bar = window.chip_bar
                    row = bar.trailing
                    widest = max(
                        row.itemAt(i).sizeHint().width()
                        for i in range(row.count())
                        if row.itemAt(i).widget() is not None
                        and not row.itemAt(i).widget().isHidden()
                        and row.itemAt(i).widget() is not window.search_bar.interpretation
                    )
                    total = sum(
                        row.itemAt(i).sizeHint().width()
                        for i in range(row.count())
                        if row.itemAt(i).widget() is not None
                        and not row.itemAt(i).widget().isHidden()
                    )
                    self.assertLessEqual(row.minimumSize().width(), widest)
                    self.assertLess(row.minimumSize().width(), total)
                    self.assertFalse(hasattr(bar,'overflow'))
                    if bar.expand_button.isVisible() and not bar.expanded:
                        bar.expand_button.click()
                        self.app.processEvents()
                    for chip in bar.chips:
                        self.assertTrue(chip.isVisible(), chip.item.text)
                        self.assertTrue(chip.edit.isVisible(), chip.item.text)
                    # More than one row once the elements no longer fit side by side.
                    if total > bar.width():
                        self.assertGreater(
                            row.heightForWidth(bar.width()),
                            max(c.sizeHint().height() for c in bar.chips),
                        )
                finally:
                    fixture.UiTests.tearDown(self)
        finally:
            self.app.setFont(previous)


if __name__ == "__main__":
    unittest.main()
