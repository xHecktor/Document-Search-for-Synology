"""Widget-preserving structure edits in the existing CriteriaDialog.

Only positions enter the bounded undo history. All values, original compatibility
markers, native editor undo buffers and directory choices stay in their widgets.
"""
from .kit import Button, CheckBox, TextField

from .theme import set_enabled

from contextlib import contextmanager
from dataclasses import replace
from PySide6.QtCore import QObject, QEvent, Qt
from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QWidget

from ..search import criteria_structure as structure
from ..search.condition_text import condition_sentence
from ..search.criteria import complement
from ..errors import ConfigurationError
from .condition_row import ConditionRow, OrGroup, default_condition
from .criteria_drag import CriteriaDrag, DragGrip
from .criteria_summary import CriteriaSummary, StructureHistoryButton

HISTORY_LIMIT = 32


class FocusGuard(QObject):
    def eventFilter(self, watched, event):
        # Reparenting a row must not interpret half-entered spin/date text.
        return event.type() == QEvent.Type.FocusOut or (isinstance(watched, QAbstractSpinBox) and event.type() == QEvent.Type.Show)


@contextmanager
def preserve_focus(dialog):
    focus = QApplication.focusWidget()
    line = focus if isinstance(focus, TextField) else (focus.lineEdit() if isinstance(focus, QAbstractSpinBox) else None)
    cursor = (line.cursorPosition(), line.selectionStart(), len(line.selectedText())) if line else None
    guard = FocusGuard(dialog)
    watched, widget = [], focus
    while widget is not None and widget is not dialog:
        widget.installEventFilter(guard)
        watched.append(widget)
        widget = widget.parentWidget()
    try:
        yield
    finally:
        if focus is not None and focus.isVisibleTo(dialog):
            focus.setFocus(Qt.FocusReason.OtherFocusReason)
            if line is not None:
                position, start, length = cursor
                if start >= 0:
                    line.setSelection(start + length if position == start else start, -length if position == start else length)
                else:
                    line.setCursorPosition(position)
        for widget in watched:
            widget.removeEventFilter(guard)
        guard.deleteLater()


