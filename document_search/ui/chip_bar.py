"""NAS filters as chips (brief 0.12.0, 3.3; round 2, 3.1 and 3.3).

Each condition has exactly one place. Chips never send requests. Every action
has a visible control: clicking the text or the pencil edits, × removes, "+ Filter
hinzufügen" adds, a bar under marked chips joins them as an OR group. The
context menu and Strg+Klick are shortcuts only. The row wraps instead of
hiding chips, so what is searched stays visible.
"""
from ..i18n import key_text
from .kit import Chip as KitChip, IconButton, Hint
from .kit import ScrollPane
from .kit import Button

from .theme import set_margins, set_spacing

from .theme import set_enabled

from PySide6.QtCore import QObject, Qt, Signal, QTimer
from PySide6.QtWidgets import QFrame, QVBoxLayout, QLabel, QMenu, QSizePolicy, QWidget

from .flow_layout import FlowLayout
from .kit import MenuButton, tokens
from .result_filter_labels import fill


class ChipBarTexts(QObject):
    pass


class Chip(KitChip):
    edit_requested = Signal(object)
    remove_requested = Signal(object)
    selection_toggled = Signal(object)
    menu_requested = Signal(object, object)

    def __init__(self, item, *, marker="", marker_tip="", parent=None):
        self.item=item
        # Runde S-a1 (3): Hinweis zum Operator ohne Zeichen ohne Glyphe: „warning“ färbt den Chip,
        # „open“ hängt ein Wort an; die Erklärung steht im Tooltip.
        #: Marks a condition whose operator is not yet confirmed on the NAS.
        self.base_text=fill(ChipBarTexts.tr("%1 (unverified)"), item.text) if marker == "open" else item.text
        super().__init__(self.base_text,parent=parent,removable=True,tone='warning' if marker == 'warning' else 'default')
        self.setObjectName('nasChip')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        tips=[t for t in (item.tooltip,marker_tip) if t]
        if item.editable:
            tips.insert(0,ChipBarTexts.tr('Click or pencil: edit · ×: remove')+'\n'+(ChipBarTexts.tr('Ctrl+click: mark for an OR group') if item.key=='criterion' else ''))
        self.setToolTip('\n'.join(tips))
        self.label.setToolTip(self.toolTip())
        set_enabled(self.label,item.editable,ChipBarTexts.tr('This condition cannot be changed on its own.'))
        self.setAccessibleName(fill(ChipBarTexts.tr('Search filter %1'), item.text))
        self.edit=IconButton('edit',fill(ChipBarTexts.tr('Edit: %1'), item.text),self,size=tokens.HEIGHT_CHIP-4)
        self.edit.setVisible(item.editable)
        self.edit.setToolTip(ChipBarTexts.tr('Edit condition'))
        self.edit.clicked.connect(lambda:self.edit_requested.emit(self.item))
        self.layout().insertWidget(1,self.edit)
        self.remove=self.remove_button
        self.remove.setToolTip(ChipBarTexts.tr('Remove condition'))
        self.remove.setAccessibleName(fill(ChipBarTexts.tr('Remove: %1'), item.text))
        self.removed.connect(lambda:self.remove_requested.emit(self.item))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda position:self.menu_requested.emit(self,self.mapToGlobal(position)))

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.clicked();event.accept()
        else:super().mouseReleaseEvent(event)

    def clicked(self):
        from PySide6.QtWidgets import QApplication

        # Strg+Klick markiert für "Als ODER-Gruppe verbinden" (3.7).
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier:
            self.selection_toggled.emit(self)
        elif self.item.editable:
            self.edit_requested.emit(self.item)

    def set_selected(self, selected):
        """Marked chips: accent fill from theme.py and a check mark (3.3)."""
        super().set_selected(selected)
        self.setProperty('selected',selected)
        self.setAccessibleDescription(ChipBarTexts.tr('marked') if selected else '')

    def keyPressEvent(self, event):
        if (
            event.key() == Qt.Key.Key_Space
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.selection_toggled.emit(self)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Menu:
            self.menu_requested.emit(self, self.mapToGlobal(self.rect().center()))
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self.item.editable:
                self.edit_requested.emit(self.item)
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_requested.emit(self.item)
            event.accept()
            return
        super().keyPressEvent(event)


class ChipBar(QWidget):
    field_requested = Signal(str)
    all_requested = Signal()
    edit_requested = Signal(object)
    remove_requested = Signal(object)
    group_requested = Signal(list)
    ungroup_requested = Signal(int)

    def __init__(self, parent=None, *, settings=None):
        super().__init__(parent)
        self.selected_indices = set()
        outer = QVBoxLayout(self)
        set_margins(outer, 'flat')
        outer.setProperty('spacingMode', 'inherited')
        outer.setSpacing(0)
        # Wraps into further rows: every chip stays visible and the window
        # keeps its minimum width with large fonts (Windows CI, 150 %).
        actions = FlowLayout(spacing=4, align_top=True)
        outer.addLayout(actions)
        self.chip_area = QWidget()
        layout = FlowLayout(self.chip_area, spacing=4)
        self.chip_scroll = ScrollPane(surface='window')
        self.chip_scroll.setWidgetResizable(True)
        self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_scroll.setWidget(self.chip_area)
        self.chip_scroll.setMinimumHeight(0)
        outer.addWidget(self.chip_scroll)
        self.chip_scroll.hide()
        self.expanded = False
        self.expand_button = MenuButton()
        self.expand_button.clicked.connect(self.toggle_expanded)
        outer.addWidget(self.expand_button)
        self.expand_button.hide()
        self.title = QLabel(ChipBarTexts.tr("Search filters"))
        actions.addWidget(self.title)
        # First and filled: the NAS filters are a main part of the search (3.1).
        self.add_button = Button()
        self.add_button.setObjectName("addFilterButton")
        self.add_button.setText(ChipBarTexts.tr("+ Search filter"))
        #: %1 is the keyboard shortcut, such as "Ctrl+Shift+N".
        self.add_button.setToolTip(ChipBarTexts.tr("Add search filter (%1)").replace("%1", key_text("Ctrl+Shift+N")))
        self.add_button.setAccessibleName(ChipBarTexts.tr("Add search filter"))
        from .filter_picker import FilterPicker
        self.field_menu = FilterPicker(self.add_button, settings=settings,
                                       available_specials=lambda: {'kind', 'labels', 'photos'})
        self.field_menu.field_chosen.connect(self.field_requested.emit)
        self.field_menu.all_requested.connect(self.all_requested.emit)
        self.add_button.clicked.connect(self.open_picker)
        actions.addWidget(self.add_button)
        self.area_layout = layout
        self.trailing = actions
        # Visible way to build an OR group from marked chips (3.3).
        self.selection_bar = QWidget()
        bar = FlowLayout(self.selection_bar, spacing=4)
        set_margins(bar, 'flat')
        self.selection_label = QLabel()
        self.group_button = Button(ChipBarTexts.tr("Join as OR group"))
        self.group_button.clicked.connect(
            lambda: self.group_requested.emit(sorted(self.selected_indices))
        )
        self.clear_button = Button(ChipBarTexts.tr("Clear marking"))
        self.clear_button.clicked.connect(self.clear_selection)
        for widget in (self.selection_label, self.group_button, self.clear_button):
            bar.addWidget(widget)
        # The disabled reason of the row. A flow item with an ignored width would get no width at all.
        from .theme import Reason
        self.selection_reason = Reason((self.group_button, self.clear_button), self.selection_bar)
        self.selection_reason.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.selection_reason.setProperty('flowFlexible', True)
        bar.addWidget(self.selection_reason)
        bar._button_reason = self.selection_reason
        self.selection_bar.hide()
        outer.addWidget(self.selection_bar)
        self.chips = []

    def open_picker(self):
        self.field_menu.open_at(self.add_button)

    def set_items(self, items, markers=None):
        markers = markers or {}
        for chip in self.chips:
            self.area_layout.removeWidget(chip)
            # Hidden at once: inside a nested event loop (a modal window, the Testlauf step) the
            # deferred deletion waits until that loop ends, and the removed chip stayed visible.
            chip.hide()
            chip.deleteLater()
        self.chips = []
        present = {i.index for i in items if i.key == "criterion"}
        self.selected_indices &= present
        for position, item in enumerate(items):
            marker, tip = markers.get((item.key, item.index), ("", ""))
            chip = Chip(item, marker=marker, marker_tip=tip)
            chip.edit_requested.connect(self.edit_requested.emit)
            chip.remove_requested.connect(self.remove_requested.emit)
            chip.selection_toggled.connect(self.toggle_selection)
            chip.menu_requested.connect(self.chip_menu)
            if item.key == "criterion" and item.index in self.selected_indices:
                chip.set_selected(True)
            self.area_layout.addWidget(chip)
            self.chips.append(chip)
        self.chip_scroll.setVisible(bool(self.chips))
        self.update_selection_bar()
        self.relayout()

    def groupable(self, chip):
        return chip.item.key == "criterion" and not chip.item.group

    def toggle_selection(self, chip):
        if not self.groupable(chip):
            return
        index = chip.item.index
        if index in self.selected_indices:
            self.selected_indices.discard(index)
        else:
            self.selected_indices.add(index)
        chip.set_selected(index in self.selected_indices)
        self.update_selection_bar()

    def clear_selection(self):
        self.selected_indices = set()
        for chip in self.chips:
            chip.set_selected(False)
        self.update_selection_bar()

    def update_selection_bar(self):
        from ..search.criteria import MAX_GROUP

        count = len(self.selected_indices)
        self.selection_label.setText(ChipBarTexts.tr("%n marked:", "", count))
        set_enabled(self.group_button, 2 <= count <= MAX_GROUP, ChipBarTexts.tr('Select two to eight matching conditions.'))
        self.group_button.setToolTip(
            fill(ChipBarTexts.tr("At most %1 conditions per group"), MAX_GROUP) if count > MAX_GROUP else ""
        )
        self.selection_bar.setVisible(count > 0)

    def menu_actions(self, chip):
        """(label, enabled, callback) for the chip's context menu."""
        from ..search.criteria import MAX_GROUP

        selection = set(self.selected_indices)
        if self.groupable(chip):
            selection.add(chip.item.index)
        actions = [
            (ChipBarTexts.tr("Edit …"), chip.item.editable, lambda: self.edit_requested.emit(chip.item)),
            (ChipBarTexts.tr("Remove"), True, lambda: self.remove_requested.emit(chip.item)),
        ]
        if chip.item.key == "criterion":
            if chip.item.group:
                actions.append(
                    (ChipBarTexts.tr("Ungroup"), True, lambda: self.ungroup_requested.emit(chip.item.index))
                )
            else:
                count = len(selection)
                actions.append(
                    (
                        ChipBarTexts.tr("Join as OR group (%n marked)", "", count)
                        if count > 1
                        else ChipBarTexts.tr("Join as OR group (mark more with Ctrl+click)"),
                        2 <= count <= MAX_GROUP,
                        lambda: self.group_requested.emit(sorted(selection)),
                    )
                )
        return actions

    def chip_menu(self, chip, position):
        menu = QMenu(chip)
        for label, enabled, callback in self.menu_actions(chip):
            action = menu.addAction(label)
            set_enabled(action, enabled, ChipBarTexts.tr('This condition cannot be changed on its own.'))
            action.triggered.connect(lambda checked=False, c=callback: c())
        menu.exec(position)
        menu.deleteLater()

    def toggle_expanded(self):
        self.expanded = not self.expanded
        self.relayout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.relayout)

    def relayout(self):
        # Determine wrapped rows before hiding widgets; never modify conditions.
        width = max(1, self.chip_area.width())
        x = line = hidden = 0
        self.chip_scroll.setVisible(bool(self.chips))
        self.layout().setSpacing(tokens.SPACE_S if self.chips else 0)
        members = self.chips
        for widget in members:
            hint = widget.sizeHint()
            if x and x + hint.width() > width:
                line += 1
                x = 0
            row_limit = 1 if self.window().height() < 520 else 2
            show = self.expanded or line < row_limit
            widget.setVisible(show)
            if not show:
                hidden += 1
            x += hint.width() + self.area_layout.spacing()
        self.expand_button.setVisible(hidden > 0 or self.expanded)
        self.expand_button.setText(
            ChipBarTexts.tr("Show fewer filters") if self.expanded
            else ChipBarTexts.tr("Show more filters (%n hidden)", "", hidden))
        height = self.area_layout.heightForWidth(max(1, self.chip_scroll.viewport().width()))
        self.chip_scroll.setFixedHeight(min(220, height) if self.expanded else height)
        self.updateGeometry()
