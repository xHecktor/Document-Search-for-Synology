import io
import time
import unittest
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
from document_search.ui.preview_pane import PreviewPane
from document_search.preview.reader import Preview


def pages_pdf(lines_by_page):
    writer = PdfWriter()
    for lines in lines_by_page:
        page = writer.add_blank_page(width=595, height=842)
        if lines:
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
            )
            stream = DecodedStreamObject()
            text = (
                "BT /F1 14 Tf 72 740 Td "
                + " ".join(
                    ("0 -24 Td " if i else "")
                    + "("
                    + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                    + ") Tj"
                    for i, line in enumerate(lines)
                )
                + " ET"
            )
            stream.set_data(text.encode("ascii"))
            page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class PdfViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_toolbar_numbers_have_no_overlapping_arrow_buttons(self):
        # The adjacent −/+ and ◀/▶ buttons step the values; spin arrows painted
        # over the text on Windows. Text must fit inside the field.
        from PySide6.QtWidgets import QAbstractSpinBox

        for spin, longest in (
            (self.pane.zoom_percent, "500 %"),
            (self.pane.page_input, "9999"),
        ):
            self.assertEqual(
                spin.buttonSymbols(), QAbstractSpinBox.ButtonSymbols.NoButtons
            )
            self.assertGreater(
                spin.width(), spin.fontMetrics().horizontalAdvance(longest)
            )

    def test_application_style_is_fusion(self):
        from document_search.ui.theme import apply_application_style

        apply_application_style(self.app)
        self.assertEqual(self.app.style().name().lower(), "fusion")

    def test_scroll_and_zoom_keep_document_generation_and_scroll_avoids_relayout(self):
        from unittest.mock import patch

        view = self.pane.pdf
        view.set_layout(continuous=True)
        view.setZoomFactor(2)
        self.app.processEvents()
        # Windows kann mit den neuen Rollbalken ein weiteres Resize zustellen.
        self.wait(lambda: not view._resize_layout_pending)
        generation = view.generation
        statuses = []
        self.pane.document.statusChanged.connect(statuses.append)
        with patch.object(view, "relayout", wraps=view.relayout) as layout:
            for _ in range(8):
                self.wheel(pixels=-17)
            self.assertEqual(layout.call_count, 0)
            self.assertGreater(view.verticalScrollBar().value(), 0)
            self.wheel(control=True)
            self.wheel(control=True, angle=-120)
        self.assertEqual(view.generation, generation)
        self.assertEqual(statuses, [])
        self.assertEqual(self.pane.document.pageCount(), 2)

    def setUp(self):
        self.pane = PreviewPane()
        self.pane.resize(1000, 700)
        self.pane.show()
        self.pane.terms = ["Impfung"]
        self.pane.show_preview(
            Preview("pdf", pages_pdf([["Impfung"] * 10, ["Impfung"] * 7])),
            "synthetic.pdf",
        )
        self.wait(lambda: self.pane.search_model.count() == 17)

    def wait(self, predicate):
        end = time.monotonic() + 8
        while not predicate() and time.monotonic() < end:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(predicate())

    def tearDown(self):
        self.pane.show_message("Closed")
        self.pane.close()
        self.app.processEvents()

    def wheel(self, *, control=False, pixels=0, angle=120, position=None):
        view = self.pane.pdf.viewport()
        position = position or view.rect().center()
        event = QWheelEvent(
            QPointF(position),
            QPointF(view.mapToGlobal(position)),
            QPoint(0, pixels),
            QPoint(0, angle),
            Qt.MouseButton.NoButton,
            (
                Qt.KeyboardModifier.ControlModifier
                if control
                else Qt.KeyboardModifier.NoModifier
            ),
            Qt.ScrollPhase.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(view, event)
        self.app.processEvents()

    def test_hand_drag_at_200_percent_and_middle_drag_retain_position(self):
        view = self.pane.pdf
        view.set_layout(continuous=True)
        view.setZoomFactor(2)
        view.horizontalScrollBar().setValue(100)
        view.verticalScrollBar().setValue(100)
        self.app.processEvents()
        for hand, button in (
            (True, Qt.MouseButton.LeftButton),
            (False, Qt.MouseButton.MiddleButton),
        ):
            view.set_tool("hand" if hand else "text")
            before = (
                view.horizontalScrollBar().value(),
                view.verticalScrollBar().value(),
            )
            QTest.mousePress(view.viewport(), button, pos=QPoint(180, 160))
            QTest.mouseMove(view.viewport(), QPoint(140, 110), delay=20)
            QTest.mouseRelease(view.viewport(), button, pos=QPoint(140, 110))
            self.assertEqual(
                (view.horizontalScrollBar().value(), view.verticalScrollBar().value()),
                (before[0] + 40, before[1] + 50),
            )
            after = (
                view.horizontalScrollBar().value(),
                view.verticalScrollBar().value(),
            )
            self.app.processEvents()
            self.assertEqual(
                (view.horizontalScrollBar().value(), view.verticalScrollBar().value()),
                after,
            )

    def test_text_selection_with_mouse_and_copy_uses_actual_pdf_text(self):
        view = self.pane.pdf
        view.setZoomFactor(1.5)
        view.set_tool("text")
        rectangle = self.pane.document.getSelectionAtIndex(0, 0, 7).boundingRectangle()
        view.go_to(0, rectangle.topLeft(), rectangle)
        start = view.viewport_point(
            0, QPointF(rectangle.left() - 2, rectangle.center().y())
        ).toPoint()
        end = view.viewport_point(
            0, QPointF(rectangle.right() + 2, rectangle.center().y())
        ).toPoint()
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(view.viewport(), end, delay=20)
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)
        self.assertIn("Impfung", view.selected_text)
        self.app.clipboard().clear()
        view.setFocus()
        QTest.keyClick(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        self.assertIn("Impfung", self.app.clipboard().text())
        self.assertTrue(view.selections)

    def test_control_wheel_zoom_is_anchored_and_plain_wheel_only_scrolls(self):
        view = self.pane.pdf
        view.set_layout(continuous=True)
        view.setZoomFactor(2)
        view.horizontalScrollBar().setValue(150)
        view.verticalScrollBar().setValue(200)
        point = QPoint(120, 140)
        before = view.document_point(QPointF(point))
        self.wheel(control=True, position=point)
        self.assertAlmostEqual(view.zoomFactor(), 2.2)
        after = view.document_point(QPointF(point))
        self.assertEqual(before[0], after[0])
        self.assertLess((before[1] - after[1]).manhattanLength(), 2)
        zoom = view.zoomFactor()
        old = view.verticalScrollBar().value()
        self.wheel(angle=-120)
        self.assertEqual(view.zoomFactor(), zoom)
        self.assertGreater(view.verticalScrollBar().value(), old)

    def test_counter_wrap_navigation_page_and_highlight_survive_zoom_and_layout(self):
        self.assertEqual(self.pane.match_counter.text(), "1 / 17")
        self.pane.move_match(-1)
        self.assertEqual(self.pane.match_counter.text(), "17 / 17")
        self.assertEqual(self.pane.pdf.pageNavigator().currentPage(), 1)
        self.pane.pdf.setZoomFactor(2)
        self.pane.set_layout("bottom")
        self.app.processEvents()
        self.assertEqual(self.pane.pdf.currentSearchResultIndex(), 16)
        self.pane.move_match(1)
        self.assertEqual(self.pane.match_counter.text(), "1 / 17")
        self.assertEqual(self.pane.pdf.pageNavigator().currentPage(), 0)
        link = self.pane.search_model.resultAtIndex(0)
        rect = link.rectangles()[0]
        point = self.pane.pdf.viewport_point(0, rect.center())
        self.assertTrue(self.pane.pdf.viewport().rect().contains(point.toPoint()))

    def test_manual_exact_document_query_and_nas_excerpt_do_not_change_each_other(self):
        self.pane.local_search.setText("not present")
        self.pane.document_query_changed("not present")
        self.wait(lambda: self.pane.search_model.count() == 0)
        self.pane.show_fragment(
            {
                "text": "NAS excerpt Impfungen",
                "total": 900,
                "term": "Impfung",
                "page": 1,
            },
            0,
        )
        self.app.processEvents()
        self.assertEqual(self.pane.search_model.count(), 0)
        self.assertEqual(self.pane.local_search.text(), "not present")
        self.assertEqual(self.pane.match_counter.text(), "0 / 0")
        self.pane.local_search.setText("impfung")
        self.pane.document_query_changed("impfung")
        self.wait(lambda: self.pane.search_model.count() == 17)

    def test_no_text_layer_and_late_old_search_results_are_discarded(self):
        self.pane.show_preview(Preview("pdf", pages_pdf([[], []])), "scanned.pdf")
        self.wait(lambda: self.pane.search_model.has_text is False)
        self.assertIn("kein durchsuchbarer Text", self.pane.notice.text())
        self.assertEqual(self.pane.search_model.count(), 0)
        self.assertEqual(self.pane.match_counter.text(), "0 / 0")
        self.pane.terms = ["Other"]
        self.pane.show_preview(Preview("pdf", pages_pdf([["Other"]])), "other.pdf")
        self.wait(lambda: self.pane.search_model.count() == 1)
        self.app.processEvents()
        self.assertEqual(self.pane.match_counter.text(), "1 / 1")
        self.assertNotIn("kein durchsuchbarer Text", self.pane.notice.text())

    def test_overlapping_initial_terms_are_not_counted_twice(self):
        self.pane.search_model.set_terms(["Impfung", "impfung"])
        self.wait(lambda: self.pane.search_model.count() == 17)
        self.assertEqual(self.pane.search_model.count(), 17)

    def test_toolbar_tracks_actual_zoom_and_manual_input_switches_to_custom(self):
        self.pane.restore_zoom("page", 200)
        self.assertEqual(self.pane.pdf.zoomMode(), self.pane.pdf.ZoomMode.FitInView)
        self.assertEqual(
            self.pane.zoom_percent.value(), round(self.pane.pdf.zoomFactor() * 100)
        )
        self.pane.zoom_percent.setValue(170)
        self.assertAlmostEqual(self.pane.pdf.zoomFactor(), 1.7)
        self.assertEqual(self.pane.zoom.currentData(), "custom")
        self.pane.pdf.setZoomFactor(20)
        self.assertEqual(self.pane.zoom_percent.value(), 500)
        self.pane.pdf.setZoomFactor(0.01)
        self.assertEqual(self.pane.zoom_percent.value(), 25)

    def test_narrow_toolbar_document_search_keyboard_and_page_counter(self):
        self.pane.resize(400, 600)
        self.app.processEvents()
        view = self.pane.pdf
        view.setFocus()
        QTest.keyClick(view, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        field = (
            self.pane.local_search
            if self.pane.local_search.isVisible()
            else self.pane.popup_query
        )
        self.assertTrue(field.hasFocus())
        QTest.keyClick(field, Qt.Key.Key_F3)
        self.assertEqual(self.pane.match_counter.text(), "2 / 17")
        QTest.keyClick(field, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.pane.match_counter.text(), "1 / 17")
        QTest.keyClick(field, Qt.Key.Key_Escape)
        self.assertTrue(view.hasFocus())
        if self.pane.search_popup:
            self.assertFalse(self.pane.search_popup.isVisible())
        self.pane.pdf.setZoomFactor(1.5)
        view.go_to(1, QPointF(0, 200))
        self.app.processEvents()
        self.assertEqual(self.pane.page_indicator.text(), "von 2");self.assertEqual(self.pane.page_input.value(),2)
        self.pane.page_input.setValue(1)
        self.assertEqual(view.pageNavigator().currentPage(), 0)

    def test_fractional_zoom_and_tools_preserve_position_and_renderer_completes(self):
        view = self.pane.pdf
        view.setZoomFactor(2)
        view.horizontalScrollBar().setValue(100)
        view.verticalScrollBar().setValue(200)
        before = (view.horizontalScrollBar().value(), view.verticalScrollBar().value())
        view.set_tool("text")
        view.set_tool("hand")
        self.assertEqual(
            before,
            (view.horizontalScrollBar().value(), view.verticalScrollBar().value()),
        )
        self.wheel(control=True, angle=60)
        self.assertAlmostEqual(view.zoomFactor(), 2 * 1.1**0.5)
        self.wait(lambda: bool(view.cache))
        self.assertTrue(any(not image.isNull() for image in view.cache.values()))
        self.assertLessEqual(view.cache_bytes, view.CACHE_BYTES)

    def test_wrapped_toolbar_keeps_tools_out_of_window_actions(self):
        self.pane.resize(480,600);self.app.processEvents()
        menu=self.pane.tool_menu_button.menu()
        self.assertEqual([action.text() for action in menu.actions()][:2],['Dateiinformationen anzeigen','Vorschau im eigenen Fenster']);self.assertTrue(menu.actions()[0].isCheckable());self.assertNotIn('Öffnen',[action.text() for action in menu.actions()])
        self.assertTrue(self.pane.tools.hand_button.isVisible())
        self.assertTrue(self.pane.tools.text_button.isVisible())
        self.pane.tools.page_requested.emit(1)
        self.assertEqual(self.pane.pdf.pageNavigator().currentPage(),1)

    def test_zoom_from_actual_preset_persists_as_custom_instead_of_resetting_to_100(
        self,
    ):
        self.pane.restore_zoom("actual", 100)
        self.assertEqual(self.pane.zoom.currentData(), "actual")
        self.pane.pdf.setZoomFactor(1.1)
        self.assertEqual(self.pane.zoom.currentData(), "custom")
        mode, percent = self.pane.zoom.currentData(), self.pane.zoom_percent.value()
        self.assertEqual(percent, 110)
        self.pane.restore_zoom("page", 100)
        self.pane.restore_zoom(mode, percent)
        self.assertAlmostEqual(self.pane.pdf.zoomFactor(), 1.1)
        self.assertEqual(self.pane.zoom.currentData(), "custom")

    def test_fitted_multipage_preview_has_stable_scrollbars_in_narrow_pane(self):
        from unittest.mock import patch
        from PySide6.QtPdfWidgets import QPdfView
        view=self.pane.pdf
        view.setZoomMode(QPdfView.ZoomMode.FitInView)
        # Fit must not create a horizontal bar that changes the available
        # height, fits again and immediately removes that same bar.
        self.assertEqual(view.horizontalScrollBarPolicy(),Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pane.terms=[]
        self.pane.show_preview(Preview('pdf',pages_pdf([['Anchor'],[],[],[],['Anchor'],[]])),'synthetic-six.pdf')
        view.setFixedSize(255,343)
        self.wait(lambda:self.pane.document.pageCount()==6)
        self.pane.local_search.setText('Anchor');self.pane.local_search.textEdited.emit('Anchor')
        self.wait(lambda:self.pane.search_model.count()==2)
        with patch.object(view,'relayout',wraps=view.relayout) as layout:
            QTest.qWait(100)
            self.assertLess(layout.call_count,20)
        self.assertEqual(view.horizontalScrollBar().maximum(),0)
        self.assertTrue(all(rect.width()<=view.viewport().width() for rect in view.pages))
        view.setZoomFactor(2)
        self.app.processEvents()
        self.assertEqual(view.horizontalScrollBarPolicy(),Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.assertGreater(view.horizontalScrollBar().maximum(),0)
