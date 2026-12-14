"""One NAS condition as a row, and the OR group that frames several rows.

A row reads as a sentence: property, comparison, value; for "between" an
inline "and" and a second value. Every row and every group has its own
remove button. The structure is the display: the top level is always AND,
an OR group is a framed block "At least one of them" (one level, at most
``MAX_GROUP`` members, as ``criteria.encode`` allows).
"""
from .kit import Frame

from .kit import Button, CheckBox, Choice, NumberField, TextField

from .theme import set_margins

from .theme import set_enabled

from decimal import Decimal, InvalidOperation

from .theme import color as theme_color

from PySide6.QtCore import QObject, Qt, Signal, QEvent, QSize
from PySide6.QtWidgets import QAbstractSpinBox, QDateTimeEdit, QHBoxLayout, QLabel, QMenu, QSizePolicy, QStyle, QVBoxLayout, QWidget

from .kit import IconButton
from ..search import operator_status
from ..search.criteria import FIELDS, MAX_GROUP, field_name, operators_for, presented_operators, group_exclusion_reason
from ..search.synology import input_kind, label as native_label
from ..search.synology_data import CHOICES
from .condition_value import ConditionValue
from .searchable_choice import SearchableChoice

FREQUENT = (
    "SYNOMDContentModificationDate",
    "SYNOMDFSCreationDate",
    "SYNOMDExtension",
    "SYNOMDFSSize",
    "SYNOMDOwnerUserID",
)
LAST_DAYS = "last_days"


class ConditionRowTexts(QObject):
    pass


def timed_label():
    """Comparison of a stored date range with time of day."""
    return ConditionRowTexts.tr("between (with time)")


RANGES = {"range", "synology_range", "not_between"}
# Labels of the application's own comparisons per value kind; called when shown.
OWN_LABELS = {
    "text": {
        "contains": lambda: ConditionRowTexts.tr("Contains"),
        "exact": lambda: ConditionRowTexts.tr("Phrase (no field equality)"),
        "not": lambda: ConditionRowTexts.tr("Does not contain"),
    },
    "extensions": {"exact": lambda: ConditionRowTexts.tr("Is one of")},
    "identity": {"exact": lambda: ConditionRowTexts.tr("Is (own encoding)")},
}
# Separator entry of operator_choices(); a combo shows it as a line.
SEPARATOR = (None, None, None)


def own_label(kind, operator):
    if operator == "is_not":
        return ConditionRowTexts.tr("Is not")
    if kind in OWN_LABELS:
        label = OWN_LABELS[kind].get(operator)
        return label() if label else operator
    if kind == "date":
        return {
            "exact": lambda: ConditionRowTexts.tr("On this day"),
            "range": lambda: ConditionRowTexts.tr("Period"),
            "not_between": lambda: ConditionRowTexts.tr("Not between"),
            #: Date comparison: on or after the date.
            "atleast": lambda: ConditionRowTexts.tr("From", "date"),
            #: Date comparison: on or before the date.
            "atmost": lambda: ConditionRowTexts.tr("Until", "date"),
        }[operator]()
    return {
        "exact": lambda: ConditionRowTexts.tr("Is"),
        "range": lambda: ConditionRowTexts.tr("Range"),
        "not_between": lambda: ConditionRowTexts.tr("Not between"),
        "atleast": lambda: ConditionRowTexts.tr("At least"),
        "atmost": lambda: ConditionRowTexts.tr("At most"),
    }[operator]()


def default_condition(field=FREQUENT[0], operator="atleast"):
    return dict(field=field, operator=operator, value="", end="")


