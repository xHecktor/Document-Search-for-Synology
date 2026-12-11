"""Search parameters displayed as normal rows, kept out of criteria_list."""
from .kit import Frame
from .kit import Choice

from .theme import set_margins
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QSizePolicy, QStyle

from .condition_row import remove_button
from .label_selection import LabelSelection


class SpecialConditionRow(Frame):
    changed = Signal()
    remove_requested = Signal(object)
    groupable = False

    def __init__(self, condition, *, removable=True):
        super().__init__()
        self.special = condition['special']
        self.in_group = False
        self.setObjectName('specialConditionRow')
        self.reason = ('Treffertyp ist ein eigener Suchparameter und kann nicht in eine ODER-Gruppe.'
                       if self.special == 'kind' else
                       'Kennzeichnung wechselt die Suche auf Drive und kann nicht in eine ODER-Gruppe.')
        self.setToolTip(self.reason)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer = QVBoxLayout(self)
        margin=max(2,self.style().pixelMetric(QStyle.PixelMetric.PM_LayoutLeftMargin)//2)
        set_margins(outer, 'row')
        self.row = QHBoxLayout()
        self.row.setAlignment(Qt.AlignmentFlag.AlignLeft)
        outer.addLayout(self.row)
        self.field = Choice()
        self.field.addItem('Treffertyp' if self.special == 'kind' else 'Kennzeichnung (nur Drive)', self.special)
        self.field.setAccessibleName('Eigenschaft')
        self.field.setToolTip(self.reason)
        self.operator = Choice()
        self.operator.setAccessibleName('Vergleich')
        for combo in (self.field, self.operator):
            combo.setMinimumContentsLength(8)
            combo.setSizeAdjustPolicy(Choice.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.remove = remove_button('Bedingung entfernen')
        self.remove.setVisible(removable)
        self.remove.clicked.connect(lambda: self.remove_requested.emit(self))
        self.row.addWidget(self.field)
        self.row.addWidget(self.operator)
        if self.special == 'kind':
            self.operator.addItem('ist', 'is')
            self.value = Choice()
            self.value.addItem('Dateien', 'files')
            self.value.addItem('Ordner', 'directories')
            self.value.setCurrentIndex(max(0, self.value.findData(condition.get('kind', 'files'))))
            self.value.currentIndexChanged.connect(lambda *_: self.changed.emit())
            self.row.addWidget(self.value, 1)
        else:
            self.operator.addItem('eine davon (ODER)', 'any')
            self.operator.addItem('alle (UND)', 'all')
            self.operator.setCurrentIndex(self.operator.findData(condition.get('label_match', 'any')))
            self.value = LabelSelection(condition.get('labels', ()))
            self.value.changed.connect(self.changed.emit)
            outer.addWidget(self.value)
        self.operator.currentIndexChanged.connect(lambda *_: self.changed.emit())
        self.row.addWidget(self.remove)

    def condition(self):
        return (dict(special='kind', kind=self.value.currentData()) if self.special == 'kind'
                else dict(special='labels', labels=self.value.values(), label_match=self.operator.currentData()))

    def update_minimum(self):
        pass

    def equalize(self):
        if hasattr(self,"selection_placeholder"):
            self.selection_placeholder.setFixedSize(self.selection.sizeHint())

    def set_directory(self, directory):
        pass

    def show_menu(self, position):
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        for text, callback in self.structural_actions():
            menu.addAction(text, callback)
        menu.exec(self.mapToGlobal(position))
        menu.deleteLater()
