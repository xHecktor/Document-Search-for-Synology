"""Typed condition editors, persisted as the existing field/operator/value schema."""
from .kit import Button, CheckBox, Choice, TextField

from .theme import set_margins, set_spacing

from .theme import set_enabled

from decimal import Decimal
from datetime import datetime
from ..formatting import number
from ..search.synology import parse_datetime
from PySide6.QtCore import QDate, QDateTime, QObject, QTime, Qt, Signal, QSignalBlocker
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QWidget, QHBoxLayout, QSizePolicy, QMenu, QStackedWidget, QStyle, QStyleOptionButton, QStylePainter

from .kit import IconButton

from .date_input import DateField, DateTimeField
from .kit import DecimalField


class ConditionValueTexts(QObject):
    pass


class CompactNumber(DecimalField):
    """Keeps full precision but shows only the digits a value needs.

    Sizes need up to twelve decimals internally (bytes as MiB/GiB), but
    "1.000000000000 MiB" is unreadable; it is displayed as "1".
    """

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def showEvent(self, event):
        # Qt may deliver Show after the structural focus guard has finished.
        # Reparenting must keep intermediate input such as "12." intact.
        editor = self.lineEdit()
        text = editor.text()
        cursor, start, length = editor.cursorPosition(), editor.selectionStart(), len(editor.selectedText())
        with QSignalBlocker(self), QSignalBlocker(editor):
            super().showEvent(event)
            if editor.text() != text:
                editor.setText(text)
                if start >= 0:
                    editor.setSelection(start + length if cursor == start else start,
                                        -length if cursor == start else length)
                else:
                    editor.setCursorPosition(cursor)

    def textFromValue(self, value):
        return number(value, self.decimals(), grouping=False, trim=True, locale=self.locale())

    def _decimal_input(self, text):
        # A dot or comma in a condition is always a decimal point.
        point = self.locale().decimalPoint()
        return text.replace(".", point).replace(",", point)

    def validate(self, text, pos):
        normalized = self._decimal_input(text)
        locale = self.locale()
        group = locale.groupSeparator()
        if group and group != locale.decimalPoint() and group in normalized.removeprefix(self.prefix()).removesuffix(self.suffix()):
            return QValidator.State.Invalid, text, pos
        state, _, _ = super().validate(normalized, pos)
        return state, text, pos

    def valueFromText(self, text):
        return super().valueFromText(self._decimal_input(text))

    def minimumSizeHint(self):
        # The maximum 1e18 plus twelve decimals must not force two range
        # editors wider than a small dialog. Longer values remain editable
        # through the line edit's normal horizontal cursor scrolling.
        size = super().minimumSizeHint()
        width = (
            self.fontMetrics().horizontalAdvance("000.0")
            + self.fontMetrics().height()
        )
        size.setWidth(min(size.width(), width))
        return size

class BoundButton(Button):
    """Open-bound caption without widening the stack's hidden active page.

    QStackedLayout measures every page, even a hidden one. Keep the full button
    text for accessibility/tooltips, but let the numeric/date page set the
    preferred width and elide this caption when space is limited.
    """

    def __init__(self, caption):
        super().__init__(caption)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setToolTip(caption)

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        contents = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        option.text = self.fontMetrics().elidedText(option.text, Qt.TextElideMode.ElideRight, max(1, contents.width()))
        with QStylePainter(self) as painter:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)


