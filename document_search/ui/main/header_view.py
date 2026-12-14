"""Window header widgets; all application actions are supplied explicitly."""
from ..kit import MenuButton
from ..kit import Button, Choice
from dataclasses import dataclass
from typing import Any,Callable
from PySide6.QtCore import Qt,QPoint, QObject
from PySide6.QtWidgets import QSizePolicy, QMenu
from ..theme import set_enabled



class HeaderViewTexts(QObject):
    pass


@dataclass(frozen=True)
class HeaderActions:
    edit_settings: Callable
    login: Callable
    open_nas_check: Callable
    open_pdf_audit: Callable
    open_update_dialog: Callable
    refresh_connection_information: Callable
    start: Callable
    manage_related_terms: Callable = lambda:None


@dataclass
class HeaderWidgets:
    connection_button: Any = None
    connection_information: Any = None
    login_button: Any = None
    logout_button: Any = None
    preview_button: Any = None
    preview_position_combo: Any = None
    settings_button: Any = None
    tools_button: Any = None
    tools_menu: Any = None
    update_notice: Any = None


def header_widgets(parent,runtime,preview_position,preview_visible,compact_controls,demo,actions):
    view=HeaderWidgets()
    view.settings_button = Button(HeaderViewTexts.tr("Settings"))
    view.login_button = Button(HeaderViewTexts.tr("Sign in"))
    view.logout_button = Button(HeaderViewTexts.tr("Sign out"))
    view.preview_button = Button(HeaderViewTexts.tr("Preview (F8)"))
    view.preview_button.setCheckable(True)
    view.preview_button.setChecked(preview_visible)
    view.preview_position_combo = Choice()
    view.preview_position_combo.addItem(HeaderViewTexts.tr("Preview below") , userData="bottom")
    view.preview_position_combo.addItem(HeaderViewTexts.tr("Preview on the right") , userData="right")
    view.preview_position_combo.setCurrentIndex(view.preview_position_combo.findData(preview_position))
    # hidden-adapter: Interne Qt-Aktionsadapter synchronisieren Ansichtsmenü und Tastenkürzel, ohne eine zweite sichtbare Knopfzeile.
    view.preview_position_combo.setParent(parent)
    view.preview_position_combo.hide()
    from ..kit import StatusButton
    view.connection_button = StatusButton(text=HeaderViewTexts.tr("Sign-in required"))
    view.connection_button.setObjectName('connectionStatus')
    view.connection_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    connection_menu = QMenu(view.connection_button)
    view.connection_information = [connection_menu.addAction(text) for text in (HeaderViewTexts.tr("Sign-in required"), HeaderViewTexts.tr("NAS: Not configured yet"), HeaderViewTexts.tr("Last successful check: Not yet checked"))]
    for action in view.connection_information:
        set_enabled(action, False)
    connection_menu.addSeparator()
    connection_menu.aboutToShow.connect(actions.refresh_connection_information)
    connection_menu.addAction(HeaderViewTexts.tr("Sign in"), actions.login)
    connection_menu.addAction(HeaderViewTexts.tr("Sign out"), lambda: actions.start('logout', lambda event: runtime.service.logout()))
    connection_menu.addAction(HeaderViewTexts.tr("Check session"), lambda: actions.start('session_check', lambda event: runtime.service.check_session(event)))
    connection_menu.addAction(HeaderViewTexts.tr("Saved sign-ins …"), lambda: actions.edit_settings('credentials'))
    connection_menu.addAction(HeaderViewTexts.tr("Configure connection …"), lambda: actions.edit_settings('connection'))
    view.connection_button.clicked.connect(lambda:connection_menu.popup(view.connection_button.mapToGlobal(QPoint(0,view.connection_button.height()))))
    view.tools_button = MenuButton()
    view.tools_button.setText(HeaderViewTexts.tr("Tools"))
    view.tools_menu = QMenu(view.tools_button)
    from ..tool_menu import populate
    populate(view.tools_menu,pdf=actions.open_pdf_audit,terms=actions.manage_related_terms,settings=actions.edit_settings,shortcuts=False)
    view.tools_button.setMenu(view.tools_menu)
    for button in (view.login_button, view.logout_button, view.preview_button):
        # hidden-adapter: Interne Qt-Aktionsadapter synchronisieren Ansichtsmenü und Tastenkürzel, ohne eine zweite sichtbare Knopfzeile.
        button.setParent(parent)
        button.hide()
    for button in (view.tools_button, view.settings_button):
        # hidden-adapter: Interne Qt-Aktionsadapter synchronisieren Ansichtsmenü und Tastenkürzel, ohne eine zweite sichtbare Knopfzeile.
        button.setParent(parent)
        button.hide()
    from ..startup_updates import StartupUpdates
    parent.startup_updates=StartupUpdates(parent,parent.layout_settings,actions.open_update_dialog)
    view.update_notice=parent.startup_updates.banner
    if demo:
        for button in (view.login_button, view.logout_button, view.settings_button, view.connection_button):
            button.setVisible(False)
        view.connection_button.setVisible(True)
        set_enabled(view.connection_button, False)
        view.connection_button.setText(HeaderViewTexts.tr("Demo · no NAS connection"))
    return view
