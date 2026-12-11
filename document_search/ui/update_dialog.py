"""Compatibility import for the unified settings surface."""
from .dialogs import SettingsDialog


def UpdateDialog(window):
    return window.programs_window()
