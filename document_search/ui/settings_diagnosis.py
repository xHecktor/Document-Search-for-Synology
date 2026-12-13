"""Automatic diagnosis and opt-in, geometry-only PDF rendering evidence."""
from datetime import datetime
from PySide6.QtCore import QObject,QTimer,QUrl
from PySide6.QtWidgets import QLabel,QTableWidgetItem,QApplication,QWidget,QHBoxLayout
from ..data_paths import laboratory,acceptance
from .. import external,diagnostics
from ..tool_states import has_status
from .layout_items import clear_layout
from .kit import Section,Form,StatusLine,Button,CheckBox,NumberField,PathLabel,Hint,TableWidget

class DiagnosisShareTexts(QObject):
    pass


def attach(dialog, page):
    for _ in attach_steps(dialog,page):pass


def attach_steps(dialog, page):
    layout = page.layout()
    owner = dialog.parentWidget()
    layout.setContentsMargins(16, 16, 16, 16)
    yield
    layout.setSpacing(12)
    dialog.logging_enabled = CheckBox('Lokale Diagnose ohne Suchtexte, Pfade oder Anmeldedaten', parent=page)
    dialog.logging_enabled.setChecked(dialog.config.diagnostic_logging)
    yield
    logging = dialog.logging_enabled
    path = str(owner.settings_store.path.parent / 'logs') if owner and hasattr(owner, 'settings_store') else ''
    dialog.logs_location = PathLabel(path, parent=page)
    yield
    status = Section('Zustand')
    checked = Hint('')
    checked.setWordWrap(True)
    yield
    status.add_action(checked)
    layout.addWidget(status)
    form = Form()
    yield
    status.add(form)
    dialog.diagnosis_states = {}
    for title in ('Verbindung', 'Letzte Suche', 'Wörterbuch', 'Programme', 'Updates'):
        value = StatusLine('checking', 'Wird geprüft')
        dialog.diagnosis_states[title] = value
        button = None
        if title in ('Programme', 'Updates'):
            button = Button('Programme und Updates')
            button.clicked.connect(lambda: dialog.tabs.set_page('programs'))
        form.add_row(title, value, button)
        yield
    yield
    logs = Section('Protokolle')
    layout.addWidget(logs)
    errors = Section('Letzte Fehler')
    yield
    copy = Button(DiagnosisShareTexts.tr("Share diagnosis"))
    copy.setObjectName('diagnosisShareButton')
    errors.add_action(copy)
    dialog.diagnosis_share = copy
    logs.add(errors)
    yield
    dialog.errors_table = TableWidget(0, 3, fill=2, key='diagnosis-errors')
    dialog.errors_table.setHorizontalHeaderLabels(['Zeit', 'Bereich', 'Meldung'])
    errors.add(dialog.errors_table)
    yield
    dialog.errors_empty = Hint('Keine Fehler in den letzten 7 Tagen.')
    errors.add(dialog.errors_empty)
    dialog.diagnosis_share_full = CheckBox(DiagnosisShareTexts.tr("Share in full (with file names, paths and search words)"), parent=page)
    dialog.diagnosis_share_full.setObjectName('diagnosisShareFull')
    errors.add(dialog.diagnosis_share_full)
    copy.clicked.connect(lambda: share_diagnosis(dialog))
    yield
    errors.add(Hint(DiagnosisShareTexts.tr("From the log of the last 7 days. Share diagnosis copies state, errors and app version without credentials. File names, paths, search words, host names and user names are replaced unless you choose to share in full.")))
    logs.add(logging)
    form = Form()
    yield
    logs.add(form)
    button = Button('Ordner öffnen')
    button.clicked.connect(dialog.logs_requested.emit)
    yield
    dialog.logs_button = button
    form.add_row('Protokolle', dialog.logs_location, button)
    development = Section('Entwicklung', collapsible=True, expanded=False, summary='Testlauf-Schnittstelle, Labor- und Abnahmeordner, NAS-Prüfung')
    yield
    layout.addWidget(development)
    development.add(Hint('Testlauf-Schnittstelle, Labor- und Abnahmeordner, NAS-Prüfung'))
    form = Form()
    yield
    development.add(form)
    dialog.testlauf_enabled = CheckBox('Testlauf-Schnittstelle zulassen')
    dialog.testlauf_enabled.setChecked(dialog.config.testlauf_enabled)
    yield
    form.add_row('Testlauf-Schnittstelle', dialog.testlauf_enabled, help_text='Jeder Testlauf benötigt deine Bestätigung am Bildschirm innerhalb von 60 Sekunden.')
    if owner is not None and hasattr(owner, '_runtime'):
        from .deferred import submit

        reset_photos = Button('Photos-Zwischenspeicher neu aufbauen')
        reset_status = Hint('Betrifft das aktuell aktive Konto.')
        form.add_row('Synology Photos', reset_status, reset_photos)

        def reset_photo_indexes():
            runtime = owner._runtime
            service = runtime.service_for_account(runtime.config.account_id)
            reset_photos.setEnabled(False)

            def finish(message):
                reset_photos.setEnabled(True)
                reset_status.setText(message)

            submit(dialog, 'photos_cache_reset', service.clear_photo_indexes,
                   lambda _: finish('Zwischenspeicher geleert. Er wird bei Bedarf neu aufgebaut.'),
                   lambda _: finish('Der Photos-Zwischenspeicher konnte nicht geleert werden.'))

        reset_photos.clicked.connect(reset_photo_indexes)
        reset_photos.setEnabled(bool(dialog.config.account_id))
        yield
    probe = Button('Aktuelle PDF prüfen …')
    form.add_row('Vorschau prüfen', Hint('Vergleicht die aktuelle PDF mit pdfium und öffnet den Ergebnisordner.'), probe)
    yield
    probe.clicked.connect(lambda: __import__('document_search.preview_probe', fromlist=['check_current']).check_current(owner))
    for title, path in (('Laborordner', laboratory()), ('Abnahmeordner', acceptance())):
        button = Button('Ordner öffnen')

        def open_folder(checked=False, path=path):
            path.mkdir(parents=True, exist_ok=True)
            external.open_url(QUrl.fromLocalFile(str(path)))
        button.clicked.connect(open_folder)
        form.add_row(title, PathLabel(str(path)), button)
        yield
    dialog.nas_check_requests = NumberField(minimum=20, maximum=1000, value=dialog.config.nas_check_requests)
    yield
    dialog.nas_check_seconds = NumberField(minimum=60, maximum=1800, value=dialog.config.nas_check_seconds)
    button = Button('NAS prüfen …')
    button.clicked.connect(lambda: owner.open_nas_check() if owner and hasattr(owner, 'open_nas_check') else None)
    yield
    limits = QWidget()
    row = QHBoxLayout(limits)
    row.setContentsMargins(0, 0, 0, 0)
    yield
    row.setSpacing(6)
    for child in (QLabel('Höchstens'), dialog.nas_check_requests, QLabel('Anfragen,'), dialog.nas_check_seconds, QLabel('Sekunden')):
        row.addWidget(child)
        yield
    row.addStretch()
    yield
    form.add_row('NAS-Prüfung', limits, button)
    dialog.diagnosis_result = Hint('')
    layout.addStretch()
    yield
    def refresh():
        checked.setText('automatisch geprüft · zuletzt ' + datetime.now().astimezone().strftime('%d.%m.%Y %H:%M'))
        service = getattr(owner, 'service', None)
        manager = service.sessions() if hasattr(service, 'sessions') else None
        values = dialog.diagnosis_states
        values['Verbindung'].set_state('ready' if manager and manager.state == 'Verbunden' else 'warning', manager.state if manager else 'Nicht angemeldet')
        progress = getattr(getattr(owner, 'search_flow_part', None), 'search_progress', None)
        last = getattr(progress, 'last_successful_at', None)
        values['Letzte Suche'].set_state('ready' if last else 'neutral', 'Erfolgreich' if last else 'Noch keine erfolgreiche Suche', datetime.fromtimestamp(last).strftime('%d.%m.%Y %H:%M') if last else '')
        dictionary = getattr(getattr(owner, '_runtime', None), 'dictionary', None)
        values['Wörterbuch'].set_state('ready' if dictionary and dictionary.installed() else 'neutral', 'Bereit' if dictionary and dictionary.installed() else 'Nicht geladen', dictionary.search_status() if dictionary else '')
        tools = getattr(getattr(owner, 'tool_updates', None), 'states', {})
        from ..external_tools import NAMES
        from .theme import component_state
        failed = [NAMES.get(key, key.title()) for key, info in tools.items() if info.installed is False or has_status(info, 'error')]
        updates = [key for key, info in tools.items() if component_state(info)[1] == 'Update verfügbar']
        values['Programme'].set_state('error' if failed else 'ready', str(len(failed)) + ' Fehler' if failed else 'Bereit', ', '.join(failed))
        values['Updates'].set_state('warning' if updates else 'neutral', str(len(updates)) + ' verfügbar' if updates else 'Kein bestätigtes Update')
        rows = [friendly_error(entry) for entry in diagnostics.recent_errors()]
        dialog.errors_table.setRowCount(len(rows))
        for row, entry in enumerate(rows):
            for col, value in enumerate(entry):
                dialog.errors_table.setItem(row, col, QTableWidgetItem(str(value)))
        dialog.errors_table.setVisible(bool(rows))
        dialog.errors_empty.setVisible(not rows)
        dialog.errors_table.setFixedHeight(dialog.errors_table.horizontalHeader().height() + max(1, min(10, len(rows))) * 32 + 2 * dialog.errors_table.frameWidth())
    refresh()
    timer = QTimer(dialog)
    yield
    timer.setInterval(2000)
    timer.timeout.connect(lambda: refresh() if dialog.isVisible() else None)
    timer.start()
    yield
    dialog.diagnosis_timer = timer
    dialog.refresh_diagnosis = refresh
    yield


