"""One typed NAS editor for all 28 known fields; changes commit only on accept.

The list shows the logic as structure (round 3): the top level is always AND
and named once, an OR group is a framed block of rows. Only the list scrolls;
every button stays outside it.
"""
from .kit import ScrollPane
from .kit import Button, Choice, TextArea, TextField
from .layout_items import delete_layout_item

from .theme import set_margins, set_spacing

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QAbstractSpinBox, QApplication, QHBoxLayout, QLabel, QLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
from document_search.ui.message_dialog import MessageBox
from .kit import Section, Hint
from .dialog_kit import StandardButtons,dialog_layout,section as content_section
from ..search.criteria import FIELDS, MAX_GROUP, compile_criteria, field_name
from ..search import operator_status
from ..errors import SearchError
from .condition_row import (  # noqa: F401  (re-exported for callers and tests)
    FREQUENT,
    LAST_DAYS,
    OWN_LABELS,
    SEPARATOR,
    timed_label,
    ConditionRow,
    DaysValue,
    EndValue,
    OrGroup,
    default_condition,
    operator_choices,
    own_label,
)
from .geometry import available_geometry
from .flow_layout import FlowLayout
from ..search.criteria_structure import MAX_ROWS


class CriteriaDialogTexts(QObject):
    pass


class HintArea(ScrollPane):
    """A bounded hint region; wrapped text never paints into the summary below."""
    def fit_text(self):
        if self.widget() is not None:
            self.widget().setMinimumHeight(max(0, self.widget().heightForWidth(max(1, self.viewport().width()))))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_text()


class CriteriaButtonBar(StandardButtons):
    """Existing standard actions rendered by the kit ButtonRow."""


