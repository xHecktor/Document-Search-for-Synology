"""Expose widget-backed toolbar actions in standalone QWidget toolbars too.

Qt only mirrors QWidgetAction controls automatically for a QMainWindow toolbar.
Each input action supplies a dialog/popup fallback; menu proxies invoke that action.
"""

from .theme import set_enabled

from PySide6.QtWidgets import QToolButton, QWidgetAction, QLabel


def install_overflow(toolbar):
    extension = toolbar.findChild(QToolButton, "qt_toolbar_ext_button")
    if extension is None or extension.menu() is None:
        return
    menu = extension.menu()

    def populate():
        menu.clear()
        populate_overflow(toolbar, menu)

    menu.aboutToShow.connect(populate)
    # Keep the callback available for deterministic GUI inspection without opening a modal menu.
    toolbar.populate_overflow = populate


def populate_overflow(toolbar, menu):
    for action in toolbar.actions():
        widget = toolbar.widgetForAction(action)
        if not action.isVisible() or widget is None or widget.isVisible():
            continue
        if action.isSeparator():
            menu.addSeparator()
            continue
        label = widget.text() if isinstance(widget, QLabel) else action.text()
        proxy = menu.addAction(action.icon(), label)
        set_enabled(proxy, action.isEnabled() and widget.isEnabled())
        if isinstance(widget, QLabel):
            set_enabled(proxy, False)
        proxy.setCheckable(action.isCheckable())
        proxy.setChecked(action.isChecked())
        proxy.setToolTip(action.toolTip())
        if action.menu() is not None:
            proxy.setMenu(action.menu())
        proxy.triggered.connect(
            lambda checked=False, original=action: original.trigger()
        )