def operator_choices(field, current=None, keep=(), technical=False):
    """(label, data, status) in menu order.

    First the meanings of the field. After a ``SEPARATOR`` only what a stored
    condition already uses ("Stored: …"), or with ``technical`` every
    variant that is not refuted (diagnosis and tests; no visible switch).
    ``data`` is the encoder operator, or LAST_DAYS for "in the last N days".
    Date ranges with time are reached through "with time" under "between".
    """
    kind = FIELDS[field][1]
    choices, extra, seen = [], [], set()
    for key, label, operator in presented_operators(field):
        data = LAST_DAYS if key == LAST_DAYS else operator
        choices.append((label, data))
        seen.add(data)
    for operator in operators_for(field):
        stored = operator == current or operator in keep
        if kind == "date" and operator == "synology_range":
            if operator == current:
                choices.append((timed_label(), operator))
                seen.add(operator)
            continue
        if operator in seen or not (technical or stored):
            continue
        if not stored and operator_status.status(field, operator) == operator_status.REFUTED:
            continue
        label = (
            native_label(field, operator)
            if operator.startswith("synology")
            else own_label(kind, operator)
        )
        prefix = (
            #: Comparison that only a stored search uses; %1 is its name.
            ConditionRowTexts.tr("Stored: %1") if stored
            #: Comparison offered for diagnosis only; %1 is its name.
            else ConditionRowTexts.tr("Technical: %1")
        )
        extra.append((prefix.replace("%1", label), operator))
        seen.add(operator)
    result = [
        (label, data, operator_status.status(field, "range" if data == LAST_DAYS else data))
        for label, data in choices
    ]
    if extra:
        result.append(SEPARATOR)
        result += [(label, data, operator_status.status(field, data)) for label, data in extra]
    return result


class DaysValue(QWidget):
    """Number of days for "in den letzten N Tagen"; computed when sent."""

    edited = Signal()

    def __init__(self, days="30"):
        super().__init__()
        layout = QHBoxLayout(self)
        set_margins(layout, 'flat')
        self.editor = NumberField()
        self.editor.setRange(1, 36500)
        self.editor.setValue(int(days) if str(days).isdigit() else 30)
        #: Unit after the number of days, with its leading space.
        self.editor.setSuffix(ConditionRowTexts.tr(" days"))
        self.editor.setAccessibleName(ConditionRowTexts.tr("Number of days up to today"))
        layout.addWidget(self.editor)
        self.unit = None
        self.value_stack = None
        self.was_edited = False
        self.editor.valueChanged.connect(self.mark_edited)

    def mark_edited(self, *args):
        self.was_edited = True
        self.edited.emit()

    def text(self):
        return ""

    def days(self):
        return str(self.editor.value())

    def set_optional(self, optional):
        pass


class EndValue(QWidget):
    """Upper bound of a range; for a date range also "mit Uhrzeit" (round 2, 3.6)."""

    def __init__(self, content, timed=None):
        super().__init__()
        self.content = content
        layout = QHBoxLayout(self)
        set_margins(layout, 'flat')
        layout.addWidget(content, 1)
        self.time_check = None
        if timed is not None:
            self.time_check = CheckBox(ConditionRowTexts.tr("with time"))
            self.time_check.setChecked(timed)
            self.time_check.setToolTip(
                ConditionRowTexts.tr("Synology then filters to the minute (points in time instead of days).")
            )
            layout.addWidget(self.time_check)

    def text(self):
        return self.content.text()

    @property
    def was_edited(self):
        return self.content.was_edited


def remove_button(name):
    return IconButton('close',name)


class ConditionLayout(QVBoxLayout):
    """Publish wrapping height to Qt before placing children, including groups."""

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        owner = self.parentWidget()
        frame = 2 * owner.frameWidth()
        return owner.heightForWidth(width + frame) - frame

    def minimumHeightForWidth(self, width):
        return self.heightForWidth(width)