class ConditionValue(QWidget):
    edited = Signal()

    def __init__(
        self,
        kind,
        value="",
        *,
        choices=(),
        parent=None,
        optional=True,
        empty_label=None,
        initial_unit="1",
    ):
        super().__init__(parent)
        if empty_label is None:
            empty_label = ConditionValueTexts.tr("No limit")
        self.kind = kind
        self.initial_value = value
        self.optional = optional
        layout = QHBoxLayout(self)
        set_margins(layout, 'flat')
        set_spacing(layout, compact=False)
        self.present = CheckBox()
        self.present.setAccessibleName(ConditionValueTexts.tr("Use limit"))
        self.present.setChecked(bool(value))
        if kind == "datetime":
            self.editor = DateTimeField()
            moment = QDateTime.fromString(value, Qt.DateFormat.ISODateWithMs)
            if not moment.isValid():
                moment = QDateTime.fromString(value, Qt.DateFormat.ISODate)
            if not moment.isValid() and value:
                moment = QDateTime(
                    QDate.fromString(value[:10], "yyyy-MM-dd"),
                    QTime(0, 0),
                )
            self.editor.setDateTime(
                moment.toLocalTime()
                if moment.isValid()
                else QDateTime.currentDateTime()
            )
            self.initial_epoch = self.editor.dateTime().toMSecsSinceEpoch()
        elif kind == "date":
            self.editor = DateField()
            day = QDate.fromString(value, "yyyy-MM-dd")
            self.editor.setDate(day if day.isValid() else QDate.currentDate())
        elif kind in {"number", "size", "duration"}:
            self.editor = CompactNumber()
            self.editor.setRange(0, 1e18)
            self.editor.setDecimals(
                12 if kind == "size" else 9 if kind == "duration" else 3
            )
            self.editor.setValue(
                float(Decimal(value or "0") / (60 if kind == "duration" else 1))
            )
            self.initial_numeric = self.editor.value()
        elif kind == "extensions":
            from ..search.facets import CATEGORIES

            self.editor = TextField(value)
            self.editor.setPlaceholderText(ConditionValueTexts.tr("pdf, docx, …"))
            #: Opens the menu of known file extensions.
            button = Button(ConditionValueTexts.tr("Select"))
            self.selection_menu = QMenu(button)
            supported = sorted(
                set().union(*(extensions for label, extensions in CATEGORIES.values()))
                | {v.strip().lstrip(".") for v in value.split(",") if v.strip()}
            )
            for extension in supported:
                action = self.selection_menu.addAction(extension)
                action.setCheckable(True)
                action.setChecked(
                    extension in {v.strip().lstrip(".") for v in value.split(",")}
                )

                def update_selection(checked):
                    known = {a.text() for a in self.selection_menu.actions()}
                    extra = [
                        v.strip().lstrip(".")
                        for v in self.editor.text().split(",")
                        if v.strip() and v.strip().lstrip(".") not in known
                    ]
                    self.editor.setText(
                        ", ".join(
                            [
                                a.text()
                                for a in self.selection_menu.actions()
                                if a.isChecked()
                            ]
                            + extra
                        )
                    )

                action.toggled.connect(update_selection)

            def sync(text):
                selected = {v.strip().lstrip(".") for v in text.split(",")}
                for action in self.selection_menu.actions():
                    action.blockSignals(True)
                    action.setChecked(action.text() in selected)
                    action.blockSignals(False)

            self.editor.textChanged.connect(sync)
            button.setMenu(self.selection_menu)
            layout.addWidget(button)
        elif kind == "category":
            # Synology's own categories, as in its search UI (round 2, 3.5).
            from ..search.condition_text import SYNOLOGY_NAMES, category_name, category_text, category_tooltip

            self.editor = Choice()
            for key in SYNOLOGY_NAMES:
                self.editor.addItem(category_name(key), key)
                self.editor.setItemData(
                    self.editor.count() - 1, category_tooltip(key), Qt.ItemDataRole.ToolTipRole
                )
            index = self.editor.findData(value)
            if value and index < 0:
                #: A stored category that is no longer offered; %1 describes it.
                self.editor.addItem(ConditionValueTexts.tr("Stored: %1").replace("%1", category_text(value)), value)
                index = self.editor.count() - 1
            self.editor.setCurrentIndex(max(0, index))
            self.editor.setAccessibleName(ConditionValueTexts.tr("Synology category"))
        elif kind == "identity":
            # Names arrive from the NAS on demand; until then a uid/gid can be
            # typed (round 3, phase 4).
            self.editor = Choice()
            self.editor.setEditable(True)
            self.editor.setInsertPolicy(Choice.InsertPolicy.NoInsert)
            self.editor.setAccessibleName(ConditionValueTexts.tr("Name or ID"))
            self.set_choices(choices, value)
        else:
            self.editor = Choice() if choices else TextField()
            if choices:
                self.editor.setEditable(True)
                self.editor.addItems(list(choices))
                self.editor.setCurrentText(value)
            else:
                self.editor.setText(value)
        self.presence = None
        if kind in {"date", "datetime", "number", "size", "duration"}:
            self.presence = Choice()
            self.presence.addItems([empty_label, ConditionValueTexts.tr("Use value")])
            self.presence.setCurrentIndex(int(bool(value)))
            #: %1 is the label for an empty limit, such as "No limit".
            self.presence.setAccessibleName(ConditionValueTexts.tr("%1 or use value").replace("%1", empty_label))
            self.presence.currentIndexChanged.connect(
                lambda index: self.present.setChecked(bool(index))
            )
            self.present.toggled.connect(
                lambda checked: self.presence.setCurrentIndex(int(checked))
            )
            layout.addWidget(self.presence)
            self.present.hide()
        layout.addWidget(self.editor)
        self.unit = None
        if kind == "size":
            self.unit = Choice()
            for name, power in (
                (ConditionValueTexts.tr("Bytes"), 1),
                ("KiB", 1024),
                ("MiB", 1024**2),
                ("GiB", 1024**3),
            ):
                self.unit.addItem(name, power)
            self._unit_power = int(initial_unit)
            self.unit.setCurrentIndex(max(0, self.unit.findData(self._unit_power)))
            self.editor.setValue(float(Decimal(value or "0") / self._unit_power))
            self.initial_numeric = self.editor.value()
            self._display_native = value if value else None
            self._display_numeric = self.editor.value()
            self.unit.currentIndexChanged.connect(self.change_unit)
            layout.addWidget(self.unit)
        if kind == "duration":
            #: Unit after a duration in minutes, with its leading space.
            self.editor.setSuffix(ConditionValueTexts.tr(" min"))
        if kind in {"date", "datetime", "number", "size", "duration"}:
            self.present.toggled.connect(self.editor.setEnabled)
            set_enabled(
                self.editor,
                self.present.isChecked(),
                ConditionValueTexts.tr('First turn the value on with the check box.'),
            )
        self.value_stack = None
        if kind in {"date", "datetime", "number", "size", "duration"}:
            self.presence.hide()
            layout.removeWidget(self.presence)
            layout.removeWidget(self.editor)
            if self.unit:
                layout.removeWidget(self.unit)
            self.value_stack = QStackedWidget()
            self.empty_button = BoundButton(empty_label)
            self.empty_button.clicked.connect(
                lambda: (self.present.setChecked(True), self.editor.setFocus())
            )
            self.value_stack.addWidget(self.empty_button)
            active = QWidget()
            row = QHBoxLayout(active)
            set_margins(row, 'flat')
            set_spacing(row, compact=False)
            row.addWidget(self.editor, 1)
            if self.unit:
                row.addWidget(self.unit)
            self.clear_button = IconButton('close',empty_label)
            self.clear_button.clicked.connect(lambda: self.present.setChecked(False))
            row.addWidget(self.clear_button)
            self.value_stack.addWidget(active)
            layout.addWidget(self.value_stack)
            self.present.toggled.connect(self.sync_presence)
        self.set_optional(optional)
        self.was_edited = False
        self.empty_label = empty_label
        for name in (
            "dateTimeChanged",
            "dateChanged",
            "valueChanged",
            "textChanged",
            "currentIndexChanged",
        ):
            signal = getattr(self.editor, name, None)
            if signal is not None:
                signal.connect(self.mark_edited)
                break
        self.present.toggled.connect(self.mark_edited)
        if self.unit:
            self.unit.currentIndexChanged.connect(self.mark_edited)

    def set_choices(self, choices, value=None):
        """Identity names; the current value and typed input survive."""
        value = self.text() if value is None else value
        self.editor.blockSignals(True)
        self.editor.clear()
        for name, identifier in choices:
            self.editor.addItem(name, str(identifier))
        index = self.editor.findData(value) if value else -1
        if value and index < 0:
            #: A stored user or group ID without a known name; %1 is the number.
            self.editor.addItem(ConditionValueTexts.tr("Stored ID %1").replace("%1", value), value)
            index = self.editor.count() - 1
        self.editor.setCurrentIndex(index)
        if index < 0:
            if self.editor.isEditable():
                self.editor.setEditText("")
        if self.editor.lineEdit() is not None:
            self.editor.lineEdit().setPlaceholderText(
                ConditionValueTexts.tr("Choose a name or ID") if choices else ConditionValueTexts.tr("Loading names …")
            )
        self.editor.blockSignals(False)

    def change_unit(self, *args):
        native = (
            Decimal(self._display_native)
            if self._display_native is not None
            and self.editor.value() == self._display_numeric
            else Decimal(str(self.editor.value())) * self._unit_power
        )
        self._unit_power = self.unit.currentData()
        self.editor.blockSignals(True)
        self.editor.setValue(float(native / self._unit_power))
        self.editor.blockSignals(False)
        self._display_native = format(native, "f")
        self._display_numeric = self.editor.value()

    def mark_edited(self, *args):
        self.was_edited = True
        self.edited.emit()
        if self.value_stack:
            self.empty_button.setText(self.empty_label)

    def set_optional(self, optional):
        self.optional = optional
        if self.presence:
            self.presence.hide()
            if not optional:
                self.present.setChecked(True)
        self.sync_presence()

    def sync_presence(self, *args):
        if self.value_stack:
            self.value_stack.setCurrentIndex(
                1 if self.present.isChecked() or not self.optional else 0
            )
            self.clear_button.setVisible(self.optional)

    def sizeHint(self):
        size = super().sizeHint()
        em = self.fontMetrics().horizontalAdvance("M")
        size.setWidth(min(size.width(), (17 if self.kind == "date" else 20 if self.kind == "datetime" else 17 if self.kind in {"number", "size", "duration"} else 24) * em))
        return size

    def text(self):
        if (
            self.kind in {"date", "datetime", "number", "size", "duration"}
            and not self.present.isChecked()
        ):
            return ""
        if self.kind == "datetime":
            if (
                self.initial_value
                and parse_datetime(self.initial_value).utcoffset() is not None
                and self.editor.dateTime().toMSecsSinceEpoch() == self.initial_epoch
            ):
                return self.initial_value
            return (
                datetime.fromtimestamp(
                    self.editor.dateTime().toMSecsSinceEpoch() / 1000
                )
                .astimezone()
                .isoformat()
            )
        if self.kind == "date":
            return self.editor.date().toString("yyyy-MM-dd")
        if self.kind == "identity":
            typed = self.editor.currentText().strip()
            index = self.editor.findText(typed)
            if index >= 0:
                return self.editor.itemData(index) or ""
            return typed if not getattr(self, "require_selection", False) and typed.isascii() and typed.isdigit() else ""
        if self.kind == "category":
            return self.editor.currentData()
        if self.kind in {"number", "size", "duration"}:
            if (
                self.unit
                and self._display_native is not None
                and self.editor.value() == self._display_numeric
            ):
                return self._display_native
            if (
                self.initial_value
                and self.editor.value() == self.initial_numeric
                and (not self.unit or self.unit.currentData() == 1)
            ):
                return self.initial_value
            number = Decimal(str(self.editor.value())) * (
                self.unit.currentData()
                if self.unit
                else 60 if self.kind == "duration" else 1
            )
            return format(number, "f")
        return (
            self.editor.currentText()
            if isinstance(self.editor, Choice)
            else self.editor.text()
        )
