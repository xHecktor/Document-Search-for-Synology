import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import Qt, QPoint, QPointF, QDate
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractScrollArea
from document_search.config.settings import Config, SettingsStore
from document_search.ui.main_window import MainWindow
from scripts.capture_synthetic import service as synthetic_service
from tests import test_ui as fixture


class ScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        config = Config(dsm_url="https://nas.example.invalid",username="synthetic",include_drive_shared=False)
        self.window = MainWindow(
            config,
            SettingsStore(Path(self.directory.name) / "settings.json"),
            service=synthetic_service(config, self.directory.name),
            demo=False, auto_check_updates=False, auto_check_tools=False, check_session_on_start=False,
        )
        self.window.search_flow_part.connection_changed('connected','Verbunden (synthetisch)','connected')
        self.window.show()
        self.window.filter_button.setChecked(True)
        self.window.filters.extra.set_expanded(True)
        from document_search.search.models import SearchHit
        self.window.model.append_rows([(SearchHit('Synthetic.pdf','/Synthetic/Synthetic.pdf','',False,extension='pdf'),None)])
        self.window.update_load_controls()
        self.window.filters.set_facets(
            {
                "categories": {"documents": 40, "images": 10},
                "extensions": {"pdf": 40, "jpg": 10},
                "shares": {f"share-{i}": i + 1 for i in range(12)},
            }
        )
        self.app.processEvents()
        # Showing the previously hidden sidebar posts a second layout request
        # for its 7-pixel splitter handle on Windows. Settle that request before
        # measuring the wheel action; keep the exact size assertion below.
        QTest.qWait(1)

    wait = fixture.UiTests.wait
    tearDown = fixture.UiTests.tearDown

    def wheel(self, widget, *, pixel=False):
        center = widget.rect().center()
        event = QWheelEvent(
            QPointF(center),
            QPointF(widget.mapToGlobal(center)),
            QPoint(0, -35) if pixel else QPoint(),
            QPoint() if pixel else QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(widget, event)
        self.app.processEvents()

    def test_wheel_over_checkbox_scrolls_once_without_changing_filter_or_splitter(self):
        widget = self.window.filters.categories.checkboxes["documents"]
        before = self.window.filters.values()
        sizes = (
            self.window.splitter.sizes()
            if hasattr(self.window, "splitter")
            else self.window.right_splitter.sizes()
        )
        bar = self.window.filter_scroll.verticalScrollBar()
        bar.setValue(0)
        self.wheel(widget)
        self.assertGreater(bar.value(), 0)
        self.assertEqual(self.window.filters.values(), before)
        self.assertEqual(
            (
                self.window.splitter.sizes()
                if hasattr(self.window, "splitter")
                else self.window.right_splitter.sizes()
            ),
            sizes,
        )

    def test_wheel_over_date_spin_and_closed_combo_never_changes_the_value(self):
        panel = self.window.filters
        panel.dates_enabled.setChecked(True)
        for widget, value in (
            (panel.date_from, lambda: panel.date_from.date()),
            (panel.min_bytes.amount, lambda: panel.min_bytes.bytes()),
            (panel.kind, lambda: panel.kind.currentIndex()),
        ):
            with self.subTest(widget=type(widget).__name__):
                before = value()
                bar = self.window.filter_scroll.verticalScrollBar()
                bar.setValue(0)
                self.wheel(widget)
                self.assertEqual(value(), before)
                self.assertGreater(bar.value(), 0)

    def test_pixel_wheel_is_forwarded_as_pixel_scrolling(self):
        bar = self.window.filter_scroll.verticalScrollBar()
        bar.setValue(0)
        self.wheel(self.window.filters.min_bytes.amount, pixel=True)
        self.assertGreater(bar.value(), 0)
        self.assertEqual(self.window.filters.min_bytes.bytes(), 0)

    def test_only_outer_scrollbar_and_more_expands_sidebar(self):
        nested = [
            w
            for w in self.window.filters.findChildren(QAbstractScrollArea)
            if w.isVisible()
        ]
        self.assertEqual(nested, [])
        group = self.window.filters.shares
        self.assertEqual(sum(row.isVisible() for row in group.entries.values()), 6)
        old = self.window.filter_scroll.verticalScrollBar().maximum()
        group.more.click()
        self.app.processEvents()
        self.assertEqual(sum(row.isVisible() for row in group.entries.values()), 12)
        self.assertGreater(self.window.filter_scroll.verticalScrollBar().maximum(), old)

    def test_facet_refresh_preserves_checkboxes_focus_scroll_and_group_state(self):
        panel = self.window.filters
        panel.categories.toggles["documents"].click()
        checkbox = panel.extension_choices.checkboxes["pdf"]
        checkbox.setChecked(True)
        checkbox.setFocus()
        self.app.processEvents()
        bar = self.window.filter_scroll.verticalScrollBar()
        bar.setValue(50)
        panel.set_facets(
            {
                "categories": {"documents": 42, "images": 10},
                "extensions": {"pdf": 42, "jpg": 10},
                "shares": {f"share-{i}": i + 2 for i in range(12)},
            }
        )
        self.app.processEvents()
        self.assertIs(panel.extension_choices.checkboxes["pdf"], checkbox)
        self.assertIs(self.app.focusWidget(), checkbox)
        self.assertTrue(checkbox.isChecked())
        self.assertEqual(bar.value(), 50)
        self.assertTrue(panel.categories.toggles["documents"].property("expanded"))

    def test_result_wheel_scrolls_only_results_and_window_growth_keeps_sidebar_width(
        self,
    ):
        import time
        from PySide6.QtTest import QTest

        self.window.search_input.setText("Rechnung")
        self.window.start_search()
        deadline = time.monotonic() + 5
        while (
            self.window.jobs or self.window.prefetch_pending
        ) and time.monotonic() < deadline:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertEqual(self.window.model.rowCount(), 32)
        self.window.resize(1280, 720)
        self.app.processEvents()
        sidebar = self.window.filter_scroll.width()
        bar = self.window.filter_scroll.verticalScrollBar()
        bar.setValue(0)
        self.window.table.verticalScrollBar().setValue(0)
        self.wheel(self.window.table.viewport())
        self.assertGreater(self.window.table.verticalScrollBar().value(), 0)
        self.assertEqual(bar.value(), 0)
        self.window.resize(1440, 900)
        self.app.processEvents()
        self.assertAlmostEqual(sidebar, self.window.filter_scroll.width(), delta=2)