class ConditionRow(Frame):
    """Property, comparison, value (and "und" + end for ranges), remove."""

    changed = Signal()
    remove_requested = Signal(object)
    group_requested = Signal(object)
    identity_selected = Signal(str)
    status_changed = Signal(str, str)

    def __init__(
        self,
        condition=None,
        *,
        directory=None,
        known=None,
        technical=False,
        removable=True,
        compact=False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("conditionRow")
        condition = dict(condition or default_condition())
        self.original = dict(condition)
        self.directory, self.known = directory if directory is not None else {}, known or {}
        self.technical = technical
        self.compact = compact
        self.in_group = False
        self.value = None
        self.end = None
        mid = self.palette().mid().color().name()

        margin = max(2, self.style().pixelMetric(QStyle.PixelMetric.PM_LayoutLeftMargin) // 2)
        # One line when there is room; otherwise the value moves to a second
        # line under property and comparison (no horizontal scrolling).
        outer = ConditionLayout(self)
        set_margins(outer, 'row')
        self.row = QHBoxLayout()
        self.row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.second = QHBoxLayout()
        self.third = QHBoxLayout()
        outer.addLayout(self.row)
        outer.addLayout(self.second)
        outer.addLayout(self.third)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.wide = True
        self.stacked_bounds = False
        self.field = SearchableChoice()
        if compact:
            self.field.setMinimumContentsLength(8)
        order = list(FREQUENT) + sorted(
            set(FIELDS) - set(FREQUENT), key=lambda key: field_name(key).casefold()
        )
        for key in order:
            self.field.addItem(field_name(key), key)
            from ..drive.query import SUPPORTED
            if key not in SUPPORTED:
                self.field.setItemData(
                    self.field.count() - 1,
                    #: Tooltip of a property that the Drive search of shared files cannot use.
                    ConditionRowTexts.tr("not in ‘Shared with me’"),
                    Qt.ItemDataRole.ToolTipRole,
                )
        self.field.setCurrentIndex(self.field.findData(condition["field"]))
        self.field.setAccessibleName(ConditionRowTexts.tr("Property"))
        self.operator = Choice()
        if compact:
            self.operator.setMinimumContentsLength(8)
        self.operator.setAccessibleName(ConditionRowTexts.tr("Comparison"))
        #: Between the two values of a range: "between 1 and 5".
        self.and_label = QLabel(ConditionRowTexts.tr("and", "range"))
        self.remove = remove_button(ConditionRowTexts.tr("Remove condition"))
        self.removable = removable
        self.remove.setVisible(removable)
        self.remove.clicked.connect(lambda: self.remove_requested.emit(self))
        self.row.addWidget(self.field, 3)
        self.row.addWidget(self.operator, 2)
        self.row.addWidget(self.remove, 0)
        self.second.addStretch()
        self.third.addStretch()
        self.field.currentIndexChanged.connect(lambda *_: self.rebuild())
        self.operator.currentIndexChanged.connect(self.change_operator)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_menu)
        self.rebuild(original=condition)

    # ----- context menu -------------------------------------------------------

    def menu_actions(self):
        if hasattr(self, "structural_actions"):
            return self.structural_actions()
        if self.in_group or not self.removable:
            return []
        return [(ConditionRowTexts.tr("Convert to OR group"), lambda: self.group_requested.emit(self))]

    def show_menu(self, position):
        actions = self.menu_actions()
        if not actions:
            return
        menu = QMenu(self)
        for label, callback in actions:
            menu.addAction(label).triggered.connect(lambda checked=False, c=callback: c())
        menu.exec(self.mapToGlobal(position))
        menu.deleteLater()

    # ----- building -----------------------------------------------------------

    def set_editors(self, value, end):
        for old in (self.value, self.end):
            if old is not None:
                self.row.removeWidget(old)
                self.second.removeWidget(old)
                old.deleteLater()
        self.value, self.end = value, end
        self.place_editors()

    def place_editors(self):
        for widget in (self.value, self.and_label, self.end):
            self.row.removeWidget(widget)
            self.second.removeWidget(widget)
            self.third.removeWidget(widget)
        if self.wide:
            start = self.row.indexOf(self.operator) + 1
            self.row.insertWidget(start, self.value, 3)
            self.row.insertWidget(start + 1, self.and_label, 0)
            self.row.insertWidget(start + 2, self.end, 3)
        else:
            self.second.insertWidget(self.second.count() - 1, self.value, 3)
            target = self.third if self.stacked_bounds else self.second
            target.insertWidget(target.count() - 1, self.and_label, 0)
            target.insertWidget(target.count() - 1, self.end, 3)
        self.preferred_controls()
        self.update_minimum()
        self.updateGeometry()

    def preferred_controls(self):
        """Font-relative content widths, independent of sibling count/window width."""
        em = self.fontMetrics().horizontalAdvance("M")
        for combo, low, high in ((self.field, 18, 27), (self.operator, 15, 26)):
            combo.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(8)
            text = combo.currentText()
            width = min(high * em, max(low * em, combo.fontMetrics().horizontalAdvance(text) + 32))
            combo.setMaximumWidth(width)
            combo.preferred_width = width
            from .filter_picker import field_hint
            hint = field_hint(self.field.currentData()) if combo is self.field else ''
            combo.setToolTip(text + ('\n' + hint if hint else ''))
        for host in (self.value, self.end):
            cell = getattr(host, "content", host)
            kind = getattr(cell, "kind", "text")
            width = (17 if kind == "date" else 20 if kind == "datetime" else 17 if kind in {"size", "number", "duration"} else 24) * em
            if kind in {"date", "datetime"}:
                width = max(width, cell.minimumSizeHint().width())
            if getattr(host, "time_check", None) is not None:
                width += host.time_check.sizeHint().width() + host.layout().spacing()
            host.preferred_width = width
            host.setMaximumWidth(16777215)
            host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        size = super().sizeHint()
        if getattr(self, "value", None) is not None:
            widgets = [self.field, self.operator, self.value, self.remove]
            widgets += [getattr(self, name) for name in ("grip", "selection") if hasattr(self, name) and not getattr(self, name).isHidden()]
            if not self.end.isHidden():
                widgets += [self.and_label, self.end]
            margins = self.layout().contentsMargins()
            width = sum(getattr(w, "preferred_width", w.sizeHint().width()) for w in widgets)
            size.setWidth(width + self.row.spacing() * (len(widgets)-1) + margins.left() + margins.right())
            size.setHeight(self.heightForWidth(size.width()))
        return size

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        if getattr(self, "value", None) is None:
            return super().sizeHint().height()
        controls = [self.field, self.operator, self.remove]
        controls += [getattr(self, name) for name in ("grip", "selection") if hasattr(self, name) and not getattr(self, name).isHidden()]
        top = max(w.sizeHint().height() for w in controls)
        margins = self.layout().contentsMargins()
        # Measure the proposed width, never the previous wrapping state. This
        # lets parent/group layouts settle before the first pointer gesture.
        widgets = controls + [self.value]
        ranged = not self.end.isHidden()
        if ranged:
            widgets += [self.and_label, self.end]
        preferred = sum(getattr(w, "preferred_width", w.sizeHint().width()) for w in widgets)
        preferred += self.row.spacing() * (len(widgets)-1) + margins.left() + margins.right()
        if width >= self.inline_width():
            height = max(w.sizeHint().height() for w in widgets)
        else:
            height = top + self.layout().spacing() + self.value.sizeHint().height()
            if ranged and self.compact and width < self.two_line_width():
                height += self.layout().spacing() + self.end.sizeHint().height()
            elif ranged:
                height = top + self.layout().spacing() + max(self.value.sizeHint().height(), self.end.sizeHint().height())
        warning=getattr(self,"drive_warning",None)
        if warning is not None and not warning.isHidden():
            height+=self.layout().spacing()+max(warning.sizeHint().height(),warning.heightForWidth(max(1,width-margins.left()-margins.right())))
        return height + margins.top() + margins.bottom() + 2 * self.frameWidth()

    def inline_width(self):
        controls = [self.field,self.operator,self.remove]
        controls += [getattr(self,name) for name in ("grip","selection")
                     if hasattr(self,name) and not getattr(self,name).isHidden()]
        values = [self.value]
        if not self.end.isHidden():
            values += [self.and_label,self.end]
        margins = self.layout().contentsMargins()
        # The value may shrink while staying useful. Do not wrap merely because
        # it cannot have its preferred width; let it take the remaining space.
        width = sum(getattr(w,"preferred_width",w.sizeHint().width()) for w in controls)
        width += sum(max(w.minimumSizeHint().width(), self.fontMetrics().horizontalAdvance("M")*8)
                     if w in (self.value,self.end) else w.sizeHint().width() for w in values)
        return width + self.row.spacing()*(len(controls)+len(values)-1) + margins.left()+margins.right()

    def one_line_width(self):
        return self.inline_width()

    def top_line_width(self):
        widgets = [self.field,self.operator,self.remove]
        widgets += [getattr(self,name) for name in ("grip","selection")
                    if hasattr(self,name) and not getattr(self,name).isHidden()]
        return sum(w.minimumSizeHint().width() for w in widgets) + self.row.spacing() * (len(widgets)-1)

    def two_line_width(self):
        margins = self.layout().contentsMargins()
        bottom = [w for w in (self.value,self.and_label,self.end) if not w.isHidden()]
        width = sum(w.minimumSizeHint().width() for w in bottom) + self.second.spacing() * max(0,len(bottom)-1)
        return max(self.top_line_width(),width) + margins.left() + margins.right()

    def minimum_layout_width(self):
        # Large range controls can occupy separate lines rather than force
        # hidden horizontal overflow. The single-condition editor keeps its
        # existing layout; the complete editor has a vertically scrolling list.
        width = self.two_line_width()
        if self.compact and not self.end.isHidden():
            margins = self.layout().contentsMargins()
            width = max(self.top_line_width(),self.value.minimumSizeHint().width(),
                        self.and_label.minimumSizeHint().width()+self.end.minimumSizeHint().width()+self.third.spacing())
            width += margins.left()+margins.right()
        return width

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        if getattr(self,"compact",False) and getattr(self,"value",None) is not None:
            size.setWidth(self.minimum_layout_width())
            size.setHeight(self.heightForWidth(self.one_line_width()))
        return size

    def update_minimum(self):
        self.setMinimumWidth(self.minimum_layout_width())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def event(self, event):
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and getattr(self,"value",None) is not None:
            # Font/style changes can alter child minimums without changing
            # this row's width. Re-evaluate range wrapping after layout polish.
            self.preferred_controls()
            self.update_minimum()
            self.reflow()
        return handled

    def reflow(self):
        wide = self.width() >= self.inline_width()
        stacked = self.compact and not wide and not self.end.isHidden() and self.width() < self.two_line_width()
        if (wide,stacked) != (self.wide,self.stacked_bounds):
            self.wide,self.stacked_bounds = wide,stacked
            self.place_editors()

    def rebuild(self, *_, original=None):
        key = self.field.currentData()
        kind = FIELDS[key][1]
        previous = original or dict(operator=self.operator.currentData(), value="", end="")
        current = LAST_DAYS if previous.get("relative_days") else previous["operator"]
        self.operator.blockSignals(True)
        self.operator.clear()
        dark = self.palette().window().color().lightness() < 128
        stored = self.original if self.original.get("field") == key else {}
        for label, value, status in operator_choices(
            key, current, keep=(stored.get("operator"),) if stored else (), technical=self.technical
        ):
            if label is None:
                self.operator.insertSeparator(self.operator.count())
                continue
            marker = {
                #: Comparison not yet checked against the NAS; %1 is its name.
                operator_status.OPEN: lambda: ConditionRowTexts.tr("%1 · unverified"),
                #: %1 is the name of a comparison with doubtful results on the NAS.
                operator_status.SUSPICIOUS: lambda: ConditionRowTexts.tr("%1 · suspicious"),
                #: %1 is the name of a comparison that the NAS does not honour.
                operator_status.REFUTED: lambda: ConditionRowTexts.tr("%1 · refuted"),
            }.get(status)
            self.operator.addItem(marker().replace("%1", label) if marker else label, value)
            position = self.operator.count() - 1
            tip = operator_status.hint(key, "range" if value == LAST_DAYS else value)
            if tip:
                self.operator.setItemData(position, tip, Qt.ItemDataRole.ToolTipRole)
            if status in (operator_status.SUSPICIOUS, operator_status.REFUTED):
                self.operator.setItemData(
                    position, theme_color(self, "warning"), Qt.ItemDataRole.ForegroundRole
                )
        self.operator.setCurrentIndex(max(0, self.operator.findData(current)))
        self.operator.blockSignals(False)
        selected = self.operator.currentData()
        if kind == "identity":
            known = self.directory.get("users" if key == "SYNOMDOwnerUserID" else "groups", ())
        else:
            known = self.known.get(key, ())
        if selected == LAST_DAYS:
            self.set_editors(
                DaysValue(previous.get("relative_days", "30")),
                EndValue(ConditionValue("text", "", choices=())),
            )
            self.enable_end()
            return
        editor_kind = input_kind(key, selected, kind)
        if kind == "date" and selected == "not_between" and any("T" in previous[k] for k in ("value", "end")):
            editor_kind = "datetime"
        if (selected.startswith("synology") or selected == "is_not") and key in CHOICES:
            known = CHOICES[key]
        # Changing the comparison is explicit; incompatible editor values are
        # cleared rather than coercing an aperture string into a number.
        if editor_kind in {"number", "size", "duration"}:
            try:
                Decimal(previous["value"] or "0")
            except InvalidOperation:
                previous = dict(previous, value="", end="")
        value = ConditionValue(
            editor_kind,
            previous["value"],
            choices=known,
            optional=selected in RANGES,
            empty_label=ConditionRowTexts.tr("No lower limit"),
            initial_unit=previous.get("display_unit", "1"),
        )
        if selected == "is_not" and kind == "identity":
            # New exclusions are picked from DSM identities. Existing saved IDs
            # remain visible even before the current directory has arrived.
            value.require_selection = True
            value.editor.setEditable(False)
        if selected == "is_not" and key == "SYNOMDStarRating":
            value.editor.setCurrentIndex(value.editor.findText(value.text()))
            value.editor.setEditable(False)
        last = ConditionValue(
            editor_kind,
            previous["end"],
            choices=known,
            empty_label=ConditionRowTexts.tr("No upper limit"),
            initial_unit=previous.get("display_unit_end", "1"),
        )
        timed = editor_kind == "datetime" if kind == "date" and selected in RANGES else None
        end = EndValue(last, timed)
        if end.time_check is not None:
            end.time_check.toggled.connect(self.switch_time)
        for marker, cell in (("legacy_lower", value), ("legacy_upper", last)):
            if marker in previous and cell.value_stack:
                cell.empty_button.setText(
                    ConditionRowTexts.tr("Stored lower limit")
                    if marker.endswith("lower")
                    else ConditionRowTexts.tr("Stored upper limit")
                )
                cell.empty_button.setToolTip(
                    #: %1 is a limit that an older version stored in its own API notation.
                    ConditionRowTexts.tr("Historical API limit %1 stays unchanged as long as this row is not edited.")
                    .replace("%1", previous[marker])
                )
        self.set_editors(value, end)
        if kind == "identity":
            self.identity_selected.emit("users" if key == "SYNOMDOwnerUserID" else "groups")
        self.enable_end()

    def enable_end(self):
        ranged = self.operator.currentData() in RANGES
        self.value.set_optional(ranged)
        set_enabled(self.end, ranged, ConditionRowTexts.tr('First choose a comparison with two limits.'))
        self.end.setVisible(ranged)
        self.and_label.setVisible(ranged)
        self.update_minimum()
        self.reflow()
        for cell in (self.value, getattr(self.end, "content", None)):
            signal = getattr(cell, "edited", None)
            if signal is not None:
                signal.connect(self.changed.emit)
        if getattr(self.value, "kind", "") == "category":
            self.value.editor.currentIndexChanged.connect(lambda *_: self.changed.emit())
        self.equalize()
        self.status_changed.emit(self.field.currentData(), self.operator.currentData() or "")
        self.changed.emit()

    def equalize(self):
        """Every control of the row as high as the property and comparison combos."""
        height = max(self.field.sizeHint().height(), self.operator.sizeHint().height())
        for host in (self.value, self.end):
            for widget in [host] + host.findChildren(QWidget):
                if isinstance(widget, (TextField, Choice, QAbstractSpinBox, Button, QDateTimeEdit)):
                    widget.setMinimumHeight(height)

    def change_operator(self, *_):
        previous = dict(
            operator=self.operator.currentData(),
            value=self.value.text(),
            end=self.end.text(),
        )
        if previous["operator"] not in RANGES:
            previous["end"] = ""
        if previous["operator"] == LAST_DAYS:
            previous.update(operator="range", relative_days="30", value="", end="")
        self.rebuild(original=previous)

    def switch_time(self, checked):
        outside = self.operator.currentData() == "not_between"
        target = "not_between" if outside else "synology_range" if checked else "range"
        value, end = self.value.text(), self.end.text()
        if outside and checked:
            value = value if "T" in value else value + "T00:00:00"
            end = end if "T" in end else end + "T23:59:59"
        if not checked:
            value, end = value[:10], end[:10]
        if self.operator.findData(target) < 0:
            self.operator.blockSignals(True)
            self.operator.addItem(timed_label(), target)
            self.operator.blockSignals(False)
        self.rebuild(original=dict(operator=target, value=value, end=end))

    def set_directory(self, directory):
        """New user/group names: only the choice list changes, typed input stays."""
        self.directory = directory
        key = self.field.currentData()
        if FIELDS[key][1] == "identity" and hasattr(self.value, "set_choices"):
            self.value.set_choices(directory.get("users" if key == "SYNOMDOwnerUserID" else "groups", ()))

    # ----- result -------------------------------------------------------------

    def condition(self):
        """The stored condition; unchanged rows return their original exactly."""
        field = self.field.currentData()
        if self.operator.currentData() == LAST_DAYS:
            return dict(field=field, operator="range", value="", end="", relative_days=self.value.days())
        ranged = self.end.isEnabled()
        item = dict(
            field=field,
            operator=self.operator.currentData(),
            value=self.value.text(),
            end=self.end.text() if ranged else "",
        )
        for key, cell in (("display_unit", self.value), ("display_unit_end", self.end.content)):
            if cell.unit and cell.unit.currentData() != 1 and (key == "display_unit" or ranged):
                item[key] = str(cell.unit.currentData())
        if (
            all(item[k] == self.original.get(k) for k in item)
            and not self.value.was_edited
            and not self.end.was_edited
        ):
            item = dict(self.original)
        return item


class OrGroup(Frame):
    """ "At least one of them": a framed block of 2 to MAX_GROUP rows."""

    changed = Signal()
    remove_requested = Signal(object)
    dissolve_requested = Signal(object, object)
    limit_reached = Signal()
    identity_selected = Signal(str)
    status_changed = Signal(str, str)

    def __init__(self, members, *, row_factory, parent=None):
        super().__init__(parent,tone='accent')
        self.setObjectName("orGroup")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.row_factory = row_factory
        layout = QVBoxLayout(self)
        head = QHBoxLayout()
        self.head = head
        self.title = QLabel(ConditionRowTexts.tr("At least one of them"))
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        # The group's heading must shrink along with its member rows. Its
        # unwrapped bold caption otherwise sets the scroll content's minimum
        # width, even when every range editor has already wrapped correctly.
        self.title.setWordWrap(True)
        self.negated = False
        self.explicit_negated = False
        self.exclude = CheckBox(ConditionRowTexts.tr("Exclude OR group"))
        self.exclude.setAccessibleName(ConditionRowTexts.tr("Exclude this entire OR group"))
        self.exclude.toggled.connect(self.toggle_negated)
        self.remove = remove_button(ConditionRowTexts.tr("Remove OR group"))
        self.remove.clicked.connect(lambda: self.remove_requested.emit(self))
        head.addWidget(self.title, 1)
        head.addWidget(self.remove)
        layout.addLayout(head)
        layout.addWidget(self.exclude)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_menu)
        indent = self.style().pixelMetric(QStyle.PixelMetric.PM_LayoutLeftMargin)
        self.members = QVBoxLayout()
        set_margins(self.members, 'indent')
        layout.addLayout(self.members)
        foot = QHBoxLayout()
        self.add_button = Button(ConditionRowTexts.tr("+ Alternative"))
        self.add_button.setToolTip(ConditionRowTexts.tr("Another condition, one of which must apply"))
        self.add_button.clicked.connect(lambda: self.add_member())
        foot.addWidget(self.add_button)
        foot.addStretch()
        layout.addLayout(foot)
        self._rows = []
        for member in members:
            self.add_member(member, force=True)
        self.changed.connect(self.update_exclusion)
        self.update_exclusion()

    def set_negated(self, value, *, explicit=True):
        self.negated = value
        self.explicit_negated = explicit
        self.exclude.blockSignals(True)
        self.exclude.setChecked(value)
        self.exclude.blockSignals(False)
        self.title.setText(
            ConditionRowTexts.tr("None of them may apply (OR group excluded)")
            if value
            else ConditionRowTexts.tr("At least one of them (OR)")
        )
        self.setAccessibleName(self.title.text())
        self.update_exclusion()

    def toggle_negated(self, value):
        if hasattr(self, "negation_setter"):
            self.negation_setter(value)
        else:
            self.set_negated(value)
            self.changed.emit()

    def update_exclusion(self):
        reason = group_exclusion_reason({"group": [r.condition() for r in self._rows]})
        # An already excluded, subsequently edited group must remain excluded.
        # The user can turn it off, or correct the member; never change meaning.
        set_enabled(
            self.exclude,
            not reason or self.negated,
            ConditionRowTexts.tr("Exclusion is not confirmed for this condition."),
        )
        self.exclude.setToolTip(
            reason
            or ConditionRowTexts.tr("None of the alternatives may apply. The NAS receives single AND exclusions.")
        )
        self.exclude.setAccessibleDescription(self.exclude.toolTip())

    def rows(self):
        return list(self._rows)

    def add_member(self, condition=None, force=False):
        if getattr(self, "managed", False) and not force:
            return self.member_adder(condition)
        if len(self._rows) >= MAX_GROUP and not force:
            self.limit_reached.emit()
            return None
        if condition is None and self._rows:
            last = self._rows[-1].condition()
            condition = default_condition(last["field"], last["operator"])
        row = self.row_factory(condition)
        if row is None:
            return None
        self.attach(row)
        self.changed.emit()
        return row

    def attach(self, row, index=None):
        row.in_group = True
        row.remove.setToolTip(ConditionRowTexts.tr("Remove alternative"))
        if not getattr(self, "managed", False):
            row.remove_requested.connect(self.drop)
            row.changed.connect(self.changed.emit)
            row.identity_selected.connect(self.identity_selected.emit)
            row.status_changed.connect(self.status_changed.emit)
        position = len(self._rows) if index is None else index
        self._rows.insert(position, row)
        self.members.insertWidget(position, row)
        row.changed.connect(self.update_exclusion)

    def detach(self, row):
        row.changed.disconnect(self.update_exclusion)
        if not getattr(self, "managed", False):
            row.remove_requested.disconnect(self.drop)
            row.changed.disconnect(self.changed.emit)
            row.identity_selected.disconnect(self.identity_selected.emit)
            row.status_changed.disconnect(self.status_changed.emit)
        self._rows.remove(row)
        self.members.removeWidget(row)
        row.in_group = False
        row.remove.setToolTip(ConditionRowTexts.tr("Remove condition"))
        return row

    def drop(self, row):
        if getattr(self, "managed", False):
            return self.member_remover(row)
        self.detach(row)
        row.deleteLater()
        if len(self._rows) == 1:
            self.dissolve_requested.emit(self, self._rows[0])
        elif not self._rows:
            self.remove_requested.emit(self)
        else:
            self.changed.emit()

    def condition(self):
        condition = {"group": [row.condition() for row in self._rows]}
        # Only write the flag when set: 0.18 and older reject unknown group keys,
        # and a plain OR group must stay loadable there.
        if self.negated:
            condition["negated"] = True
        return condition

    def menu_actions(self):
        return self.structural_actions() if hasattr(self, "structural_actions") else []

    def show_menu(self, position):
        menu = QMenu(self)
        for label, callback in self.menu_actions():
            menu.addAction(label).triggered.connect(lambda checked=False, c=callback: c())
        if menu.actions():
            menu.exec(self.mapToGlobal(position))
        menu.deleteLater()
