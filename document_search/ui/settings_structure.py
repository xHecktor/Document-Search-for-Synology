"""Topic-based settings pages; move existing controls without losing values."""
from PySide6.QtCore import QObject

from ..formatting import datetime_text, number
from .kit import Form, tokens
from .theme import set_enabled


class SettingsStructureTexts(QObject):
    pass


def move_field(control, destination):
    """Take the complete form row, including a composite field and its label."""
    node=control.parentWidget()
    while node is not None:
        if isinstance(node,Form):
            row=node.row_of(control)
            if row is not None:return node.move_row(row,destination)
        node=node.parentWidget()
    raise ValueError('settings field without a form row')


def refresh_programs(dialog):
    owner = dialog.parentWidget()
    if owner is None or not hasattr(owner, 'tool_updates'):
        return
    if dialog.components is not None:dialog.components.refresh()
    checking=owner.update_id is not None
    set_enabled(dialog.update_check_button,not checking and not owner.tool_updates.installing,SettingsStructureTexts.tr("A check or installation is running."))
    table=dialog.components
    if table is None or table.current_key()=='synology':
        dialog.update_status.setText(SettingsStructureTexts.tr("Searching for updates …") if checking else owner.update_message or SettingsStructureTexts.tr("Not checked"))
        dialog.notes.setPlainText(getattr(owner,'update_notes','') or SettingsStructureTexts.tr("Release notes are loaded from GitHub."))


def login_description(username, confirmed):
    #: %1 is the DSM user name, %2 the time of the last confirmation or "not confirmed yet".
    return SettingsStructureTexts.tr("Signed in as %1 · last confirmed: %2").replace('%1', username).replace('%2', confirmed)


def unconfirmed():
    return SettingsStructureTexts.tr("not confirmed yet")


def keepalive_text(manager):
    """The keep-alive state of the session manager in the interface language."""
    from datetime import datetime

    state = manager.keepalive_state()
    if state[0] == 'blocked':
        stamp = datetime_text(datetime.fromtimestamp(state[1]))
        #: %1 is the date and time DSM ended the session.
        return SettingsStructureTexts.tr("Switched off: DSM ended the session despite requests (%1). New attempt after the next DSM update.").replace('%1', stamp)
    if state[1] == 60:
        return SettingsStructureTexts.tr("Active · request every minute while the app was used in the last 30 minutes")
    minutes = number(state[1] / 60, 1, trim=True)
    #: %1 is the interval in minutes, possibly with one decimal.
    return SettingsStructureTexts.tr("Active · request every %1 minutes while the app was used in the last 30 minutes").replace('%1', minutes)


def connected(manager):
    from .main.connection import session_code

    return manager is not None and session_code(manager) == 'connected'


def reserve_login_status(dialog):
    label = dialog.login_status
    current = label.text()
    width = label.width()
    reserved = label.heightForWidth(width)
    for confirmed in (unconfirmed(), '28.09.2026 20:00'):
        label.setText(login_description(dialog.config.username, confirmed))
        reserved = max(reserved, label.heightForWidth(width))
    label.setText(current)
    label.setMinimumHeight(reserved)


def refresh_connection(dialog):
    owner=dialog.parentWidget()
    if owner is None:return
    service=getattr(owner,'service',None)
    manager=service.sessions() if hasattr(service,'sessions') else None
    if connected(manager):
        from datetime import datetime
        confirmed=datetime_text(datetime.fromtimestamp(manager.last_verified_at)) if manager.last_verified_at else unconfirmed()
        dialog.login_status.setText(login_description(owner.config.username, confirmed))
    elif hasattr(owner,'connection_button'):
        dialog.login_status.setText(owner.connection_button.text())
    set_enabled(dialog.keep_connection,True)
    if hasattr(dialog,'session_measure_status'):
        dialog.session_measure_status.set_state('ready' if connected(manager) else 'checking',keepalive_text(manager) if manager else SettingsStructureTexts.tr("Being checked"))


def fit_table_rows(table, maximum, *, pending=False):
    header = max(tokens.HEIGHT_ROW, table.horizontalHeader().sizeHint().height())
    count = maximum if pending else min(table.rowCount(), maximum)
    rows = count * table.verticalHeader().defaultSectionSize()
    scrollbar = table.horizontalScrollBar()
    overflow = scrollbar.maximum() > scrollbar.minimum()
    table.setFixedHeight(header + rows + 2 * table.frameWidth()
                         + (scrollbar.sizeHint().height() if overflow else 0))
