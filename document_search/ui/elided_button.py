"""A bounded status-menu button built from the shared menu component."""
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QSizePolicy
from .kit import MenuButton


class ElidedToolButton(MenuButton):
    def __init__(self,parent=None):
        super().__init__(parent=parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
    def minimumSizeHint(self):return QSize(80,super().minimumSizeHint().height())
    def sizeHint(self):
        size=super().sizeHint();return QSize(min(260,size.width()),size.height())