def share_diagnosis(dialog):
    """„Diagnose teilen“: bereinigt in die Zwischenablage; vollständig nur nach Wahl, die danach zurückfällt."""
    full = dialog.diagnosis_share_full.isChecked()
    text = share_report(dialog, full)
    QApplication.clipboard().setText(text)
    dialog.diagnosis_share_full.setChecked(False)
    dialog.diagnosis_shared = text
    return text


def share_report(dialog, full=False):
    from ..api_diagnostics.privacy import share_text
    lines = ['App-Version: ' + __import__('document_search').__version__]
    for title, value in dialog.diagnosis_states.items():
        detail = value.detail.text()
        lines.append(title + ': ' + value.word.text() + (' · ' + detail if detail else ''))
    table = dialog.errors_table
    for row in range(table.rowCount()):
        lines.append('\t'.join(table.item(row, col).text() if table.item(row, col) else '' for col in range(3)))
    return share_text('\n'.join(lines), full=full, **share_context(dialog.parentWidget(), getattr(dialog, 'config', None)))


def share_context(owner, config=None):
    """Bekannte Benutzer, Hosts und Suchwörter dieses Geräts für die Bereinigung."""
    import getpass, os
    from urllib.parse import urlsplit
    config = config or getattr(owner, 'config', None)
    users = [getattr(config, 'username', ''), os.environ.get('USERNAME', ''), os.environ.get('USER', '')]
    try:
        users.append(getpass.getuser())
    except (OSError, KeyError, ImportError):
        pass
    hosts = []
    for url in (getattr(config, 'dsm_url', ''), *(getattr(account, 'dsm_url', '') for account in getattr(config, 'accounts', ()) or ())):
        try:
            hosts.append(urlsplit(str(url or '')).hostname or '')
        except ValueError:
            pass
    words = []
    field = getattr(owner, 'search_input', None)
    if field is not None and hasattr(field, 'text'):
        words.append(field.text())
    history = getattr(owner, 'search_history', None)
    try:
        entries = history.entries() if history is not None else []
    except (OSError, ValueError, TypeError):
        entries = []

    def collect(value, depth=0):
        if depth > 6:
            return
        if isinstance(value, str):
            words.append(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key not in ('schema', 'created_at', 'mode', 'kind'):
                    collect(item, depth + 1)
        elif isinstance(value, (list, tuple)):
            for item in value[:50]:
                collect(item, depth + 1)

    for entry in entries[:200]:
        if isinstance(entry, dict):
            collect({key: entry.get(key) for key in ('legacy_text', 'nas_query')})
    return dict(users=users, hosts=hosts, words=words)


def friendly_error(entry):
 if isinstance(entry,dict):
  stamp=entry['stamp'];kind=entry.get('kind','App');exception=entry.get('exception','')
  if entry.get('reason'):
   area=entry.get('area') or {'tool_install':'Programme','search':'Suche','session_check':'Verbindung'}.get(kind,kind if kind in ('Ghostscript','Programme') else 'App')
   message=(entry.get('state','')+': ' if entry.get('state') else '')+entry['reason']
   if entry.get('http_status'):message+=' (HTTP '+str(entry['http_status'])+')'
   if entry.get('count',1)>1:message+=' · '+str(entry['count'])+' ×'
   return stamp,area,message
 else:stamp,kind,exception=entry
 mapping={
  'tool_install':('Programme','Programminstallation fehlgeschlagen. Protokoll öffnen.'),
  'ghostscript_install':('Programme','Ghostscript-Installation fehlgeschlagen. Signatur und Protokoll prüfen.'),
  'dictionary_download':('Wörterbuch','Wörterbuch konnte nicht geladen werden.'),
  'search':('Suche','Suchanfrage fehlgeschlagen. Verbindung und Protokoll prüfen.'),
  'pdf_render':('Vorschau','PDF-Vorschau konnte nicht gerendert werden.'),
  'connection':('Verbindung','Verbindung konnte nicht bestätigt werden.'),
  'session_check':('Verbindung','Sitzung konnte nicht bestätigt werden.'),
 }
 area,message=mapping.get(kind,('App','Voraussetzung oder Anfrage fehlgeschlagen. Protokoll öffnen.' if exception in ('ConfigurationError','TransportError','TimeoutError','ConnectionError') else 'Unerwarteter Fehler (Protokoll öffnen)'))
 return stamp,area,message
