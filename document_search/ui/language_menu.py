"""Help menu: choose the interface language, also from an interface nobody can read."""

from PySide6.QtCore import QObject
from PySide6.QtGui import QActionGroup

from .settings_pages import language_options


class LanguageMenuTexts(QObject):
    pass


def add_language_menu(window, parent):
    """Submenu with the options of Settings › General; the check mark follows ``config.ui_language``."""
    #: Name of a menu, always in both languages, with the language of the interface first.
    menu = parent.addMenu(LanguageMenuTexts.tr("Language / Sprache"))
    menu.menuAction().setData("language")
    group = QActionGroup(menu)
    actions = {}

    def sync():
        for value, item in actions.items():
            item.setChecked(value == window.config.ui_language)

    def choose(value):
        try:
            window.change_language(value)
        finally:
            # Qt has already moved the check mark to the clicked entry.
            sync()

    for label, value in language_options():
        item = menu.addAction(label)
        item.setData(value)
        item.setCheckable(True)
        group.addAction(item)
        item.triggered.connect(lambda _checked=False, value=value: choose(value))
        actions[value] = item
    menu.aboutToShow.connect(sync)
    sync()
    return menu
