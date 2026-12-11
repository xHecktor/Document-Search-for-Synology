"""Topic-based settings pages; move existing controls without losing values."""
from .kit import Form, tokens
from .theme import set_enabled


def move_field(control, destination):
    """Take the complete form row, including a composite field and its label."""
    node=control.parentWidget()
    while node is not None:
        if isinstance(node,Form):
            row=node.row_of(control)
            if row is not None:return node.move_row(row,destination)
        node=node.parentWidget()
    raise ValueError('Einstellungsfeld ohne Formularzeile')


def refresh_programs(dialog):
    owner = dialog.parentWidget()
    if owner is None or not hasattr(owner, 'tool_updates'):
        return
    if dialog.components is not None:dialog.components.refresh()
    checking=owner.update_id is not None
    set_enabled(dialog.update_check_button,not checking and not owner.tool_updates.installing,'Prüfung oder Installation läuft.')
    table=dialog.components
    if table is None or table.current_key()=='synology':
        dialog.update_status.setText('Suche nach Updates …' if checking else owner.update_message or 'Nicht geprüft')
        dialog.notes.setPlainText(getattr(owner,'update_notes','') or 'Änderungshinweise werden von GitHub geladen.')


def login_description(username, confirmed):
    return f'Angemeldet als {username} · zuletzt bestätigt: {confirmed}'


def reserve_login_status(dialog):
    label = dialog.login_status
    current = label.text()
    width = label.width()
    reserved = label.heightForWidth(width)
    for confirmed in ('noch nicht bestätigt', '28.09.2026 20:00'):
        label.setText(login_description(dialog.config.username, confirmed))
        reserved = max(reserved, label.heightForWidth(width))
    label.setText(current)
    label.setMinimumHeight(reserved)


def refresh_connection(dialog):
    owner=dialog.parentWidget()
    if owner is None:return
    service=getattr(owner,'service',None)
    manager=service.sessions() if hasattr(service,'sessions') else None
    if manager is not None and manager.state == 'Verbunden':
        from datetime import datetime
        confirmed=datetime.fromtimestamp(manager.last_verified_at).strftime('%d.%m.%Y %H:%M') if manager.last_verified_at else 'noch nicht bestätigt'
        dialog.login_status.setText(login_description(owner.config.username, confirmed))
    elif hasattr(owner,'connection_button'):
        dialog.login_status.setText(owner.connection_button.text())
    set_enabled(dialog.keep_connection,True)
    if hasattr(dialog,'session_measure_status'):
        dialog.session_measure_status.set_state('ready' if manager and manager.state=='Verbunden' else 'checking',manager.keepalive_status() if manager else 'Wird geprüft')


def fit_table_rows(table, maximum, *, pending=False):
    header = max(tokens.HEIGHT_ROW, table.horizontalHeader().sizeHint().height())
    count = maximum if pending else min(table.rowCount(), maximum)
    rows = count * table.verticalHeader().defaultSectionSize()
    scrollbar = table.horizontalScrollBar()
    overflow = scrollbar.maximum() > scrollbar.minimum()
    table.setFixedHeight(header + rows + 2 * table.frameWidth()
                         + (scrollbar.sizeHint().height() if overflow else 0))
