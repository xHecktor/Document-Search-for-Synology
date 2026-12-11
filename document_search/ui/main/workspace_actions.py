"""WorkspaceActions: fixed inputs for one application task group."""


from PySide6.QtWidgets import QApplication


from dataclasses import dataclass
from typing import Any

@dataclass
class WorkspaceActionsControls:
    cancel_current: Any
    dialog_parent: Any
    filter_button: Any
    filters: Any
    layout_settings: Any
    preview: Any
    preview_button: Any
    queue_preview: Any
    right_splitter: Any
    search_input: Any
    set_preview_position: Any
    splitter: Any
    table: Any
    width: Any


class WorkspaceActions:
    def __init__(self, controls, preview_state):
        self.controls = controls
        self.preview_state = preview_state

    def focus_filters(self):
        self.controls.filter_button.setChecked(True)
        self.controls.filters.text.setFocus()

    def cycle_focus(self):
        current = QApplication.focusWidget()
        groups = [self.controls.search_input, self.controls.filters, self.controls.table]
        targets = [self.controls.search_input, self.controls.filters.text, self.controls.table]
        if self.controls.preview_button.isChecked():
            groups.append(self.controls.preview)
            widget = self.controls.preview.stack.currentWidget()
            targets.append(widget if widget in {self.controls.preview.text, self.controls.preview.pdf} else self.controls.preview.metadata)
        index = next((i for i, group in enumerate(groups) if current is group or (current and group.isAncestorOf(current))), -1)
        target = targets[(index + 1) % len(targets)]
        if target is self.controls.filters.text:
            self.controls.filter_button.setChecked(True)
        target.setFocus()

    def escape(self):
        popup = getattr(self.controls.dialog_parent, '_help_popup', None)
        if popup is not None and popup.isVisible():
            popup.hide()
            self.controls.search_input.setFocus()
            return
        self.controls.cancel_current()

    def show_preview_details(self):
        self.controls.preview.details_button.setChecked(True)
        self.controls.queue_preview()

    def reset_layout(self):
        for key in ('horizontal', 'layout_right', 'layout_bottom', 'columns', 'visible_columns', 'geometry'):
            self.controls.layout_settings.remove(key)
        from .view import clearable_sort  # Befund K2: auch nach dem Zurücksetzen aufhebbar
        clearable_sort(self.controls.table.horizontalHeader())
        self.controls.filter_button.setChecked(self.controls.width() >= 1100)
        self.controls.set_preview_position('right' if self.controls.width() >= 1500 else 'bottom')
        self.controls.splitter.setSizes([240, max(240, self.controls.splitter.width() - 246)])
        self.controls.right_splitter.setSizes([max(240, self.controls.right_splitter.width() - 646), 640] if self.preview_state.preview_position == 'right' else [500, 280])
