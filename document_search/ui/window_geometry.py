"""Validate restored normal geometry against current logical screen rectangles."""
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QApplication


def plausible(rect, minimum, screens):
    if not rect.isValid() or rect.width() < minimum.width() or rect.height() < minimum.height():
        return False
    if not screens:
        return True
    desktop = QRect(screens[0])
    for screen in screens[1:]:
        desktop = desktop.united(screen)
    return (rect.width() <= desktop.width() and rect.height() <= desktop.height()
            and any(rect.intersects(screen) for screen in screens))


def repair_restored_geometry(window, default_size, *, screens=None):
    screens = ([screen.availableGeometry() for screen in QApplication.screens()]
               if screens is None else screens)
    minimum = window.minimumSizeHint().expandedTo(window.minimumSize()).expandedTo(QSize(640, 360))
    rect = window.normalGeometry()
    if plausible(rect, minimum, screens):
        return False
    available = screens[0] if screens else QRect(0, 0, 1440, 900)
    size = default_size.expandedTo(minimum).boundedTo(available.size())
    rect = QRect(available.topLeft(), size)
    rect.moveCenter(available.center())
    window.setWindowState(Qt.WindowState.WindowNoState)
    window.setGeometry(rect)
    return True