class FilterEditor:
    def __init__(self, dialog):
        self.dialog = dialog
        self.widgets, self.next_key = {}, 1
        self.past, self.future = [], []
        self.parking = QWidget(dialog)
        self.parking.hide()
        self.drag = CriteriaDrag(self)
        for entry in dialog.entries():
            if isinstance(entry, OrGroup):
                members = entry.rows()
                for row in members:
                    entry.detach(row)
                self.adopt_group(entry)
                for row in members:
                    self.adopt_row(row)
                    entry.attach(row)
                    row.selection.hide()
                    row.update_minimum()
                entry.update_exclusion()
            else:
                self.adopt_row(entry)
        self.undo_button = StructureHistoryButton()
        self.redo_button = StructureHistoryButton(redo=True)
        self.undo_button.setAccessibleName("Strukturänderung rückgängig machen")
        self.redo_button.setAccessibleName("Strukturänderung wiederholen")
        self.undo_button.clicked.connect(self.undo)
        self.redo_button.clicked.connect(self.redo)
        dialog.add_layout.addWidget(self.undo_button)
        dialog.add_layout.addWidget(self.redo_button)
        self.group_button = Button("ODER-Gruppe bilden")
        self.group_button.setAccessibleName("Markierte Bedingungen als ODER-Gruppe verbinden")
        self.group_button.setToolTip("Markierte Bedingungen als ODER-Gruppe verbinden")
        self.group_button.clicked.connect(self.group_selected)
        dialog.add_layout.addWidget(self.group_button)
        self.summary = CriteriaSummary(dialog)
        dialog.layout().insertWidget(dialog.layout().count() - 1, self.summary)
        self.update_controls()
        self.update_summary()

    def register(self, widget):
        widget.structure_key = self.next_key
        self.widgets[self.next_key] = widget
        self.next_key += 1
        widget.structural_actions = lambda: self.actions(widget)
        widget.grip = DragGrip(widget, self.drag, widget.structure_key, isinstance(widget, OrGroup))
        return widget.structure_key

    def adopt_row(self, row):
        self.register(row)
        # Compact minimums are set before the first native combo measurement;
        # preferred widths still show full labels when the layout has room.
        from .filter_picker import field_hint
        def update_field_tip(*_):
            hint = field_hint(row.field.currentData())
            row.field.setToolTip(getattr(row, "reason", row.field.currentText() + ("\n" + hint if hint else "")))
        update_field_tip()
        row.field.currentIndexChanged.connect(update_field_tip)
        row.operator.setToolTip(row.operator.currentText())
        if hasattr(row, "status_changed"):
            row.status_changed.connect(lambda *_: row.operator.setToolTip(row.operator.currentText()))
        row.selection = CheckBox()
        row.selection.setAccessibleName("Bedingung für eine ODER-Gruppe markieren")
        row.selection.setToolTip("Für gemeinsame ODER-Gruppe markieren.")
        row.selection.setAccessibleDescription("Mehrere Bedingungen markieren, um sie zu einer ODER-Gruppe zusammenzufassen.")
        row.selection.toggled.connect(self.update_controls)
        row.row.insertWidget(0, row.selection)
        row.row.insertWidget(0, row.grip)
        row.selection.setVisible(not row.in_group and getattr(row, "groupable", True))
        set_enabled(row.selection, getattr(row, "groupable", True), 'Diese Bedingung ist nicht einzeln änderbar.')
        if not getattr(row,"groupable",True):
            row.selection_placeholder=QWidget(row)
            row.selection_placeholder.setToolTip("Nicht gruppierbar. "+row.reason)
            row.selection_placeholder.setFixedSize(row.selection.sizeHint())
            row.row.insertWidget(1,row.selection_placeholder)
        if not getattr(row, "groupable", True):
            row.selection.setToolTip(row.reason)
        row.equalize()
        row.update_minimum()
        return row

    def adopt_group(self, group):
        self.register(group)
        group.managed = True
        group.member_adder = lambda condition=None: self.add_alternative(group, condition)
        group.member_remover = self.remove
        group.head.insertWidget(0, group.grip)
        group.negation_setter = lambda value: self.set_negated(group, value)
        group.set_negated(group.negated, explicit=group.explicit_negated)
        return group

    def new_group(self):
        return self.adopt_group(self.dialog.make_group([]))

    def state(self):
        return tuple(structure.Group(entry.structure_key, tuple(row.structure_key for row in entry.rows()), entry.negated, entry.explicit_negated)
                     if isinstance(entry, OrGroup) else entry.structure_key for entry in self.dialog.entries())

    def apply(self, state):
        structure.validate(state)
        dialog = self.dialog
        live = {key for item in state for key in ((item.key, *item.rows) if isinstance(item, structure.Group) else (item,))}
        scroll = dialog.scroll.verticalScrollBar().value()
        with preserve_focus(dialog):
            dialog.setUpdatesEnabled(False)
            try:
                for entry in dialog.entries():
                    dialog.list_layout.removeWidget(entry)
                    if isinstance(entry, OrGroup):
                        for row in entry.rows():
                            entry.detach(row)
                for key, widget in self.widgets.items():
                    if key not in live:
                        widget.hide()
                        widget.setParent(self.parking)
                dialog._entries = []
                for index, entry in enumerate(state):
                    if isinstance(entry, structure.Group):
                        widget = self.widgets[entry.key]
                        widget.set_negated(entry.negated, explicit=entry.explicit_negated)
                        for key in entry.rows:
                            row = self.widgets[key]
                            widget.attach(row)
                            row.selection.setChecked(False)
                            row.selection.hide()
                            row.update_minimum()
                            row.show()
                        widget.update_exclusion()
                    else:
                        widget = self.widgets[entry]
                        widget.in_group = False
                        widget.selection.setVisible(getattr(widget, "groupable", True))
                        widget.update_minimum()
                    dialog._entries.append(widget)
                    dialog.list_layout.insertWidget(index, widget)
                    widget.show()
                dialog.list_layout.activate()
            finally:
                dialog.setUpdatesEnabled(True)
        dialog.scroll.verticalScrollBar().setValue(scroll)
        dialog.update_count()
        self.update_controls()

    def commit(self, after, label):
        before = self.state()
        if before == after:
            return False
        self.apply(after)
        self.past.append((before, after, label))
        self.past = self.past[-HISTORY_LIMIT:]
        self.future.clear()
        self.collect()
        self.update_controls()
        return True

    def collect(self):
        states = [self.state()] + [state for command in self.past + self.future for state in command[:2]]
        used = {key for state in states for entry in state for key in ((entry.key, *entry.rows) if isinstance(entry, structure.Group) else (entry,))}
        for key in set(self.widgets) - used:
            widget = self.widgets.pop(key)
            widget.deleteLater()

    def undo(self):
        if self.past and not self.drag.active:
            command = self.past.pop()
            self.apply(command[0])
            self.future.append(command)
            self.update_controls()

    def redo(self):
        if self.future and not self.drag.active:
            command = self.future.pop()
            self.apply(command[1])
            self.past.append(command)
            self.update_controls()

    def update_controls(self, *_):
        if not hasattr(self, "undo_button"):
            return
        set_enabled(self.undo_button, bool(self.past), 'Es gibt keine Änderung zum Rückgängigmachen.')
        set_enabled(self.redo_button, bool(self.future), 'Es gibt keine Änderung zum Wiederholen.')
        undo = "Rückgängig: " + self.past[-1][2] if self.past else "Rückgängig: Keine Strukturänderung"
        redo = "Wiederholen: " + self.future[-1][2] if self.future else "Wiederholen: Keine Wiederholung"
        self.undo_button.setToolTip(undo + " (Strg+Z)")
        self.redo_button.setToolTip(redo + " (Strg+Umschalt+Z / Strg+Y)")
        self.undo_button.setAccessibleName(self.undo_button.toolTip())
        self.redo_button.setAccessibleName(self.redo_button.toolTip())
        selected = [entry for entry in self.dialog.entries() if isinstance(entry, ConditionRow) and entry.selection.isChecked()]
        set_enabled(self.group_button, 2 <= len(selected) <= 8, 'Zwei bis acht passende Bedingungen auswählen.')
        reason = "Mindestens zwei Bedingungen markieren." if len(selected) < 2 else "Höchstens acht Bedingungen je ODER-Gruppe." if len(selected) > 8 else f"{len(selected)} markierte Bedingungen verbinden."
        self.group_button.setToolTip("Mehrere Bedingungen markieren, um sie zu einer ODER-Gruppe zusammenzufassen.\n" + reason)
        self.group_button.setAccessibleDescription(reason)

    def update_summary(self):
        try:
            parts = []
            for condition in self.dialog.conditions():
                if "group" in condition:
                    text = "(" + " ODER ".join(condition_sentence(dict(member), self.dialog.directory) for member in condition["group"]) + ")"
                    parts.append(("NICHT " if condition.get("negated") else "") + text)
                else:
                    parts.append(condition_sentence(condition, self.dialog.directory))
            if hasattr(self.dialog, "summary_suffix"):
                parts.extend(self.dialog.summary_suffix())
            text = "Gesucht wird mit: " + (" UND ".join(parts) or "keinen zusätzlichen Suchfilter")
        except (ValueError, TypeError, ArithmeticError, ConfigurationError):
            text = "Gesucht wird mit: Eingabe noch unvollständig."
        self.summary.set_text(text)

    def attempt(self, operation, label):
        try:
            return self.commit(operation(), label)
        except structure.StructureError as error:
            self.dialog.show_hint(str(error))
            self.collect()
            return False

    def check_move(self, key, parent):
        widget = self.widgets[key]
        if parent is not None and not getattr(widget, "groupable", True):
            raise structure.StructureError(widget.reason)

    def move(self, key, parent, index):
        try:
            self.check_move(key, parent)
        except structure.StructureError as error:
            self.dialog.show_hint(str(error))
            return False
        top, member = structure.locate(self.state(), key)
        source = self.state()[top]
        if member is not None and source.negated and parent != source.key:
            self.dialog.show_hint("Ausgeschlossene Gruppe zuerst auflösen; dabei bleiben die einzelnen Ausschlüsse erhalten.")
            return False
        return self.attempt(lambda: structure.move(self.state(), key, index, parent), "Bedingung oder Gruppe verschieben")

    def remove(self, widget):
        top, member = structure.locate(self.state(), widget.structure_key)
        group = self.dialog.entries()[top]
        if member is not None and group.negated and len(group.rows()) == 2:
            remaining = next(row for row in group.rows() if row is not widget)
            return self.expand_exclusion(group, [remaining], "Alternative entfernen und verbleibenden Ausschluss erhalten")
        return self.attempt(lambda: structure.remove(self.state(), widget.structure_key), "Bedingung oder Gruppe entfernen")

    def clear(self):
        self.commit((), "Alle Bedingungen entfernen")

    def add(self, condition=None):
        if condition and "group" in condition:
            group = self.add_group(condition["group"])
            if group is not None:
                self.set_negated(group, condition.get("negated", False), explicit="negated" in condition)
            return group
        row = self.dialog.make_row(condition)
        if row is None:
            return None
        self.adopt_row(row)
        self.attempt(lambda: structure.insert(self.state(), row.structure_key, len(self.dialog.entries())), "Bedingung hinzufügen")
        return row

    def add_group(self, members=None):
        members = list(members) if members is not None else [default_condition(), default_condition()]
        if not 2 <= len(members) <= 8 or len(self.dialog.rows()) + len(members) > structure.MAX_ROWS:
            self.dialog.show_hint("ODER-Gruppen brauchen 2 bis 8 Bedingungen; insgesamt höchstens 64.")
            return None
        group = self.new_group()
        rows = [self.adopt_row(self.dialog.make_row(dict(member))) for member in members]
        entry = structure.Group(group.structure_key, tuple(row.structure_key for row in rows))
        self.attempt(lambda: structure.insert(self.state(), entry, len(self.dialog.entries())), "ODER-Gruppe hinzufügen")
        return group

    def add_alternative(self, group, condition=None):
        if len(group.rows()) >= 8:
            self.dialog.show_hint("Eine ODER-Gruppe hat höchstens 8 Bedingungen.")
            return None
        last = group.rows()[-1].condition()
        row = self.dialog.make_row(condition or default_condition(last["field"], last["operator"]))
        if row is None:
            return None
        self.adopt_row(row)
        self.attempt(lambda: structure.insert(self.state(), row.structure_key, len(group.rows()), group.structure_key), "Alternative hinzufügen")
        return row

    def convert(self, row):
        if not getattr(row, "groupable", True):
            self.dialog.show_hint(row.reason)
            return
        extra = self.dialog.make_row(default_condition(row.condition()["field"], row.condition()["operator"]))
        if extra is None:
            return
        self.adopt_row(extra)
        group = self.new_group()
        def operation():
            top, _ = structure.locate(self.state(), row.structure_key)
            extended = structure.insert(self.state(), extra.structure_key, top + 1)
            return structure.group(extended, (row.structure_key, extra.structure_key), group.structure_key)
        self.attempt(operation, "Bedingung in ODER-Gruppe umwandeln")

    def group_selected(self):
        keys = [entry.structure_key for entry in self.dialog.entries() if isinstance(entry, ConditionRow) and entry.selection.isChecked()]
        if not 2 <= len(keys) <= 8:
            self.dialog.show_hint("Mindestens zwei Bedingungen markieren." if len(keys) < 2 else "Eine ODER-Gruppe hat höchstens acht Bedingungen.")
            return
        group = self.new_group()
        self.attempt(lambda: structure.group(self.state(), keys, group.structure_key), "Markierte Bedingungen gruppieren")

    def dissolve(self, group):
        if group.negated:
            return self.expand_exclusion(group, group.rows(), "Ausgeschlossene Gruppe in einzelne UND-Ausschlüsse auflösen")
        self.attempt(lambda: structure.dissolve(self.state(), group.structure_key), "ODER-Gruppe auflösen")

    def set_negated(self, group, value, *, explicit=True):
        before = self.state()
        after = tuple(replace(entry, negated=value, explicit_negated=explicit)
                      if isinstance(entry, structure.Group) and entry.key == group.structure_key else entry
                      for entry in before)
        self.commit(after, "ODER-Gruppe ausschließen" if value else "Gruppenausschluss entfernen")

    def expand_exclusion(self, group, members, label):
        try:
            conditions = [complement(row.condition()) for row in members]
        except ConfigurationError as error:
            self.dialog.show_hint(str(error))
            return False
        # These replace existing members, so a full 64-row draft still fits.
        # commit()/structure.validate() checks the resulting row count atomically.
        rows = [self.adopt_row(self.dialog.make_row(condition, replacement=True)) for condition in conditions]
        top, _ = structure.locate(self.state(), group.structure_key)
        after = self.state()[:top] + tuple(row.structure_key for row in rows) + self.state()[top+1:]
        return self.commit(after, label)

    def actions(self, widget):
        top, member = structure.locate(self.state(), widget.structure_key)
        actions = []
        if isinstance(widget, ConditionRow) and member is None:
            actions.append(("In ODER-Gruppe umwandeln", lambda: self.convert(widget)))
        parent = self.dialog.entries()[top].structure_key if member is not None else None
        position = member if member is not None else top
        length = len(self.dialog.entries()[top].rows()) if member is not None else len(self.dialog.entries())
        if position:
            actions.append(("Nach oben verschieben", lambda: self.move(widget.structure_key, parent, position-1)))
        if position + 1 < length:
            actions.append(("Nach unten verschieben", lambda: self.move(widget.structure_key, parent, position+2)))
        if isinstance(widget, OrGroup):
            actions.append(("Gruppe auflösen", lambda: self.dissolve(widget)))
        elif getattr(widget, "groupable", True):
            for index, group in enumerate(self.dialog.entries()):
                if isinstance(group, OrGroup) and group.structure_key != parent:
                    actions.append((f"In ODER-Gruppe {index+1} verschieben", lambda g=group: self.move(widget.structure_key, g.structure_key, len(g.rows()))))
            if parent is not None:
                actions.append(("Aus ODER-Gruppe herauslösen", lambda: self.move(widget.structure_key, None, top+1)))
        return actions
