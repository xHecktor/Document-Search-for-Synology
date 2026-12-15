"""Actual Qt grip gestures and widget/undo state; all NAS data is simulated."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import unittest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest, QSignalSpy
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit

from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.i18n import key_text
from document_search.ui.condition_row import OrGroup
from document_search.ui.criteria_interaction import HISTORY_LIMIT
from document_search.search.criteria import encode
from document_search.search.nas_query import NasQuery
from tests.test_criteria_structure import AUTHOR, TITLE, PDF, SIZE


def point(widget, *, bottom=False):
    return widget.mapToGlobal(QPoint(widget.width()//2, widget.height()-1 if bottom else 1))


def gesture(dialog, widget, target, release=True):
    viewport = dialog.scroll.viewport()
    content = dialog.container
    content_target = content.mapFromGlobal(target)
    inside_content = content.rect().contains(content_target)
    if inside_content:
        # Start from a visible grip. A scaled native desktop may show fewer
        # rows than offscreen Linux; a drop below the viewport must be reached
        # by the real edge auto-scroll, never by a synthetic offscreen release.
        dialog.scroll.ensureWidgetVisible(widget.grip, 0, 0)
        QApplication.processEvents()
    QTest.mousePress(widget.grip, Qt.MouseButton.LeftButton, pos=widget.grip.rect().center())
    if inside_content:
        for _ in range(100):
            target = content.mapToGlobal(content_target)
            local = viewport.mapFromGlobal(target)
            if viewport.rect().contains(local):
                break
            if not dialog.interaction.drag.active:
                QTest.mouseMove(viewport, viewport.rect().center(), delay=5)
            edge = QPoint(viewport.width()//2, 2 if local.y() < 0 else viewport.height()-2)
            QTest.mouseMove(viewport, edge, delay=5)
            QTest.qWait(40)
        else:
            raise AssertionError(("Drag target never became visible", local, viewport.rect()))
    QTest.mouseMove(viewport, viewport.mapFromGlobal(target), delay=5)
    QApplication.processEvents()
    if release:
        if inside_content:
            target = content.mapToGlobal(content_target)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=viewport.mapFromGlobal(target))
        QApplication.processEvents()


class InteractiveCriteriaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, conditions, **kwargs):
        dialog_type = kwargs.pop("_class", CriteriaDialog)
        dialog = dialog_type(conditions, **kwargs)
        dialog.resize(1050, 720)
        dialog.show()
        dialog.activateWindow()
        self.app.processEvents()
        self.assertTrue(QTest.qWaitForWindowExposed(dialog))
        self.assertTrue(QTest.qWaitForWindowActive(dialog))
        def cleanup():
            dialog.reject()
            dialog.deleteLater()
            self.app.processEvents()
        self.addCleanup(cleanup)
        return dialog

    def test_grip_mouse_drag_shows_insertion_and_reorders_only_on_release(self):
        dialog = self.dialog((PDF, AUTHOR, TITLE))
        original = dialog.conditions()
        row = dialog.rows()[0]
        editor = row.value.editor
        started = QSignalSpy(dialog.interaction.drag.started)
        gesture(dialog, row, point(dialog.rows()[-1], bottom=True), release=False)
        self.assertEqual(started.count(), 1)
        self.assertTrue(dialog.interaction.drag.line.isVisible())
        self.assertEqual(dialog.conditions(), original)
        viewport = dialog.scroll.viewport()
        target = point(dialog.rows()[-1], bottom=True)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=viewport.mapFromGlobal(target))
        self.assertEqual(dialog.conditions(), (AUTHOR, TITLE, PDF))
        self.assertIs(dialog.rows()[-1], row)
        self.assertIs(row.value.editor, editor)
        self.assertFalse(dialog.interaction.drag.line.isVisible())

    def test_text_selection_never_starts_a_structure_drag(self):
        dialog = self.dialog((AUTHOR, TITLE))
        text = dialog.rows()[0].value.editor
        started = QSignalSpy(dialog.interaction.drag.started)
        QTest.mousePress(text, Qt.MouseButton.LeftButton, pos=QPoint(4, text.height()//2))
        QTest.mouseMove(text, QPoint(text.width()-5, text.height()//2), delay=5)
        QTest.mouseRelease(text, Qt.MouseButton.LeftButton, pos=QPoint(text.width()-5, text.height()//2))
        self.assertEqual(started.count(), 0)
        self.assertFalse(dialog.interaction.past)
        self.assertEqual(dialog.conditions(), (AUTHOR, TITLE))

    def test_move_into_out_of_and_between_groups_with_same_widgets(self):
        dialog = self.dialog((PDF, {"group":[AUTHOR, TITLE, dict(TITLE,value="third")]}, {"group":[dict(PDF,value="docx"), SIZE]}))
        dialog.resize(1050,450)
        self.app.processEvents()
        pdf, first, second = dialog.entries()
        gesture(dialog, pdf, first.add_button.mapToGlobal(first.add_button.rect().center()))
        self.assertIs(first.rows()[-1], pdf)
        self.assertTrue(pdf.in_group)
        gesture(dialog, pdf, second.add_button.mapToGlobal(second.add_button.rect().center()))
        self.assertIs(second.rows()[-1], pdf)
        gesture(dialog, pdf, point(first))
        self.assertIs(dialog.entries()[0], pdf)
        self.assertFalse(pdf.in_group)
        self.assertEqual(first.rows()[0].condition(), AUTHOR)

    def test_reorder_members_and_whole_group_and_collapse_source(self):
        dialog = self.dialog(({"group":[AUTHOR, TITLE]}, PDF))
        group, pdf = dialog.entries()
        author, title = group.rows()
        gesture(dialog, title, point(author))
        self.assertEqual(group.condition(), {"group":[TITLE, AUTHOR]})
        gesture(dialog, group, point(pdf, bottom=True))
        self.assertIs(dialog.entries()[-1], group)
        gesture(dialog, author, point(pdf))
        self.assertEqual(dialog.conditions(), (AUTHOR, PDF, TITLE))
        self.assertIs(dialog.rows()[-1], title)
        dialog.interaction.undo_button.click()
        self.assertIs(dialog.entries()[-1], group)
        self.assertEqual(group.rows(), [title, author])

    def test_full_group_and_nested_group_drop_are_rejected_without_a_command(self):
        dialog = self.dialog((PDF, {"group":[AUTHOR]*8}))
        pdf, group = dialog.entries()
        original = dialog.conditions()
        gesture(dialog, pdf, group.title.mapToGlobal(group.title.rect().center()), release=False)
        self.assertIn("at most 8", dialog.status_hint.text())
        self.assertIsNone(dialog.interaction.drag.target)
        QTest.mouseRelease(dialog.scroll.viewport(), Qt.MouseButton.LeftButton,
                           pos=dialog.scroll.viewport().mapFromGlobal(group.title.mapToGlobal(group.title.rect().center())))
        self.assertEqual(dialog.conditions(), original)
        self.assertFalse(dialog.interaction.past)
        self.assertIn("at most 8", dialog.status_hint.text())
        other = self.dialog(({"group":[AUTHOR,TITLE]}, {"group":[PDF,SIZE]}))
        first, second = other.entries()
        gesture(other, first, second.title.mapToGlobal(second.title.rect().center()))
        self.assertEqual(other.conditions(), ({"group":[AUTHOR,TITLE]}, {"group":[PDF,SIZE]}))
        self.assertFalse(other.interaction.past)

    def test_escape_and_release_outside_leave_no_markers_or_changes(self):
        dialog = self.dialog((PDF, AUTHOR, TITLE))
        gesture(dialog, dialog.rows()[0], point(dialog.rows()[-1], bottom=True), release=False)
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.conditions(), (PDF, AUTHOR, TITLE))
        self.assertFalse(dialog.interaction.drag.active)
        self.assertFalse(dialog.interaction.drag.line.isVisible())
        QTest.mouseRelease(dialog.scroll.viewport(), Qt.MouseButton.LeftButton)
        outside = dialog.mapToGlobal(QPoint(dialog.width()+30, dialog.height()+30))
        gesture(dialog, dialog.rows()[0], outside)
        self.assertEqual(dialog.conditions(), (PDF, AUTHOR, TITLE))
        self.assertFalse(dialog.interaction.past)

    def test_auto_scroll_in_both_directions_and_stops_after_escape(self):
        conditions = tuple(dict(AUTHOR,value=str(n)) for n in range(35))
        dialog = self.dialog(conditions)
        dialog.resize(950, 450)
        self.app.processEvents()
        viewport = dialog.scroll.viewport()
        target = viewport.mapToGlobal(QPoint(viewport.width()//2, viewport.height()-2))
        gesture(dialog, dialog.rows()[0], target, release=False)
        QTest.qWait(200)
        bar = dialog.scroll.verticalScrollBar()
        self.assertGreater(bar.value(), 0)
        previous = bar.value()
        QTest.mouseMove(viewport, QPoint(viewport.width()//2, 2))
        QTest.qWait(100)
        self.assertLess(bar.value(), previous)
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        stopped = bar.value()
        QTest.qWait(100)
        self.assertEqual(bar.value(), stopped)
        self.assertFalse(dialog.interaction.drag.timer.isActive())
        self.assertEqual(dialog.conditions(), conditions)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton)

    def test_structure_undo_keeps_subsequent_text_changes_and_native_text_undo(self):
        dialog = self.dialog((PDF, AUTHOR))
        row = dialog.rows()[0]
        text = row.value.editor
        text.setFocus()
        text.end(False)
        QTest.keyClicks(text, "x")
        gesture(dialog, row, point(dialog.rows()[-1], bottom=True))
        self.assertIs(self.app.focusWidget(), text)
        self.assertEqual(text.text(), "pdfx")
        QTest.keyClick(text, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(text.text(), "pdf")
        self.assertIs(dialog.rows()[-1], row)
        QTest.keyClicks(text, "new")
        dialog.interaction.undo_button.click()
        self.assertIs(dialog.rows()[0], row)
        self.assertEqual(text.text(), "pdfnew")
        dialog.interaction.redo_button.setFocus()
        QTest.keyClick(dialog.interaction.redo_button, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertIs(dialog.rows()[-1], row)
        self.assertEqual(text.text(), "pdfnew")

    def test_half_entered_spin_text_survives_reparenting(self):
        stored = dict(SIZE, display_unit="1048576")
        dialog = self.dialog((stored, {"group":[AUTHOR,TITLE]}))
        row, group = dialog.entries()
        spin = row.value.editor
        text = spin.lineEdit()
        text.setFocus()
        text.setText("12.")
        focus = self.app.focusWidget()  # Qt's spinbox focus proxy owns the focus.
        value = spin.value()
        gesture(dialog, row, group.add_button.mapToGlobal(group.add_button.rect().center()))
        self.assertIs(row.value.editor, spin)
        self.assertEqual(text.text(), "12.")
        self.assertEqual(spin.value(), value)
        self.assertIs(self.app.focusWidget(), focus)
        dialog.interaction.undo()
        self.assertIs(dialog.rows()[0], row)
        self.assertEqual(text.text(), "12.")

    def test_group_selection_dissolve_remove_and_restore_keep_latest_values(self):
        dialog = self.dialog((PDF, AUTHOR, TITLE))
        pdf, author, title = dialog.rows()
        pdf.selection.click()
        title.selection.click()
        dialog.interaction.group_button.click()
        group = dialog.entries()[0]
        self.assertEqual(group.rows(), [pdf, title])
        self.assertIn(" AND ", dialog.interaction.summary.full_text)
        self.assertIn(" OR ", dialog.interaction.summary.full_text)
        dict(group.menu_actions())["Dissolve group"]()
        self.assertEqual(dialog.rows(), [pdf, title, author])
        dialog.interaction.undo()
        title.value.editor.setText("newest")
        group.remove.click()
        self.assertEqual(dialog.rows(), [author])
        dialog.interaction.undo()
        self.assertIs(dialog.entries()[0], group)
        self.assertEqual(title.condition()["value"], "newest")
        self.assertEqual(dialog.conditions()[0]["group"][0], PDF)

    def test_group_action_is_discoverable_and_tracks_real_selection_limits(self):
        dialog = self.dialog(tuple(dict(TITLE,value=str(n)) for n in range(9)))
        action = dialog.interaction.group_button
        self.assertTrue(action.isVisible())
        self.assertFalse(action.isEnabled())
        self.assertIn("Mark several conditions",action.toolTip())
        self.assertIn("Undo",dialog.interaction.undo_button.accessibleName())
        self.assertIn("Redo",dialog.interaction.redo_button.accessibleName())
        first = dialog.rows()[0]
        self.assertEqual(first.selection.toolTip(),"Mark for a common OR group.")
        self.assertEqual(first.grip.toolTip(),"Move condition")
        QTest.mouseClick(first.selection,Qt.MouseButton.LeftButton)
        self.assertTrue(first.selection.isChecked())
        self.assertFalse(action.isEnabled())
        self.assertIn("at least two",action.accessibleDescription())
        for row in dialog.rows()[1:8]: row.selection.setChecked(True)
        self.assertTrue(action.isEnabled())
        dialog.rows()[8].selection.setChecked(True)
        self.assertFalse(action.isEnabled())
        count = len(dialog.interaction.widgets)
        dialog.interaction.group_selected()
        self.assertIn("at most eight",dialog.status_hint.text())
        self.assertEqual(len(dialog.interaction.widgets),count)
        dialog.rows()[8].selection.setChecked(False)
        QTest.mouseClick(action,Qt.MouseButton.LeftButton)
        self.assertIsInstance(dialog.entries()[0],OrGroup)
        self.assertEqual(len(dialog.entries()[0].rows()),8)
        self.assertTrue(all(not row.selection.isChecked() for row in dialog.rows()))
        self.assertFalse(action.isEnabled())

    def test_logic_is_information_and_copies_full_expression_after_edits(self):
        from PySide6.QtWidgets import QPlainTextEdit
        values = tuple(dict(TITLE,value="Müller 😀 Rechnung " + str(n) + "x"*80) for n in range(64))
        dialog = self.dialog(values)
        dialog.resize(640,360)
        summary = dialog.interaction.summary
        self.app.processEvents()
        self.assertNotIsInstance(summary,QPlainTextEdit)
        self.assertNotIn("…",summary.full.text())
        self.assertEqual(summary.full.text(),summary.full_text)
        self.assertIn("63",summary.full_text)
        self.assertEqual(summary.preview.accessibleDescription(),summary.full_text)
        summary.toggle.setFocus()
        QTest.keyClick(summary.toggle,Qt.Key.Key_Space)
        self.assertTrue(summary.scroll.isVisible())
        self.assertEqual(summary.scroll.horizontalScrollBar().maximum(),0)
        summary.copy.click()
        self.assertEqual(self.app.clipboard().text(),summary.full_text)
        dialog.rows()[0].value.editor.setText("Geänderter Wert")
        for _ in range(100):
            if "Geänderter Wert" in summary.full_text: break
            QTest.qWait(20)
        self.assertIn("Geänderter Wert",summary.full_text)
        summary.copy.click()
        self.assertEqual(self.app.clipboard().text(),summary.full_text)
        dialog.interaction.move(dialog.rows()[0].structure_key,None,64)
        self.assertTrue(summary.full_text.endswith("Geänderter Wert"))
        self.assertIn("Move",dialog.interaction.undo_button.toolTip())
        self.assertIn(key_text("Ctrl+Z"),dialog.interaction.undo_button.accessibleName())
        dialog.interaction.undo()
        self.assertIn("Geänderter Wert",summary.full_text)
        self.assertIn("Redo",dialog.interaction.redo_button.accessibleName())

    def test_expanded_logic_small_window_both_palettes_keeps_footer_and_values(self):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QPalette,QColor,QFont
        from document_search.ui.theme import apply_theme
        previous = QPalette(self.app.palette())
        font = QFont(self.app.font())
        try:
            bigger = QFont(font);bigger.setPixelSize(20);bigger.setStretch(125)
            self.app.setFont(bigger)
            for dark in (False,True):
                palette = QPalette(previous)
                palette.setColor(QPalette.ColorRole.Window,QColor("#17212e" if dark else "#ffffff"))
                palette.setColor(QPalette.ColorRole.ButtonText,QColor("#ffffff" if dark else "#17212e"))
                self.app.setPalette(palette)
                values = tuple(dict(TITLE,value="Sehr langer Wert "*20) for _ in range(64))
                dialog = self.dialog(values)
                apply_theme(dialog)
                dialog.resize(640,360)
                dialog.interaction.summary.toggle.click()
                QTest.qWait(40)
                self.assertLessEqual(dialog.width(),640)
                self.assertLessEqual(dialog.height(),360)
                for button in dialog.buttons.buttons():
                    self.assertTrue(dialog.rect().contains(QRect(button.mapTo(dialog,QPoint()),button.size())))
                self.assertEqual(dialog.conditions(),values)
                self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
                self.assertEqual(dialog.interaction.summary.scroll.horizontalScrollBar().maximum(),0)
        finally:
            self.app.setPalette(previous)
            self.app.setFont(font)

    def test_history_is_bounded_and_new_edit_discards_redo(self):
        dialog = self.dialog((PDF,))
        for _ in range(HISTORY_LIMIT + 10):
            row = dialog.add(AUTHOR)
            row.remove.click()
        self.assertEqual(len(dialog.interaction.past), HISTORY_LIMIT)
        self.assertLessEqual(len(dialog.interaction.widgets), HISTORY_LIMIT + 1)
        dialog.interaction.undo()
        self.assertTrue(dialog.interaction.future)
        dialog.add(TITLE)
        self.assertFalse(dialog.interaction.future)

    def test_grip_keyboard_menu_moves_up_down_into_and_out_of_group(self):
        dialog = self.dialog((PDF, AUTHOR, {"group": [TITLE, SIZE]}))
        pdf, author, group = dialog.entries()

        def choose(widget, label):
            errors = []
            def select():
                menu = self.app.activePopupWidget()
                try:
                    self.assertIsNotNone(menu)
                    action = next(a for a in menu.actions() if a.text() == label)
                    menu.setActiveAction(action)
                    QTest.keyClick(menu, Qt.Key.Key_Return)
                except Exception as error:
                    errors.append(error)
                    if menu is not None:
                        menu.close()
            widget.grip.setFocus()
            QTimer.singleShot(25, select)
            QTest.keyClick(widget.grip, Qt.Key.Key_Space)
            self.assertFalse(errors, errors)

        choose(pdf, "Move down")
        self.assertEqual(dialog.entries(), [author, pdf, group])
        choose(pdf, "Move up")
        self.assertEqual(dialog.entries(), [pdf, author, group])
        choose(pdf, "Move to OR group 3")
        self.assertEqual(group.rows()[-1], pdf)
        choose(pdf, "Take out of OR group")
        self.assertEqual(dialog.entries(), [author, group, pdf])

    def test_repeated_reparenting_does_not_duplicate_value_signal_connections(self):
        class Counted(CriteriaDialog):
            def __init__(self, *args, **kwargs):
                self.notifications = 0
                super().__init__(*args, **kwargs)
            def schedule_update(self, *args):
                self.notifications += 1
                super().schedule_update(*args)
        dialog = self.dialog((PDF, {"group":[AUTHOR,TITLE,dict(TITLE,value="other")]}), _class=Counted)
        row, group = dialog.entries()
        for _ in range(4):
            gesture(dialog, row, group.add_button.mapToGlobal(group.add_button.rect().center()))
            gesture(dialog, row, point(group))
        dialog.notifications = 0
        row.value.editor.setFocus()
        QTest.keyClicks(row.value.editor, "x")
        self.assertEqual(dialog.notifications, 1)
        self.assertEqual(row.condition()["value"], "pdfx")

    def test_stored_variants_dates_units_ids_and_relative_dates_survive_save_roundtrip(self):
        import tempfile
        from pathlib import Path
        from document_search.config.saved_searches import SavedSearches
        from document_search.search.result_filters import ResultFilters
        conditions = (
            dict(field="SYNOMDFSSize",operator="synology_greater",value="1024",end="",display_unit="1024"),
            dict(field="SYNOMDContentModificationDate",operator="range",value="2025-01-01",end="",legacy_upper="2147483647"),
            dict(field="SYNOMDLastUsedDate",operator="range",value="",end="",relative_days="7"),
            dict(field="SYNOMDOwnerUserID",operator="synology",value="1026",end=""),
        )
        directory = {"users":[("Sample user",1026)]}
        dialog = self.dialog(conditions, directory=directory)
        rows = dialog.rows()
        owner_editor = rows[-1].value.editor
        directory_requests = QSignalSpy(dialog.directory_requested)
        gesture(dialog, rows[0], point(rows[-1], bottom=True))
        self.assertEqual(sorted((encode(c) for c in dialog.conditions()), key=str), sorted((encode(c) for c in conditions), key=str))
        for row, original in zip(rows, conditions):
            self.assertEqual(row.condition(), original)
        self.assertIs(rows[-1].value.editor, owner_editor)
        self.assertEqual(owner_editor.currentText(), "Sample user")
        self.assertEqual(directory_requests.count(), 0)
        with tempfile.TemporaryDirectory() as folder:
            store = SavedSearches(Path(folder) / "searches.json")
            query = NasQuery(text="fixture", extra_criteria=dialog.conditions())
            store.save_query("Roundtrip", query, ResultFilters())
            restored = NasQuery.from_dict(store.documents()["Roundtrip"]["nas_query"])
            self.assertEqual(restored.to_dict(), query.to_dict())
            self.assertEqual(restored.criteria(), query.criteria())

    def test_large_fonts_small_window_and_wrapped_rows_keep_all_controls_reachable(self):
        from unittest.mock import patch
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFont, QFontDatabase
        from document_search.ui.theme import apply_theme
        previous = QFont(self.app.font())
        try:
            fonts = [(QFont(previous),16), (QFont(previous),20)]
            if "DejaVu Sans" in QFontDatabase.families():
                fonts.append((QFont("DejaVu Sans"),20))
            wider = QFont(previous)
            wider.setStretch(125)
            fonts.append((wider,20))
            for font, pixels in fonts:
                font.setPixelSize(pixels)
                self.app.setFont(font)
                with patch("document_search.ui.criteria_dialog.available_geometry", return_value=QRect(0,0,640,360)):
                    dialog = self.dialog((SIZE,PDF,{"group":[AUTHOR,TITLE]}))
                apply_theme(dialog)
                dialog.resize(640,360)
                QTest.qWait(40)
                self.assertLessEqual(dialog.width(),640,
                    (font.family(),font.pixelSize(),font.stretch(),
                     dialog.title.minimumSizeHint().width(),
                     [(r.two_line_width(),r.minimumWidth(),r.minimumSizeHint().width(),r.stacked_bounds) for r in dialog.rows()],
                     [(type(w).__name__,w.minimumSizeHint().width(),w.minimumWidth(),w.sizeHint().width())
                      for w in dialog.children() if hasattr(w,"minimumSizeHint")]))
                self.assertLessEqual(dialog.height(),360,
                    (font.family(),font.pixelSize(),font.stretch(),
                     [(type(w).__name__,w.minimumSizeHint().height(),w.height())
                      for w in dialog.children() if hasattr(w,"minimumSizeHint")]))
                for control in (dialog.add_button,dialog.add_group_button,dialog.interaction.undo_button,dialog.interaction.redo_button,
                                *dialog.buttons.buttons()):
                    self.assertTrue(dialog.rect().contains(QRect(control.mapTo(dialog,QPoint()),control.size())),control.text())
                self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0,
                    (font.family(),font.pixelSize(),font.stretch(),
                     (dialog.scroll.viewport().width(),dialog.container.width(),
                      dialog.container.minimumSizeHint().width(),dialog.container.minimumWidth(),
                      dialog.list_layout.minimumSize().width()),
                     [(r.field.currentText(),r.two_line_width(),
                       r.field.minimumSizeHint().width(),r.operator.minimumSizeHint().width(),
                       r.value.minimumSizeHint().width(),r.end.minimumSizeHint().width(),
                       r.width(),r.minimumWidth(),r.minimumSizeHint().width(),
                       r.layout().minimumSize().width(),r.wide,r.stacked_bounds)
                      for r in dialog.rows()]))
                for row in dialog.rows():
                    controls = [row.field,row.operator,row.value,row.and_label,row.end,row.remove,row.grip,row.selection]
                    rects = [QRect(w.mapTo(row,QPoint()),w.size()) for w in controls if not w.isHidden()]
                    for rect in rects:
                        self.assertTrue(row.rect().contains(rect),(row.rect(),rect))
                    self.assertFalse(any(a.intersects(b) for i,a in enumerate(rects) for b in rects[i+1:]))
                selected = dialog.rows()[:2]
                for row in selected:
                    row.selection.setChecked(True)
                QTest.qWait(40)
                self.assertLessEqual(dialog.width(),640)
                self.assertLessEqual(dialog.height(),360,
                    ("group selection",font.family(),font.pixelSize(),font.stretch()))
                control = dialog.interaction.group_button
                self.assertTrue(dialog.rect().contains(QRect(control.mapTo(dialog,QPoint()),control.size())))
                for row in selected:
                    row.selection.setChecked(False)
                QTest.qWait(40)
                size = dialog.rows()[0]
                self.assertFalse(size.wide)
                widget = size.value.editor
                narrow_width = size.width()
                dialog.resize(1450,750)
                QTest.qWait(40)
                self.assertIs(size.value.editor,widget)
                self.assertGreater(size.width(), narrow_width)
                # Native Windows constrains top-level sizes to its display.
                # Wide fonts / scaled CI displays need not fit a range into
                # one line at this requested top-level width. Check the actual
                # available width, then exercise both exact child boundaries.
                threshold = size.one_line_width()
                self.assertEqual(size.wide, size.width() >= threshold,
                                 (size.width(), threshold, dialog.size()))
                for width, expected in ((threshold+1, True), (threshold-1, False)):
                    size.resize(width, size.height())
                    self.assertEqual(size.wide, expected, (width, threshold))
                    self.assertIs(size.value.editor,widget)
                self.assertEqual(size.condition(),SIZE)
                dialog.reject()
            # A wide heading must wrap rather than impose the native font's
            # full sentence width on the entire dialog (Windows offscreen).
            self.app.setFont(previous)
            with patch("document_search.ui.criteria_dialog.available_geometry", return_value=QRect(0,0,640,360)):
                dialog = self.dialog((PDF,{"group":[AUTHOR,TITLE]}))
            heading = QFont(previous)
            heading.setPixelSize(20)
            heading.setStretch(180)
            dialog.title.setFont(heading)
            # The heading must be wider than the window in every language and font: lengthen
            # the set text until it is, instead of relying on the length of a translation.
            caption = dialog.title.text()
            while dialog.title.fontMetrics().horizontalAdvance(caption) <= 640:
                caption += " " + dialog.title.text()
            dialog.title.setText(caption)
            group = dialog.entries()[1]
            group_heading = QFont(heading)
            group_heading.setStretch(260)
            group.title.setFont(group_heading)
            dialog.resize(640,360)
            QTest.qWait(40)
            self.assertGreater(dialog.title.fontMetrics().horizontalAdvance(dialog.title.text()),640)
            self.assertLessEqual(dialog.width(),640)
            self.assertLessEqual(dialog.height(),360)
            # Native font substitution can change stretch metrics. What must
            # wrap is the caption relative to its actual column beside the
            # grip/remove controls, not relative to the whole dialog width.
            self.assertGreater(group.title.fontMetrics().horizontalAdvance(group.title.text()),group.title.width())
            self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
            rects = [QRect(w.mapTo(group,QPoint()),w.size()) for w in (group.grip,group.title,group.remove)]
            for rect in rects:
                self.assertTrue(group.rect().contains(rect),(group.rect(),rect))
            self.assertFalse(any(a.intersects(b) for i,a in enumerate(rects) for b in rects[i+1:]))
            dialog.reject()
        finally:
            self.app.setFont(previous)

    def test_hidden_bound_captions_do_not_force_width_and_open_bound_remains_clickable(self):
        from unittest.mock import patch
        from document_search.ui import condition_row
        constructor = condition_row.ConditionValue
        caption = "Gespeicherte Untergrenze mit ausführlicher Erklärung " * 3
        def value(*args, **kwargs):
            return constructor(*args, **dict(kwargs,empty_label=caption))
        with patch("document_search.ui.condition_row.ConditionValue",side_effect=value):
            dialog = self.dialog((SIZE,PDF))
        dialog.resize(640,450)
        row = dialog.rows()[0]
        spin = row.value.editor
        expected = encode(row.condition())
        button = row.value.empty_button
        button.setToolTip(caption)
        QTest.qWait(40)
        self.assertFalse(button.isVisible())
        self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
        self.assertEqual(button.text(),caption)
        row.value.present.setChecked(False)
        button.setText(caption)
        QTest.qWait(40)
        self.assertTrue(button.isVisible())
        self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
        self.assertEqual(button.text(),caption)
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        self.assertTrue(row.value.present.isChecked())
        self.assertIs(row.value.editor,spin)
        self.assertEqual(encode(row.condition()),expected)

    def test_wide_range_controls_wrap_to_separate_lines_without_recreating_editors(self):
        from PySide6.QtCore import QRect
        dialog = self.dialog((SIZE,PDF))
        dialog.resize(640,450)
        row = dialog.rows()[0]
        first,last = row.value.editor,row.end.content.editor
        first.setMinimumWidth(270)
        last.setMinimumWidth(270)
        QTest.qWait(60)
        self.assertTrue(row.stacked_bounds)
        self.assertGreater(row.end.y(),row.value.y())
        self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
        rects = [QRect(w.mapTo(row,QPoint()),w.size()) for w in (row.value,row.and_label,row.end)]
        for rect in rects:
            self.assertTrue(row.rect().contains(rect),(row.rect(),rect))
        self.assertFalse(any(a.intersects(b) for i,a in enumerate(rects) for b in rects[i+1:]))
        self.assertEqual(row.condition(),SIZE)
        dialog.resize(1450,750)
        QTest.qWait(40)
        dialog.resize(640,450)
        QTest.qWait(40)
        self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(),0)
        self.assertTrue(row.stacked_bounds)
        row.resize(row.one_line_width()+1,row.height())
        self.assertTrue(row.wide)
        self.assertIs(row.value.editor,first)
        self.assertIs(row.end.content.editor,last)


import tests.test_ui as ui_tests
from tests.test_client import hit, page


class AppliedSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def edit(self, accept):
        original = (PDF, {"group":[AUTHOR,TITLE]})
        self.window.nas_filters.set_conditions(original)
        errors = []
        def perform():
            dialog = self.app.activeModalWidget()
            try:
                dialog.resize(1050, 720)
                self.app.processEvents()
                row, group = dialog.entries()
                gesture(dialog, row, group.add_button.mapToGlobal(group.add_button.rect().center()))
                self.assertEqual(dialog.conditions(), ({"group":[AUTHOR,TITLE,PDF]},))
                self.assertEqual(self.window.nas_filters.extra_criteria, original)
                self.assertEqual(self.transport.requests, [])
                if accept:
                    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
            except Exception as error:
                errors.append(error)
            finally:
                if dialog.isVisible():
                    dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
        QTimer.singleShot(20, perform)
        self.window.edit_all_filters()
        self.assertFalse(errors, errors)

    def test_cancel_during_edited_structure_keeps_chips_and_active_query(self):
        self.edit(False)
        self.assertEqual(self.window.nas_filters.extra_criteria, (PDF, {"group":[AUTHOR,TITLE]}))
        self.assertEqual(self.transport.requests, [])

    def test_developer_tools_are_gone_from_the_application(self):
        self.assertFalse(hasattr(self.window, "open_developer"))
        labels = [a.text() for a in self.window.main_tools_menu.actions()]
        self.assertNotIn("Entwicklerwerkzeuge …", labels)
        self.assertNotIn("Sitzungsdauer messen …", labels)
        self.assertEqual(self.transport.requests, [])

    def test_apply_then_search_sends_changed_logic_to_simulated_dsm(self):
        self.edit(True)
        expected = {"group":[AUTHOR,TITLE,PDF]}
        self.assertEqual(self.window.nas_filters.extra_criteria, (expected,))
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText("fixture")
        self.window.start_search()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 10)
        self.assertIn(encode(expected), json.loads(self.transport.requests[0]["criteria_list"]))


if __name__ == "__main__":
    unittest.main()
