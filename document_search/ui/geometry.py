"""Logical work-area bounds shared by dialogs and deterministic layout checks."""

from PySide6.QtCore import QRect


def available_geometry(widget):
    screen = widget.screen()
    return screen.availableGeometry() if screen else QRect(0, 0, 1024, 768)
