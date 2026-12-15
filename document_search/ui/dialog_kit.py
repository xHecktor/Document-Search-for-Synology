"""Layout helpers and Qt standard-button vocabulary backed by kit widgets."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QSizePolicy, QDialogButtonBox
from .kit import Section, Button, ButtonRow, tokens
from .message_dialog import CAPTIONS,StandardButton as MessageStandard


def dialog_layout(widget):
    layout=QVBoxLayout(widget)
    layout.setContentsMargins(*([tokens.SPACE_XL]*4));layout.setSpacing(tokens.SPACE_L)
    layout.setProperty('marginMode','kit');layout.setProperty('spacingMode','inherited')
    return layout


def section(layout,title,*,expand=False):
    widget=Section(title)
    if expand:widget.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    layout.addWidget(widget,1 if expand else 0)
    return widget


class StandardButtons(QWidget):
    """Keep callers' standard-button lookup and signals; one actual ButtonRow."""
    accepted=Signal();rejected=Signal()
    StandardButton=QDialogButtonBox.StandardButton

    def __init__(self,standards,parent=None):
        super().__init__(parent)
        self._buttons={};kind=self.StandardButton
        primary=next((key for key in (kind.Apply,kind.Ok,kind.Save) if standards & key),None)
        for key in (kind.Reset,kind.Cancel,kind.Close,kind.No,kind.Yes,kind.Apply,kind.Ok,kind.Save):
            if not standards & key:continue
            button=Button(CAPTIONS[getattr(MessageStandard,key.name)](),primary=key==primary,danger=key==kind.Reset);self._buttons[key]=button
            if key in (kind.Cancel,kind.Close,kind.No):button.clicked.connect(lambda checked=False:self.rejected.emit())
            elif key in (kind.Ok,kind.Yes,kind.Save):button.clicked.connect(lambda checked=False:self.accepted.emit())
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        self.row=ButtonRow(list(self._buttons.values()));layout.addWidget(self.row)

    def button(self,standard):return self._buttons.get(standard)
    def buttons(self):return list(self._buttons.values())