class CriteriaDialog(QDialog):
    directory_requested = Signal()

    def __init__(
        self,
        conditions,
        parent=None,
        *,
        directory=None,
        known=None,
        fields=None,
        single=False,
        anchor=None,
        settings=None,
        technical=False,
    ):
        super().__init__(parent)
        self.directory, self.known = dict(directory or {}), known or {}
        self.fields = set(FIELDS)  # The UI always exposes the complete shared catalog.
        self.single = single
        self.settings = settings
        self.technical = technical
        self.native_view = False
        self.directory_pending = False
        self.wanted_lists = set()
        self.ready = False  # no request before the caller connected the signal
        self._entries = []
        self.interaction = None
        self.setWindowTitle(CriteriaDialogTexts.tr("Search filter") if single else CriteriaDialogTexts.tr("All search filters"))
        available = available_geometry(self)
        self.compact_filter_summary = available.height() < 500
        outer=dialog_layout(self)
        self.view_selector = Choice()
        self.view_selector.addItems([CriteriaDialogTexts.tr("Graphical editor"), CriteriaDialogTexts.tr("Technical Synology view")])
        self.native_preview = TextArea()
        self.native_preview.setReadOnly(True)
        self.native_preview.setAccessibleName(CriteriaDialogTexts.tr("Actually encoded criteria_list"))
        self.native_preview.setMaximumHeight(110)
        self.native_preview.hide()
        if not single:
            outer.addWidget(self.view_selector)
        else:
            self.view_selector.hide()
        self.view_selector.currentIndexChanged.connect(self.switch_view)
        self.title = QLabel(CriteriaDialogTexts.tr("Results meet all of the following conditions"))
        self.title.setWordWrap(True)
        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        if not single:
            self.list_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        set_margins(self.list_layout, 'flat')
        self.list_layout.addStretch()
        if single:
            single_section=Section(CriteriaDialogTexts.tr('Condition'));single_section.add(self.container);outer.addWidget(single_section)
            self.scroll = None
        else:
            outer.addWidget(self.title)
            self.scroll = ScrollPane(surface='window')
            self.scroll.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.scroll.setWidgetResizable(True)
            # Qt's default 70-pixel scroll-area hint otherwise forces the
            # entire dialog past 360 pixels with large native Windows fonts.
            self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            # Rows wrap instead of scrolling sideways.
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
            self.scroll.setWidget(self.container)
            # Only the list scrolls; every button stays outside (round 2, 3.4).
            outer.addWidget(self.scroll, 1)
        row = FlowLayout(spacing=4)
        self.add_layout = row
        self.add_button = Button(CriteriaDialogTexts.tr("+ Condition"))
        self.add_button.setToolTip(CriteriaDialogTexts.tr("Another condition that must also apply"))
        self.add_button.clicked.connect(lambda: self.add())
        self.add_group_button = Button(CriteriaDialogTexts.tr("+ OR group"))
        self.add_group_button.setToolTip(CriteriaDialogTexts.tr("Block of conditions, at least one of which must apply"))
        self.add_group_button.clicked.connect(lambda: self.add_group())
        row.addWidget(self.add_button)
        row.addWidget(self.add_group_button)
        outer.addLayout(row)
        if single:
            self.add_button.hide()
            self.add_group_button.hide()
        self.status_hint = QLabel()
        self.status_hint.setWordWrap(True)
        self.status_hint.hide()
        self.status_scroll = HintArea()
        self.status_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.status_scroll.setWidgetResizable(True)
        self.status_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.status_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.status_scroll.setWidget(self.status_hint)
        self.status_scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.status_scroll.setAccessibleName(CriteriaDialogTexts.tr("Read the complete filter hint"))
        self.status_scroll.hide()
        if self.compact_filter_summary and not single:
            self.list_layout.insertWidget(self.list_layout.count() - 1, self.status_scroll)
        else:
            outer.addWidget(self.status_scroll)
        # "heic, webp and svg do not count as Image at Synology." (round 2, 3.5)
        self.gap_row = QWidget()
        gap_layout = QHBoxLayout(self.gap_row)
        set_margins(gap_layout, 'flat')
        self.gap_hint = QLabel()
        self.gap_hint.setWordWrap(True)
        #: Button: add the missing extensions to the Synology category.
        self.gap_button = Button(CriteriaDialogTexts.tr("add"))
        self.gap_button.setToolTip(
            CriteriaDialogTexts.tr("Forms an OR group of the Synology category and these extensions.")
        )
        self.gap_button.clicked.connect(self.supplement_gaps)
        gap_layout.addWidget(self.gap_hint, 1)
        gap_layout.addWidget(self.gap_button)
        self.gap_row.hide()
        outer.addWidget(self.gap_row)
        self.supplement = None
        self.count_label = QLabel()
        self.count_label.setWordWrap(True)
        outer.addWidget(self.count_label)
        self.count_label.setVisible(not self.compact_filter_summary)
        outer.addWidget(self.native_preview)
        button_type = CriteriaButtonBar
        buttons = button_type(
            QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Reset
        )
        buttons.button(QDialogButtonBox.StandardButton.Reset).setText(CriteriaDialogTexts.tr("Remove all"))
        buttons.button(QDialogButtonBox.StandardButton.Apply).setText(CriteriaDialogTexts.tr("Apply"))
        buttons.button(QDialogButtonBox.StandardButton.Apply).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Apply).set_primary(True)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.validate)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(CriteriaDialogTexts.tr("Cancel"))
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Reset).clicked.connect(self.reset)
        outer.addWidget(buttons)
        self.buttons = buttons
        self.update_timer = QTimer(self)
        self.update_timer.setSingleShot(True)
        self.update_timer.setInterval(120)
        self.update_timer.timeout.connect(self.update_count)
        self.load(conditions)
        if not single:
            from .criteria_interaction import FilterEditor
            self.interaction = FilterEditor(self)
            self.build_views(outer)
        if single:
            self.count_label.hide()
            self.buttons.button(QDialogButtonBox.StandardButton.Reset).hide()
            self.adjustSize()
            self.place_at(anchor, available)
            QTimer.singleShot(0, self, self.focus_value)
        else:
            self.fit_size(available)
        # Ask for user/group names only after the caller connected the signal.
        QTimer.singleShot(0, self, self.become_ready)  # dropped with the dialog

    def showEvent(self, event):
        super().showEvent(event)
        # QDialogButtonBox resets its default while acquiring a dialog parent.
        # Set it after adoption/show, so Return in a value really applies it.
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setDefault(True)

    def focus_value(self):
        if self.isVisible():self.activateWindow()
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).setDefault(True)
        if self.rows():
            value = self.rows()[0].value
            editor = getattr(value, "editor", value)
            editor.setFocus()
            if hasattr(editor, "selectAll"):
                editor.selectAll()

    def build_views(self, outer):
        """One window, two complete presentations of the same validated rows."""
        from PySide6.QtGui import QFontDatabase
        graphical=Section(self.title.text());graphical.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        graphical_layout=graphical.content
        items = [outer.takeAt(0) for _ in range(outer.count())]
        for item in items:
            widget = item.widget()
            if widget in (self.view_selector, self.native_preview, self.buttons, self.title):
                if widget is self.title:widget.hide()
                delete_layout_item(item);continue
            if widget is not None:
                graphical_layout.addWidget(widget, 1 if widget is self.scroll else 0)
                delete_layout_item(item)
            elif item.layout() is not None:
                row = item.layout()
                row.setParent(None)
                graphical_layout.addLayout(row)
            else:
                graphical_layout.addItem(item)
        self.views = QWidget()
        views_layout = QVBoxLayout(self.views)
        set_margins(views_layout, 'flat')
        set_spacing(views_layout, compact=True)
        self.graphical_view = graphical
        views_layout.addWidget(graphical)
        technical=Section(CriteriaDialogTexts.tr('Synology code'));technical.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        technical_layout=technical.content
        explanation = Hint(
            CriteriaDialogTexts.tr("Metadata filter (criteria_list); no search field syntax. Edit in the graphical editor.")
        )
        explanation.setWordWrap(True)
        technical_layout.addWidget(explanation)
        self.native_preview.setMaximumHeight(16777215)
        self.native_preview.setLineWrapMode(TextArea.LineWrapMode.NoWrap)
        from .theme import fixed_font
        font = fixed_font(self)
        self.native_preview.setFont(font)
        self.native_preview.show()
        technical_layout.addWidget(self.native_preview, 1)
        self.copy_native = Button(CriteriaDialogTexts.tr("Copy Synology code"))
        self.copy_native.clicked.connect(lambda: QApplication.clipboard().setText(self.native_preview.toPlainText()))
        technical.add_action(self.copy_native)
        self.code_view = technical
        views_layout.addWidget(technical)
        technical.hide()
        outer.addWidget(self.view_selector)
        outer.addWidget(self.views, 1)
        outer.addWidget(self.buttons)
        self.view_selector.setItemText(1, CriteriaDialogTexts.tr("Synology code (read-only view)"))

    def become_ready(self):
        self.ready = True
        self.request_directory()

    # ----- size and position --------------------------------------------------

    def fit_size(self, available):
        """Room for at least three rows and every button; at most 85 % of the screen."""
        probe = ConditionRow(default_condition())
        row_height = probe.sizeHint().height() + self.list_layout.spacing()
        control_height = max(probe.field.sizeHint().height(), probe.operator.sizeHint().height())
        probe.deleteLater()
        rows = max(3, len(self.rows()))
        # Three rows are a preferred initial size, not a permanent constraint:
        # a window on a large screen must still be resizable to 640 x 360.
        self.scroll.setMinimumHeight(
            control_height + 2 * self.scroll.frameWidth() if self.compact_filter_summary else 0
        )
        hint = self.sizeHint()
        # The rows decide the width: no horizontal scrolling where space allows.
        content = self.container.sizeHint().width()
        content += 2 * self.scroll.frameWidth() + self.style().pixelMetric(
            self.style().PixelMetric.PM_ScrollBarExtent
        ) + self.layout().contentsMargins().left() + self.layout().contentsMargins().right()
        width = min(max(hint.width(), content), int(available.width() * 0.85))
        # The scroll area's Ignored policy excludes its content from hint.
        # Reserve actual row space explicitly instead of opening a zero-height
        # viewport when informational lines are compact or moved into the list.
        height = min(hint.height() + rows * row_height, int(available.height() * 0.85))
        stored = self.settings.value("criteria_dialog/size") if self.settings else None
        if stored is not None and hasattr(stored, "width"):
            width = min(max(stored.width(), hint.width()), int(available.width() * 0.85))
            height = min(max(stored.height(), hint.height() + row_height), int(available.height() * 0.85))
        self.resize(width, height)

    def place_at(self, anchor, available):
        if anchor is None:
            return
        point = anchor.mapToGlobal(anchor.rect().bottomLeft())
        x = max(available.left(), min(point.x(), available.right() - self.width()))
        y = point.y() + 2
        if y + self.height() > available.bottom():
            y = max(available.top(), anchor.mapToGlobal(anchor.rect().topLeft()).y() - self.height() - 2)
        self.move(x, y)

    def done(self, result):
        if self.interaction:
            self.interaction.drag.cancel()
        if self.settings is not None and not self.single:
            self.settings.setValue("criteria_dialog/size", self.size())
        super().done(result)

    # ----- structure ----------------------------------------------------------

    def entries(self):
        """Top-level entries in order: ConditionRow and OrGroup."""
        return list(self._entries)

    def rows(self):
        """Every ConditionRow in reading order, group members included."""
        found = []
        for entry in self._entries:
            found += entry.rows() if isinstance(entry, OrGroup) else [entry]
        return found

    def make_row(self, condition=None, removable=True, *, replacement=False):
        if not replacement and len(self.rows()) >= MAX_ROWS:
            self.show_hint(CriteriaDialogTexts.tr("At most %1 conditions.").replace("%1", str(MAX_ROWS)))
            return None
        row = ConditionRow(
            condition,
            directory=self.directory,
            known=self.known,
            technical=self.technical,
            removable=removable and not self.single,
            compact=not self.single,
        )
        row.changed.connect(self.schedule_update)
        row.status_changed.connect(self.show_status)
        row.identity_selected.connect(self.want_directory)
        row.remove_requested.connect(self.remove_entry)
        row.group_requested.connect(self.convert_to_group)
        # The row announced its status and identity list while being built.
        self.show_status(row.field.currentData(), row.operator.currentData())
        if FIELDS[row.field.currentData()][1] == "identity":
            self.want_directory(
                "users" if row.field.currentData() == "SYNOMDOwnerUserID" else "groups"
            )
        self.label_native_row(row)
        return row

    def place(self, entry, index=None):
        index = len(self._entries) if index is None else index
        self._entries.insert(index, entry)
        self.list_layout.insertWidget(index, entry)
        self.schedule_update()

    def add(self, condition=None):
        """Append a condition or, for {"group": [...]}, an OR group."""
        if self.interaction:
            return self.interaction.add(condition)
        if condition and "group" in condition:
            group = self.add_group([dict(m) for m in condition["group"]])
            if group is not None:
                group.set_negated(condition.get("negated", False), explicit="negated" in condition)
            return group
        row = self.make_row(dict(condition) if condition else None)
        if row is not None:
            self.place(row)
        return row

    def make_group(self, members):
        if len(self.rows()) + len(members) > MAX_ROWS:
            self.show_hint(CriteriaDialogTexts.tr("At most %1 conditions.").replace("%1", str(MAX_ROWS)))
            return None
        group = OrGroup(members, row_factory=self.make_row)
        group.changed.connect(self.schedule_update)
        group.status_changed.connect(self.show_status)
        group.identity_selected.connect(self.want_directory)
        group.remove_requested.connect(self.remove_entry)
        group.dissolve_requested.connect(self.dissolve)
        group.limit_reached.connect(
            lambda: self.show_hint(
                CriteriaDialogTexts.tr("An OR group has at most %1 conditions.").replace("%1", str(MAX_GROUP))
            )
        )
        return group

    def add_group(self, members=None):
        if self.interaction:
            return self.interaction.add_group(members)
        members = members or [default_condition(), default_condition()]
        group = self.make_group(members)
        if group is not None:
            self.place(group)
        return group

    def remove_entry(self, entry):
        if self.interaction:
            return self.interaction.remove(entry)
        if entry in self._entries:
            self._entries.remove(entry)
            self.list_layout.removeWidget(entry)
            entry.deleteLater()
        self.schedule_update()

    def convert_to_group(self, row):
        """ "In ODER-Gruppe umwandeln": the row plus an empty alternative."""
        if self.interaction:
            return self.interaction.convert(row)
        if row not in self._entries:
            return
        index = self._entries.index(row)
        first = row.condition()
        group = self.make_group([first, default_condition(first["field"], first["operator"])])
        if group is None:
            return
        self.remove_entry(row)
        self.place(group, index)

    def dissolve(self, group, remaining=None):
        """A group with one member left becomes a plain row at the same place."""
        if self.interaction:
            return self.interaction.dissolve(group)
        index = self._entries.index(group)
        group.detach(remaining)  # its own remove_requested → remove_entry stays connected
        self.remove_entry(group)
        self.place(remaining, index)

    def load(self, conditions):
        for item in conditions:
            self.add(dict(item))
        if self.single and not self._entries:
            self.add()
        self.update_count()

    def reset(self):
        if self.interaction:
            self.interaction.clear()
            return
        for entry in list(self._entries):
            self.remove_entry(entry)
        self.update_count()

    # ----- user and group names on demand (round 3, phase 4) -------------------

    def want_directory(self, name):
        self.wanted_lists.add(name)
        self.request_directory()

    def request_directory(self):
        missing = {name for name in self.wanted_lists if not self.directory.get(name)}
        if missing and self.ready and not self.directory_pending:
            self.directory_pending = True
            self.directory_requested.emit()

    def refresh_directory(self, directory):
        """Only the choice lists of identity rows change; other input stays."""
        self.directory = dict(directory or {})
        self.directory_pending = False
        rows = self.rows() if not self.interaction else [widget for widget in self.interaction.widgets.values() if isinstance(widget, ConditionRow)]
        for row in rows:
            row.set_directory(self.directory)
        if self.interaction:
            self.interaction.update_summary()

    # ----- hints --------------------------------------------------------------

    def schedule_update(self, *args):
        self.update_gap_hint()
        self.update_timer.start()

    def show_hint(self, text):
        self.status_hint.setText(text)
        self.status_hint.setVisible(bool(text))
        # Evidence and validation hints must not force a small, high-DPI window
        # taller than the screen. Full text stays scrollable, selectable by AT
        # and available as tooltip; this does not truncate the stored hint.
        self.status_hint.setAccessibleDescription(text)
        self.status_hint.setToolTip(text)
        self.status_scroll.setToolTip(text)
        self.status_scroll.setFixedHeight(self.status_hint.fontMetrics().lineSpacing() * (1 if self.compact_filter_summary else 3) + 8)
        self.status_scroll.fit_text()
        self.status_scroll.setVisible(bool(text))

    def show_status(self, field, operator):
        if not operator:
            return
        tip = operator_status.hint(field, "range" if operator == LAST_DAYS else operator)
        self.show_hint(
            #: %1 is a property, %2 the status of its comparison, %3 a note about the checks.
            CriteriaDialogTexts.tr("%1: %2. %3")
            .replace("%1", field_name(field)).replace("%2", tip).replace("%3", operator_status.active_note())
            if tip
            else ""
        )

    def category_gaps(self):
        """(row, category, gaps) of the first Synology category row with gaps."""
        from ..search.facets import synology_gaps

        for row in self.rows():
            if row.field.currentData() == "SYNOMDExtension" and row.operator.currentData() == "synology":
                value = row.value.text()
                gaps = synology_gaps(value)
                if gaps:
                    return row, value, gaps
        return None

    def update_gap_hint(self, *args):
        from ..search.condition_text import gap_sentence

        found = self.category_gaps()
        if not found:
            self.gap_row.hide()
            return
        row, value, gaps = found
        sentence = gap_sentence(gaps, value)
        if not self.single:
            #: %1 names the missing extensions; the quotes name a button and a comparison.
            sentence = CriteriaDialogTexts.tr("%1 Add them with “+ OR group” and “Specific extensions …”.").replace(
                "%1", sentence
            )
        self.gap_hint.setText(sentence)
        self.gap_button.setVisible(self.single)
        self.gap_row.show()

    def supplement_gaps(self):
        found = self.category_gaps()
        if found:
            self.supplement = found
            self.validate()

    def update_count(self):
        rows = len(self.rows())
        groups = sum(isinstance(e, OrGroup) for e in self._entries)
        text = CriteriaDialogTexts.tr("%n condition(s)", "", rows)
        if groups:
            #: Count of conditions, then count of OR groups.
            text = CriteriaDialogTexts.tr("%1 · %2").replace("%1", text).replace(
                "%2", CriteriaDialogTexts.tr("%n OR group(s)", "", groups)
            )
        self.count_label.setText(text)
        self.update_gap_hint()
        self.update_native_preview()
        self.update_logic_hint()
        if self.interaction:
            self.interaction.update_summary()

    def update_logic_hint(self):
        """Contradictions and OR groups without effect (round 3, phase 6); never blocks."""
        from ..search.condition_logic import redundancy

        try:
            hints = redundancy(self.conditions(), directory=self.directory)
        except Exception:  # half-typed values: no hint rather than a wrong one
            hints = []
        text = " ".join(hints)
        if text:
            self.logic_hint = text
            self.show_hint(text)
        elif getattr(self, "logic_hint", "") and self.status_hint.text() == self.logic_hint:
            self.logic_hint = ""
            self.show_hint("")

    # ----- result -------------------------------------------------------------

    def values(self):
        """Every row as a plain condition, groups flattened (older callers)."""
        return tuple(row.condition() for row in self.rows())

    def conditions(self):
        """Top-level conditions; an OR group becomes {"group": [...]}."""
        if self.single and self.supplement:
            row, value, gaps = self.supplement
            first = self.rows()[0].condition()
            if first.get("value") == value:
                extra = dict(field="SYNOMDExtension", operator="exact", value=", ".join(gaps), end="")
                return ({"group": [first, extra]},)
        return tuple(entry.condition() for entry in self._entries)

    def validate(self):
        try:
            compile_criteria(self.conditions())
        except SearchError as error:
            MessageBox.warning(self, CriteriaDialogTexts.tr("Check search conditions"), str(error))
            return
        self.accept()

    def keyPressEvent(self, event):
        if self.single and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.validate()
            event.accept()
            return
        if self.interaction and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            focus = QApplication.focusWidget()
            editing = False
            while focus is not None and focus is not self:
                if isinstance(focus, (TextField, QAbstractSpinBox, TextArea, TextArea)) and not focus.isReadOnly():
                    editing = True
                    break
                focus = focus.parentWidget()
            if not editing and event.key() in (Qt.Key.Key_Z, Qt.Key.Key_Y):
                redo = event.key() == Qt.Key.Key_Y or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                (self.interaction.redo if redo else self.interaction.undo)()
                event.accept()
                return
        super().keyPressEvent(event)

    def label_native_row(self, row):
        row.field.blockSignals(True)
        for index in range(row.field.count()):
            key = row.field.itemData(index)
            if key in FIELDS:
                row.field.setItemText(index, field_name(key))
        row.field.blockSignals(False)

    def switch_view(self, index):
        # The widgets and undo history survive while the whole view changes.
        self.native_view = bool(index)
        if hasattr(self, "views"):
            # A stacked widget includes hidden pages' wrapped-label heights
            # in its minimum. A normal layout excludes the inactive page.
            self.graphical_view.setVisible(not self.native_view)
            self.code_view.setVisible(self.native_view)
        self.update_native_preview()

    def update_native_preview(self):
        if not self.native_view:
            return
        import json
        try:
            values = compile_criteria(self.conditions())
            self.native_preview.setPlainText(json.dumps(values, ensure_ascii=False, indent=2))
        except SearchError as error:
            self.native_preview.setPlainText(CriteriaDialogTexts.tr("Not yet valid: %1").replace("%1", str(error)))
